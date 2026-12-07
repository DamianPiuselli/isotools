"""
Stage 1: Direct and indirect (varying-mass) blank corrections for CF-IRMS sequences.
"""

import warnings
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

from ..models import ReferenceMaterial
from ..utils.kragten import propagate_kragten
from .base import CorrectionStage, PerturbationParam


class BlankStage(CorrectionStage):
    """
    Mass-balance blank subtraction stage:
        A_net = A_raw - A_blk
        d_corr = (A_raw * d_raw - A_blk * d_blk) / A_net
    """

    name: str = "blank"
    order: int = 20
    output_columns: Tuple[str, ...] = ("area_net", "d_blank_corrected")

    def __init__(self, blank_identifier: str, area_column: Optional[str] = None) -> None:
        self.blank_identifier = str(blank_identifier)
        self.area_column = area_column
        self.resolved_area_column: str = ""
        self.mean_area: float = 0.0
        self.std_area: float = 0.0
        self.sem_area: float = 0.0
        self.mean_delta: float = 0.0
        self.std_delta: float = 0.0
        self.sem_delta: float = 0.0
        self.n_blanks: int = 0

    def is_blank_mask(self, df: pd.DataFrame) -> pd.Series:
        """Returns a boolean Series marking rows matching `blank_identifier`."""
        blank_id = self.blank_identifier.strip().lower()
        if not blank_id or "sample_name" not in df.columns:
            return pd.Series(False, index=df.index)
        return df["sample_name"].astype(str).str.strip().str.lower() == blank_id

    def fit(self, batch: Any) -> "BlankStage":
        valid = batch.replicates[~batch.replicates["excluded"]].copy()
        blank_mask = self.is_blank_mask(valid)
        blank_rows = valid[blank_mask]

        if blank_rows.empty:
            raise ValueError(f"No valid rows matching blank identifier '{self.blank_identifier}' found.")

        area_col = (
            self.area_column if self.area_column is not None else batch.find_preferred_area_column(batch.replicates)
        )
        if not area_col or area_col not in batch.replicates.columns:
            raise KeyError("Could not auto-detect a valid 'area' column for blank correction.")

        n_blk = len(blank_rows)
        a_blk = float(blank_rows[area_col].mean())
        a_blk_std = float(blank_rows[area_col].std()) if n_blk > 1 else 0.0
        a_blk_sem = float(a_blk_std / np.sqrt(n_blk)) if n_blk > 1 else 0.0

        d_blk = float(blank_rows["working_value"].mean())
        d_blk_std = float(blank_rows["working_value"].std()) if n_blk > 1 else 0.0
        d_blk_sem = float(d_blk_std / np.sqrt(n_blk)) if n_blk > 1 else 0.0

        self.resolved_area_column = area_col
        self.mean_area = a_blk
        self.std_area = a_blk_std
        self.sem_area = a_blk_sem
        self.mean_delta = d_blk
        self.std_delta = d_blk_std
        self.sem_delta = d_blk_sem
        self.n_blanks = n_blk
        self.dof = float(n_blk - 1) if n_blk >= 2 else float("inf")
        return self

    def apply(self, batch: Any) -> None:
        a_raw = batch.replicates[self.resolved_area_column]
        d_raw = batch.replicates["working_value"]

        a_net = a_raw - self.mean_area
        full_blank_mask = self.is_blank_mask(batch.replicates)

        invalid_mask = (~full_blank_mask) & (~batch.replicates["excluded"]) & a_net.notna() & (a_net <= 0)
        if invalid_mask.any():
            bad_rows = batch.replicates.loc[invalid_mask, "row"].tolist() if "row" in batch.replicates.columns else []
            warnings.warn(
                f"Blank subtraction yielded non-positive net peak area (area_net <= 0) "
                f"for row(s) {bad_rows}. Resulting blank-corrected delta set to NaN.",
                stacklevel=3,
            )

        valid_div = (~full_blank_mask) & a_net.notna() & (a_net > 0)
        d_corr_arr = np.full(len(batch.replicates), np.nan, dtype=float)
        d_corr_arr[full_blank_mask.values] = d_raw.values[full_blank_mask.values]
        valid_idx = valid_div.values
        d_corr_arr[valid_idx] = (
            a_raw.values[valid_idx] * d_raw.values[valid_idx] - self.mean_area * self.mean_delta
        ) / a_net.values[valid_idx]
        d_corr = pd.Series(d_corr_arr, index=batch.replicates.index)

        batch.replicates["area_net"] = a_net
        batch.replicates["d_blank_corrected"] = d_corr
        batch.replicates["working_value"] = d_corr

    def export_params(self) -> Dict[str, Any]:
        return {
            "identifier": self.blank_identifier,
            "area_column": self.resolved_area_column,
            "mean_area": self.mean_area,
            "std_area": self.std_area,
            "sem_area": self.sem_area,
            "mean_delta": self.mean_delta,
            "std_delta": self.std_delta,
            "sem_delta": self.sem_delta,
            "n": self.n_blanks,
        }

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        if self.resolved_area_column not in summary_data.columns:
            return []

        a_raw = summary_data[self.resolved_area_column].to_numpy(dtype=float)
        pos_margins = a_raw[(~np.isnan(a_raw)) & (a_raw > self.mean_area)] - self.mean_area
        params: List[PerturbationParam] = []

        if self.sem_area > 0 and pos_margins.size > 0:
            max_step = 0.25 * float(np.min(pos_margins))
            if max_step > 0:
                params.append(
                    PerturbationParam(
                        name="a_blk",
                        category="blank",
                        value=self.mean_area,
                        uncertainty=self.sem_area,
                        max_step=max_step,
                        dof=self.dof,
                    )
                )
        if self.sem_delta > 0:
            params.append(
                PerturbationParam(
                    name="d_blk",
                    category="blank",
                    value=self.mean_delta,
                    uncertainty=self.sem_delta,
                    dof=self.dof,
                )
            )
        return params

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        if self.resolved_area_column not in summary_data.columns:
            return values
        a_blk = params.get("a_blk", self.mean_area)
        d_blk = params.get("d_blk", self.mean_delta)
        a_raw = summary_data[self.resolved_area_column].to_numpy(dtype=float)
        a_net = a_raw - a_blk
        valid_div = (~np.isnan(a_net)) & (a_net > 0)
        out = np.full_like(values, np.nan, dtype=float)
        out[valid_div] = (a_raw[valid_div] * values[valid_div] - a_blk * d_blk) / a_net[valid_div]
        return out

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if self.resolved_area_column not in group_df.columns:
            return 0.0
        if self.sem_area <= 0 and self.sem_delta <= 0:
            return 0.0
        a_raw_mean = float(group_df[self.resolved_area_column].mean())
        d_raw_mean = float(group_df[pre_stage_col].mean())
        if a_raw_mean <= self.mean_area:
            return 0.0

        def blank_model(args: List[float]) -> float:
            ab, db = args
            return (a_raw_mean * d_raw_mean - ab * db) / (a_raw_mean - ab)

        _, u_b = propagate_kragten(blank_model, [self.mean_area, self.mean_delta], [self.sem_area, self.sem_delta])
        return float(u_b)

    def sync_batch_state(self, batch: Any) -> None:
        batch.blank_correction_applied = True
        batch.blank_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        super().clear_batch_state(batch)
        batch.blank_correction_applied = False
        batch.blank_info = None


class IndirectBlankStage(BlankStage):
    """
    Indirect (varying-mass) blank estimation and subtraction stage (Ohlsson & Wallmark, 1999;
    FIRMS GPG 3rd Ed.) using reference material replicates of varying peak area:

        delta_meas = c + m * T_i + theta_1 * (1 / A_i) + theta_2 * (-T_i / A_i)

    where A_blk = theta_2 / m and delta_blk = c + theta_1 / A_blk.
    """

    def __init__(
        self,
        standards: Sequence[Union[str, ReferenceMaterial]],
        area_column: Optional[str] = None,
    ) -> None:
        if not standards:
            raise ValueError("IndirectBlankStage requires at least one reference standard.")
        super().__init__(blank_identifier="Indirect (Varying-Mass)", area_column=area_column)
        self.standards = list(standards)
        self.resolved_standard_names: List[str] = []
        self.machine_offset: float = 0.0
        self.machine_scale: float = 1.0
        self.r_squared: float = 0.0
        self._param_cov_2x2: Optional[np.ndarray] = None

    def is_blank_mask(self, df: pd.DataFrame) -> pd.Series:
        """Indirect blank estimation has no empty-capsule rows to exclude from summaries."""
        return pd.Series(False, index=df.index)

    def fit(self, batch: Any) -> "IndirectBlankStage":
        refs = batch._resolve_standards(self.standards)
        self.resolved_standard_names = list(refs.keys())

        area_col = (
            self.area_column if self.area_column is not None else batch.find_preferred_area_column(batch.replicates)
        )
        if not area_col or area_col not in batch.replicates.columns:
            raise KeyError("Could not auto-detect a valid 'area' column for indirect blank estimation.")

        valid = batch.replicates[~batch.replicates["excluded"]].copy()
        valid["_std_can"] = valid["sample_name"].apply(lambda s: batch.get_canonical_name(s, refs))
        std_rows = valid[valid["_std_can"].notna()].dropna(subset=[area_col, "working_value"]).copy()
        std_rows = std_rows[std_rows[area_col] > 0].copy()

        if len(std_rows) < 4:
            raise ValueError(
                f"IndirectBlankStage requires at least 4 valid standard replicates with positive peak area (found {len(std_rows)})."
            )

        t_vals = np.array([refs[c].d_true for c in std_rows["_std_can"]], dtype=float)
        if len(set(t_vals.tolist())) < 2:
            raise ValueError("IndirectBlankStage requires at least 2 standards with distinct certified d_true values.")

        a_vals = std_rows[area_col].to_numpy(dtype=float)
        d_vals = std_rows["working_value"].to_numpy(dtype=float)

        y_vec = d_vals
        x_mat = np.column_stack([np.ones_like(a_vals), t_vals, 1.0 / a_vals, -t_vals / a_vals])

        rank = int(np.linalg.matrix_rank(x_mat))
        if rank < 4:
            raise ValueError("IndirectBlankStage design matrix is rank-deficient; vary peak areas across standards.")

        beta, _, _, _ = np.linalg.lstsq(x_mat, y_vec, rcond=None)
        c_hat, m_hat, theta1, theta2 = float(beta[0]), float(beta[1]), float(beta[2]), float(beta[3])
        if abs(m_hat) < 1e-12:
            raise ValueError("Estimated indirect blank scale slope is zero.")
        a_blk_hat = theta2 / m_hat
        if a_blk_hat <= 0.0:
            raise ValueError(f"Estimated indirect blank peak area must be positive (got A_blk={a_blk_hat:.4f}).")

        residuals = y_vec - (x_mat @ beta)
        rss = float(np.sum(residuals**2))
        dof = len(y_vec) - 4
        if dof > 0:
            s2 = rss / dof
            xtx = x_mat.T @ x_mat
            try:
                cov_beta = s2 * np.linalg.inv(xtx)
            except np.linalg.LinAlgError:
                cov_beta = s2 * np.linalg.pinv(xtx)
        else:
            cov_beta = np.zeros((4, 4), dtype=float)

        d_blk_hat = c_hat + (theta1 / a_blk_hat)
        jac = np.array(
            [
                [0.0, -theta2 / (m_hat**2), 0.0, 1.0 / m_hat],
                [1.0, theta1 / theta2, m_hat / theta2, -(m_hat * theta1) / (theta2**2)],
            ],
            dtype=float,
        )
        cov_blk = jac @ cov_beta @ jac.T
        var_a_blk = max(float(cov_blk[0, 0]), 0.0)
        var_d_blk = max(float(cov_blk[1, 1]), 0.0)

        ss_tot = float(np.sum((y_vec - np.mean(y_vec)) ** 2))
        r2 = 1.0 - (rss / ss_tot) if ss_tot > 0 else 1.0

        self.resolved_area_column = area_col
        self.mean_area = float(a_blk_hat)
        self.std_area = float(np.sqrt(var_a_blk))
        self.sem_area = float(np.sqrt(var_a_blk))
        self.mean_delta = float(d_blk_hat)
        self.std_delta = float(np.sqrt(var_d_blk))
        self.sem_delta = float(np.sqrt(var_d_blk))
        self.n_blanks = len(std_rows)
        self.machine_offset = c_hat
        self.machine_scale = m_hat
        self.r_squared = float(r2)
        self.dof = float(dof) if dof > 0 else float("inf")
        self._param_cov_2x2 = cov_blk if dof > 0 else None
        return self

    def get_parameter_covariance(self, param_names: Sequence[str]) -> Optional[np.ndarray]:
        if self._param_cov_2x2 is not None and list(param_names) == ["a_blk", "d_blk"]:
            return self._param_cov_2x2.copy()
        return None

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if self._param_cov_2x2 is None or self.resolved_area_column not in group_df.columns:
            return super().compute_legacy_uncertainty(group_df, pre_stage_col, anchor_rows)
        a_raw_mean = float(group_df[self.resolved_area_column].mean())
        d_raw_mean = float(group_df[pre_stage_col].mean())
        a_net = a_raw_mean - self.mean_area
        if a_net <= 0.0:
            return 0.0
        grad = np.array(
            [
                (a_raw_mean * (d_raw_mean - self.mean_delta)) / (a_net**2),
                -self.mean_area / a_net,
            ],
            dtype=float,
        )
        return float(np.sqrt(max(0.0, float(grad @ self._param_cov_2x2 @ grad))))

    def export_params(self) -> Dict[str, Any]:
        params = super().export_params()
        params["method"] = "indirect_varying_mass"
        params["standards"] = list(self.resolved_standard_names)
        params["machine_offset"] = self.machine_offset
        params["machine_scale"] = self.machine_scale
        params["r_squared"] = self.r_squared
        return params
