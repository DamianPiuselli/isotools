"""
Stage 3: Temporal sequence drift correction models (linear, bracketing, quadratic) for CF-IRMS sequences.
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from .base import CorrectionStage, PerturbationParam


class DriftStage(CorrectionStage):
    """
    Linear temporal drift correction across sequence row number:
        d_corr = d_pre - slope * row
    """

    name: str = "drift"
    order: int = 40
    output_columns: Tuple[str, ...] = ("pre_drift_working_value", "d_drift_corrected")

    def __init__(self, monitor_name: str) -> None:
        self.monitor_name = monitor_name
        self.resolved_monitor: Optional[str] = None
        self.fitted_slope: float = 0.0
        self.fitted_std_err: float = 0.0
        self.fitted_ci95: float = 0.0
        self.fitted_p_value: float = 1.0
        self.fitted_r2: float = 0.0

    def fit(self, batch: Any) -> "DriftStage":
        batch.replicates["pre_drift_working_value"] = batch.replicates["working_value"].copy()
        drift_stats = batch.check_drift(use_working=False, target_col_override="pre_drift_working_value")

        resolved_monitor: Optional[str] = self.monitor_name
        if resolved_monitor not in drift_stats.index:
            resolved_monitor = batch.get_canonical_name(self.monitor_name, batch.drift_monitors)
            if not resolved_monitor or resolved_monitor not in drift_stats.index:
                raise ValueError(
                    f"Monitor standard '{self.monitor_name}' not found or has insufficient data for drift analysis."
                )

        self.resolved_monitor = resolved_monitor
        self.fitted_slope = float(drift_stats.loc[resolved_monitor, "Slope"])
        self.fitted_std_err = float(drift_stats.loc[resolved_monitor, "Std_Err"])
        self.fitted_ci95 = float(drift_stats.loc[resolved_monitor, "CI_95"])
        self.fitted_p_value = float(drift_stats.loc[resolved_monitor, "p_value"])
        self.fitted_r2 = float(drift_stats.loc[resolved_monitor, "R_squared"])
        n_fit = int(drift_stats.loc[resolved_monitor, "n"])
        self.dof = float(n_fit - 2) if n_fit >= 3 else float("inf")
        return self

    def apply(self, batch: Any) -> None:
        d_drift = batch.replicates["pre_drift_working_value"] - (self.fitted_slope * batch.replicates["row"])
        batch.replicates["d_drift_corrected"] = d_drift
        batch.replicates["working_value"] = d_drift

    def export_params(self) -> Dict[str, Any]:
        return {
            "monitor": self.resolved_monitor,
            "slope": self.fitted_slope,
            "std_err": self.fitted_std_err,
            "ci_95": self.fitted_ci95,
            "p_value": self.fitted_p_value,
            "r_squared": self.fitted_r2,
        }

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        if self.fitted_std_err <= 0 or "row" not in summary_data.columns:
            return []
        return [
            PerturbationParam(
                name="drift_slope",
                category="drift",
                value=self.fitted_slope,
                uncertainty=self.fitted_std_err,
                dof=self.dof,
            )
        ]

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        if "row" not in summary_data.columns:
            return values
        m_drift = params.get("drift_slope", self.fitted_slope)
        row_arr = summary_data["row"].to_numpy(dtype=float)
        return values - m_drift * row_arr

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if self.fitted_std_err <= 0 or "row" not in group_df.columns:
            return 0.0
        mean_anchor_row = float(anchor_rows["row"].mean()) if not anchor_rows.empty else 0.0
        r_samp = float(group_df["row"].mean())
        return float(abs(r_samp - mean_anchor_row) * self.fitted_std_err)

    def sync_batch_state(self, batch: Any) -> None:
        batch.drift_correction_applied = True
        batch.drift_monitor_used = self.resolved_monitor
        batch.drift_slope = self.fitted_slope
        batch.drift_std_err = self.fitted_std_err
        batch.drift_ci95 = self.fitted_ci95
        batch.drift_p_value = self.fitted_p_value
        batch.drift_r2 = self.fitted_r2
        batch.drift_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        super().clear_batch_state(batch)
        batch.drift_correction_applied = False
        batch.drift_monitor_used = None
        batch.drift_slope = None
        batch.drift_std_err = None
        batch.drift_ci95 = None
        batch.drift_p_value = None
        batch.drift_r2 = None
        batch.drift_info = None


def _resolve_monitor_rows(batch: Any, monitor_name: str, target_col: str) -> Tuple[str, pd.DataFrame, pd.DataFrame]:
    """Resolves canonical monitor name and returns (canonical_name, valid_sorted_df, monitor_df)."""
    valid = batch.replicates[~batch.replicates["excluded"]].sort_values("row").copy()
    canonical = batch.get_canonical_name(monitor_name, batch.drift_monitors) or monitor_name
    if batch.drift_monitors and canonical in batch.drift_monitors:
        mon_obj = batch.drift_monitors[canonical]
        is_mon = valid["sample_name"].apply(mon_obj.matches)
    else:
        is_mon = valid["sample_name"].astype(str).str.strip().str.lower() == canonical.strip().lower()

    valid["_is_monitor"] = is_mon
    mon_df = valid[valid["_is_monitor"]].dropna(subset=["row", target_col]).copy()
    if mon_df.empty:
        raise ValueError(f"Monitor standard '{monitor_name}' not found or has no valid measurements for drift.")
    return canonical, valid, mon_df


class BracketingDriftStage(CorrectionStage):
    """
    Piecewise-linear bracketing drift correction interpolating between contiguous
    monitor blocks spaced across the analytical sequence.
    """

    name: str = "drift"
    order: int = 40
    output_columns: Tuple[str, ...] = ("pre_drift_working_value", "d_drift_corrected")

    def __init__(self, monitor_name: str) -> None:
        self.monitor_name = monitor_name
        self.resolved_monitor: Optional[str] = None
        self.block_rows: np.ndarray = np.array([], dtype=float)
        self.block_means: np.ndarray = np.array([], dtype=float)
        self.block_sems: np.ndarray = np.array([], dtype=float)
        self.block_dofs: List[float] = []

    def fit(self, batch: Any) -> "BracketingDriftStage":
        batch.replicates["pre_drift_working_value"] = batch.replicates["working_value"].copy()
        canonical, _, _ = _resolve_monitor_rows(batch, self.monitor_name, "pre_drift_working_value")

        # Determine contiguous physical monitor blocks on the full sequence so
        # excluded monitor injections or non-unit row spacing do not split blocks.
        all_sorted = batch.replicates.sort_values("row").copy()
        if batch.drift_monitors and canonical in batch.drift_monitors:
            mon_obj = batch.drift_monitors[canonical]
            is_mon_all = all_sorted["sample_name"].apply(mon_obj.matches)
        else:
            is_mon_all = all_sorted["sample_name"].astype(str).str.strip().str.lower() == canonical.strip().lower()

        new_block = is_mon_all & (~is_mon_all.shift(fill_value=False))
        all_sorted["_blk_id"] = new_block.cumsum()

        mon_blocks = all_sorted[is_mon_all & (~all_sorted["excluded"])].dropna(
            subset=["row", "pre_drift_working_value"]
        )
        rows_list: List[float] = []
        means_list: List[float] = []
        sems_list: List[float] = []
        dofs_list: List[float] = []

        prec = float(batch.config.method_precision) if batch.config.method_precision > 0 else 0.0
        for _, grp in mon_blocks.groupby("_blk_id", sort=True):
            n_k = len(grp)
            rows_list.append(float(grp["row"].mean()))
            means_list.append(float(grp["pre_drift_working_value"].mean()))
            if n_k > 1:
                sem_emp = float(grp["pre_drift_working_value"].std(ddof=1) / np.sqrt(n_k))
                floor = prec / float(np.sqrt(n_k)) if prec > 0 else 0.0
                sem = max(sem_emp, floor)
                blk_dof = float(n_k - 1) if (prec <= 0.0 or sem_emp >= floor - 1e-12) else float("inf")
            else:
                sem = prec
                blk_dof = float("inf")
            sems_list.append(sem)
            dofs_list.append(blk_dof)

        if len(rows_list) < 2:
            raise ValueError(
                f"BracketingDriftStage requires at least 2 contiguous monitor blocks for '{self.monitor_name}'."
            )
        if np.any(np.diff(rows_list) <= 0):
            raise ValueError("Monitor block mean rows must be strictly increasing for bracketing interpolation.")

        self.resolved_monitor = canonical
        self.block_rows = np.array(rows_list, dtype=float)
        self.block_means = np.array(means_list, dtype=float)
        self.block_sems = np.array(sems_list, dtype=float)
        self.block_dofs = dofs_list
        return self

    def apply(self, batch: Any) -> None:
        row_vals = batch.replicates["row"].to_numpy(dtype=float)
        drift_offset = np.interp(row_vals, self.block_rows, self.block_means) - self.block_means[0]
        d_drift = batch.replicates["pre_drift_working_value"] - drift_offset
        batch.replicates["d_drift_corrected"] = d_drift
        batch.replicates["working_value"] = d_drift

    def export_params(self) -> Dict[str, Any]:
        return {
            "method": "bracketing",
            "monitor": self.resolved_monitor,
            "n_blocks": len(self.block_rows),
            "block_rows": self.block_rows.tolist(),
            "block_means": self.block_means.tolist(),
        }

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        if "row" not in summary_data.columns:
            return []
        params: List[PerturbationParam] = []
        for idx, (val, unc) in enumerate(zip(self.block_means, self.block_sems, strict=True)):
            if unc > 0:
                blk_dof = float(self.block_dofs[idx]) if idx < len(self.block_dofs) else float("inf")
                params.append(
                    PerturbationParam(
                        name=f"drift_block_{idx}",
                        category="drift",
                        value=float(val),
                        uncertainty=float(unc),
                        dof=blk_dof,
                    )
                )
        return params

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if "row" not in group_df.columns or len(self.block_rows) < 2:
            return 0.0
        r_samp = float(group_df["row"].mean())
        weights = np.zeros(len(self.block_rows), dtype=float)
        if r_samp <= self.block_rows[0]:
            weights[0] = 1.0
        elif r_samp >= self.block_rows[-1]:
            weights[-1] = 1.0
        else:
            hi = int(np.searchsorted(self.block_rows, r_samp, side="right"))
            lo = hi - 1
            span = float(self.block_rows[hi] - self.block_rows[lo])
            t = (r_samp - float(self.block_rows[lo])) / span if span > 0 else 0.0
            weights[lo] = 1.0 - t
            weights[hi] = t
        weights[0] -= 1.0  # subtract reference knot block_means[0]
        return float(np.sqrt(np.sum((weights * self.block_sems) ** 2)))

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        if "row" not in summary_data.columns:
            return values
        means_arr = np.array(
            [params.get(f"drift_block_{idx}", self.block_means[idx]) for idx in range(len(self.block_means))],
            dtype=float,
        )
        row_arr = summary_data["row"].to_numpy(dtype=float)
        offset = np.interp(row_arr, self.block_rows, means_arr) - means_arr[0]
        return values - offset

    def sync_batch_state(self, batch: Any) -> None:
        batch.drift_correction_applied = True
        batch.drift_monitor_used = self.resolved_monitor
        batch.drift_slope = None
        batch.drift_std_err = None
        batch.drift_ci95 = None
        batch.drift_p_value = None
        batch.drift_r2 = None
        batch.drift_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        DriftStage.clear_batch_state(batch)


class QuadraticDriftStage(CorrectionStage):
    """
    Quadratic polynomial drift correction centered at monitor mean row r_ref:
        y(r) = c0 + c1*(r - r_ref) + c2*(r - r_ref)^2
        d_corr = d_pre - [c1*(r - r_ref) + c2*(r - r_ref)^2]
    """

    name: str = "drift"
    order: int = 40
    output_columns: Tuple[str, ...] = ("pre_drift_working_value", "d_drift_corrected")

    def __init__(self, monitor_name: str) -> None:
        self.monitor_name = monitor_name
        self.resolved_monitor: Optional[str] = None
        self.r_ref: float = 0.0
        self.c0: float = 0.0
        self.c1: float = 0.0
        self.c2: float = 0.0
        self.se_c1: float = 0.0
        self.se_c2: float = 0.0
        self.ci95_c1: float = 0.0
        self.r_squared: float = 0.0
        self._param_cov_2x2: Optional[np.ndarray] = None

    def fit(self, batch: Any) -> "QuadraticDriftStage":
        batch.replicates["pre_drift_working_value"] = batch.replicates["working_value"].copy()
        canonical, _, mon_df = _resolve_monitor_rows(batch, self.monitor_name, "pre_drift_working_value")

        if len(mon_df) < 4:
            raise ValueError(
                f"QuadraticDriftStage requires at least 4 valid monitor replicates for '{self.monitor_name}'."
            )
        r_vals = mon_df["row"].to_numpy(dtype=float)
        if len(set(r_vals.tolist())) < 3:
            raise ValueError("QuadraticDriftStage requires at least 3 distinct monitor row positions.")

        y_vals = mon_df["pre_drift_working_value"].to_numpy(dtype=float)
        r_ref = float(np.mean(r_vals))
        dr = r_vals - r_ref
        x_mat = np.column_stack([np.ones_like(dr), dr, dr**2])

        coeffs, _, _, _ = np.linalg.lstsq(x_mat, y_vals, rcond=None)
        residuals = y_vals - (x_mat @ coeffs)
        rss = float(np.sum(residuals**2))
        dof = len(y_vals) - 3
        s2 = rss / dof if dof > 0 else 0.0
        try:
            cov = s2 * np.linalg.inv(x_mat.T @ x_mat)
        except np.linalg.LinAlgError:
            cov = s2 * np.linalg.pinv(x_mat.T @ x_mat)

        se_c1 = float(np.sqrt(max(float(cov[1, 1]), 0.0)))
        se_c2 = float(np.sqrt(max(float(cov[2, 2]), 0.0)))
        t_crit = float(sp_stats.t.ppf(0.975, dof)) if dof > 0 else 1.96
        ss_tot = float(np.sum((y_vals - np.mean(y_vals)) ** 2))
        r2 = 1.0 - (rss / ss_tot) if ss_tot > 0 else 1.0

        self.resolved_monitor = canonical
        self.r_ref = r_ref
        self.c0 = float(coeffs[0])
        self.c1 = float(coeffs[1])
        self.c2 = float(coeffs[2])
        self.se_c1 = se_c1
        self.se_c2 = se_c2
        self.ci95_c1 = float(t_crit * se_c1)
        self.r_squared = float(r2)
        self.dof = float(dof) if dof > 0 else float("inf")
        self._param_cov_2x2 = cov[1:3, 1:3].copy() if dof > 0 else None
        return self

    def apply(self, batch: Any) -> None:
        dr = batch.replicates["row"] - self.r_ref
        d_drift = batch.replicates["pre_drift_working_value"] - (self.c1 * dr + self.c2 * (dr**2))
        batch.replicates["d_drift_corrected"] = d_drift
        batch.replicates["working_value"] = d_drift

    def export_params(self) -> Dict[str, Any]:
        return {
            "method": "quadratic",
            "monitor": self.resolved_monitor,
            "slope": self.c1,
            "c1": self.c1,
            "c2": self.c2,
            "r_ref": self.r_ref,
            "se_c1": self.se_c1,
            "se_c2": self.se_c2,
            "r_squared": self.r_squared,
        }

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        if "row" not in summary_data.columns:
            return []
        params: List[PerturbationParam] = []
        if self.se_c1 > 0:
            params.append(
                PerturbationParam(
                    name="drift_c1",
                    category="drift",
                    value=self.c1,
                    uncertainty=self.se_c1,
                    dof=self.dof,
                )
            )
        if self.se_c2 > 0:
            params.append(
                PerturbationParam(
                    name="drift_c2",
                    category="drift",
                    value=self.c2,
                    uncertainty=self.se_c2,
                    dof=self.dof,
                )
            )
        return params

    def get_parameter_covariance(self, param_names: Sequence[str]) -> Optional[np.ndarray]:
        if self._param_cov_2x2 is not None and list(param_names) == ["drift_c1", "drift_c2"]:
            return self._param_cov_2x2.copy()
        return None

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        if "row" not in summary_data.columns:
            return values
        c1 = params.get("drift_c1", self.c1)
        c2 = params.get("drift_c2", self.c2)
        dr = summary_data["row"].to_numpy(dtype=float) - self.r_ref
        return values - (c1 * dr + c2 * (dr**2))

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if "row" not in group_df.columns:
            return 0.0
        dr = float(group_df["row"].mean()) - self.r_ref
        if self._param_cov_2x2 is not None:
            grad = np.array([dr, dr**2], dtype=float)
            return float(np.sqrt(max(0.0, float(grad @ self._param_cov_2x2 @ grad))))
        return float(np.sqrt((dr * self.se_c1) ** 2 + ((dr**2) * self.se_c2) ** 2))

    def sync_batch_state(self, batch: Any) -> None:
        batch.drift_correction_applied = True
        batch.drift_monitor_used = self.resolved_monitor
        batch.drift_slope = self.c1
        batch.drift_std_err = self.se_c1
        batch.drift_ci95 = self.ci95_c1
        batch.drift_p_value = None
        batch.drift_r2 = self.r_squared
        batch.drift_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        DriftStage.clear_batch_state(batch)
