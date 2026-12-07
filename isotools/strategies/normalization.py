"""
Standard normalization strategies for IRMS data.
"""

from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from ..models import ReferenceMaterial
from ..utils.kragten import propagate_kragten_budget
from .abstract import CalibrationStrategy


def _append_budget_columns(
    summary_df: pd.DataFrame,
    var_meas_list,
    var_anchors_list,
    slope: float,
) -> pd.DataFrame:
    """
    Combines calibration variance components with pre-calibration variance components
    (blank, linearity, drift) and computes percentage variance budget columns.

    If pre-normalized variances ('var_blank', 'var_linearity', 'var_drift') are already
    present on `summary_df` (from joint end-to-end Kragten perturbation), they are used
    directly; otherwise working-scale uncertainties ('u_blank', 'u_linearity', 'u_drift')
    are scaled by 1 / slope^2.
    """
    inv_m2 = 1.0 / (slope**2) if slope != 0 else 1.0
    n_rows = len(summary_df)

    if "var_blank" in summary_df.columns:
        var_blank = summary_df["var_blank"].fillna(0.0).values.astype(float)
    else:
        u_blank_w = summary_df["u_blank"].fillna(0.0).values if "u_blank" in summary_df.columns else np.zeros(n_rows)
        var_blank = (u_blank_w**2) * inv_m2

    if "var_linearity" in summary_df.columns:
        var_lin = summary_df["var_linearity"].fillna(0.0).values.astype(float)
    else:
        u_lin_w = (
            summary_df["u_linearity"].fillna(0.0).values if "u_linearity" in summary_df.columns else np.zeros(n_rows)
        )
        var_lin = (u_lin_w**2) * inv_m2

    if "var_drift" in summary_df.columns:
        var_drift = summary_df["var_drift"].fillna(0.0).values.astype(float)
    else:
        u_drift_w = summary_df["u_drift"].fillna(0.0).values if "u_drift" in summary_df.columns else np.zeros(n_rows)
        var_drift = (u_drift_w**2) * inv_m2

    var_meas = np.asarray(var_meas_list, dtype=float)
    var_anchors = np.asarray(var_anchors_list, dtype=float)

    total_var = var_meas + var_anchors + var_blank + var_lin + var_drift
    u_combined = np.sqrt(total_var)

    summary_df["combined_uncertainty"] = u_combined

    # Avoid division by zero when total_var == 0
    safe_total = np.where(total_var > 0, total_var, 1.0)
    summary_df["pct_measurement"] = np.where(total_var > 0, 100.0 * var_meas / safe_total, 0.0)
    summary_df["pct_anchors"] = np.where(total_var > 0, 100.0 * var_anchors / safe_total, 0.0)
    summary_df["pct_blank"] = np.where(total_var > 0, 100.0 * var_blank / safe_total, 0.0)
    summary_df["pct_linearity"] = np.where(total_var > 0, 100.0 * var_lin / safe_total, 0.0)
    summary_df["pct_drift"] = np.where(total_var > 0, 100.0 * var_drift / safe_total, 0.0)

    return summary_df


class TwoPointLinear(CalibrationStrategy):  # pylint: disable=too-many-instance-attributes
    """
    Standard 2-Point Linear Normalization.

    Equation: y = mx + b
    Slope (m) = (R2 - R1) / (T2 - T1)
    """

    def __init__(self):
        super().__init__()
        self.name1 = ""
        self.name2 = ""
        self.r1 = 0.0
        self.u_r1 = 0.0
        self.r2 = 0.0
        self.u_r2 = 0.0
        self.t1 = 0.0
        self.u_t1 = 0.0
        self.t2 = 0.0
        self.u_t2 = 0.0

    def fit(self, anchor_stats: pd.DataFrame, refs: Dict[str, ReferenceMaterial]):
        """Fits the 2-point linear model."""
        if len(anchor_stats) != 2:
            raise ValueError(f"TwoPointLinear requires exactly 2 anchor standards. Found {len(anchor_stats)}.")

        sorted_names = sorted(anchor_stats.index, key=lambda n: refs[n].d_true)
        name1, name2 = sorted_names[0], sorted_names[1]
        self.name1 = name1
        self.name2 = name2

        self.r1 = float(anchor_stats.loc[name1, "mean"])
        self.u_r1 = float(anchor_stats.loc[name1, "sem"])
        self.r2 = float(anchor_stats.loc[name2, "mean"])
        self.u_r2 = float(anchor_stats.loc[name2, "sem"])

        self.t1 = float(refs[name1].d_true)
        self.u_t1 = float(refs[name1].u_true)
        self.t2 = float(refs[name2].d_true)
        self.u_t2 = float(refs[name2].u_true)

        if self.t2 == self.t1:
            raise ValueError("TwoPointLinear anchors must have distinct certified d_true values.")
        if self.r2 == self.r1:
            raise ValueError("Calibration slope is zero: anchor measured means are identical.")

        self.slope = (self.r2 - self.r1) / (self.t2 - self.t1)
        self.intercept = self.r1 - (self.slope * self.t1)
        self.r_squared = 1.0

    def get_anchor_arrays(self) -> Tuple[List[str], np.ndarray, np.ndarray]:
        """Returns anchor names, measured means, and certified values in fit order."""
        return (
            [self.name1, self.name2],
            np.array([self.r1, self.r2], dtype=float),
            np.array([self.t1, self.t2], dtype=float),
        )

    def predict_from_anchor_means(
        self,
        anchor_means: np.ndarray,
        anchor_trues: np.ndarray,
        sample_means: np.ndarray,
    ) -> np.ndarray:
        """Vectorized 2-point inverse prediction from perturbed anchor and sample means."""
        r1, r2 = float(anchor_means[0]), float(anchor_means[1])
        t1, t2 = float(anchor_trues[0]), float(anchor_trues[1])
        if t2 == t1:
            raise ValueError("TwoPointLinear anchors must have distinct certified d_true values.")
        m = (r2 - r1) / (t2 - t1)
        if m == 0.0:
            raise ValueError("Calibration slope is zero: anchor measured means are identical.")
        b = r1 - (m * t1)
        return (np.asarray(sample_means, dtype=float) - b) / m

    def apply(self, df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        """Vectorized correction for row-level data."""
        df = df.copy()
        df[f"corrected_{target_col}"] = (df[target_col] - self.intercept) / self.slope
        return df

    def propagate(self, summary_df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        """Runs Kragten propagation and records variance budget components."""
        var_meas_list = []
        var_anchors_list = []
        var_r1_list = []
        var_r2_list = []

        curve_params = [self.r1, self.r2, self.t1, self.t2]
        curve_uncs = [self.u_r1, self.u_r2, self.u_t1, self.u_t2]
        param_names = ["measurement", "r1", "r2", "t", "t"]
        unc_col = "u_measurement" if "u_measurement" in summary_df.columns else "sem"

        def prediction_model(args):
            r_s, r1, r2, t1, t2 = args
            m = (r2 - r1) / (t2 - t1)
            b = r1 - (m * t1)
            return (r_s - b) / m

        for _, row in summary_df.iterrows():
            r_samp = row["mean"]
            u_samp = row[unc_col]

            _, _, contribs = propagate_kragten_budget(
                model_func=prediction_model,
                params=[r_samp] + curve_params,
                uncertainties=[u_samp] + curve_uncs,
                param_names=param_names,
            )
            var_meas_list.append(contribs["measurement"])
            var_r1_list.append(contribs["r1"])
            var_r2_list.append(contribs["r2"])
            var_anchors_list.append(contribs["r1"] + contribs["r2"] + contribs["t"])

        self._anchor_meas_vars = {
            self.name1: np.asarray(var_r1_list, dtype=float),
            self.name2: np.asarray(var_r2_list, dtype=float),
        }
        summary_df = summary_df.copy()
        summary_df[f"corrected_{target_col}"] = (summary_df["mean"] - self.intercept) / self.slope

        return _append_budget_columns(summary_df, var_meas_list, var_anchors_list, self.slope)


class MultiPointLinear(CalibrationStrategy):
    """
    Multi-Point Linear Normalization using Ordinary Least Squares (OLS).

    Propagates sample repeatability and anchor measured/certified uncertainties via
    the Kragten method (aligned with FIRMS / GUM). When 3+ anchors are present,
    evaluates OLS residual standard error (s_y/x) and chi-squared lack-of-fit
    diagnostics without artificially inflating sample uncertainty.
    """

    def __init__(self):
        super().__init__()
        self.anchors_data = []
        self.residual_std_err = 0.0
        self.reduced_chi_squared = 0.0
        self.lack_of_fit_pvalue = 1.0

    def fit(self, anchor_stats: pd.DataFrame, refs: Dict[str, ReferenceMaterial]):
        """Fits the multi-point linear model using OLS."""
        self.anchors_data = []
        x_raw = []
        y_true = []

        for name in anchor_stats.index:
            std = refs[name]
            raw_mean = float(anchor_stats.loc[name, "mean"])
            raw_sem = float(anchor_stats.loc[name, "sem"])
            true_val = float(std.d_true)
            true_unc = float(std.u_true)

            self.anchors_data.append(
                {
                    "name": name,
                    "raw_mean": raw_mean,
                    "raw_sem": raw_sem,
                    "true_val": true_val,
                    "true_unc": true_unc,
                }
            )
            x_raw.append(raw_mean)
            y_true.append(true_val)

        if len(x_raw) < 2:
            raise ValueError("MultiPointLinear requires at least 2 anchor standards.")
        if len(set(y_true)) < 2:
            raise ValueError("MultiPointLinear requires anchors with at least two distinct certified d_true values.")

        slope, intercept, r_value, _, _ = sp_stats.linregress(y_true, x_raw)
        if slope == 0.0:
            raise ValueError(
                "Calibration slope is zero: anchor measured means show no correlation with certified values."
            )

        self.slope = float(slope)
        self.intercept = float(intercept)
        self.r_squared = float(r_value**2)

        k_anc = len(x_raw)
        if k_anc >= 3:
            y_arr = np.array(y_true, dtype=float)
            x_arr = np.array(x_raw, dtype=float)
            residuals = x_arr - (self.slope * y_arr + self.intercept)
            dof = k_anc - 2
            self.residual_std_err = float(np.sqrt(np.sum(residuals**2) / dof))

            sigma_sq = np.array(
                [a["raw_sem"] ** 2 + (self.slope * a["true_unc"]) ** 2 for a in self.anchors_data],
                dtype=float,
            )
            if np.all(sigma_sq > 0):
                chi2_stat = float(np.sum((residuals**2) / sigma_sq))
                self.reduced_chi_squared = chi2_stat / dof
                self.lack_of_fit_pvalue = float(sp_stats.chi2.sf(chi2_stat, df=dof))
            elif np.allclose(residuals, 0.0, atol=1e-12):
                self.reduced_chi_squared = 0.0
                self.lack_of_fit_pvalue = 1.0
            else:
                self.reduced_chi_squared = float("inf")
                self.lack_of_fit_pvalue = 0.0
        else:
            self.residual_std_err = 0.0
            self.reduced_chi_squared = 0.0
            self.lack_of_fit_pvalue = 1.0

    def get_anchor_arrays(self) -> Tuple[List[str], np.ndarray, np.ndarray]:
        """Returns anchor names, measured means, and certified values in fit order."""
        return (
            [a["name"] for a in self.anchors_data],
            np.array([a["raw_mean"] for a in self.anchors_data], dtype=float),
            np.array([a["true_val"] for a in self.anchors_data], dtype=float),
        )

    def predict_from_anchor_means(
        self,
        anchor_means: np.ndarray,
        anchor_trues: np.ndarray,
        sample_means: np.ndarray,
    ) -> np.ndarray:
        """Vectorized closed-form 1D OLS inverse prediction."""
        t_arr = np.asarray(anchor_trues, dtype=float)
        r_arr = np.asarray(anchor_means, dtype=float)
        t_mean = float(np.mean(t_arr))
        r_mean = float(np.mean(r_arr))
        dt = t_arr - t_mean
        s_tt = float(np.sum(dt * dt))
        if s_tt == 0.0:
            raise ValueError("Calibration anchors must have distinct certified d_true values.")
        m = float(np.sum(dt * (r_arr - r_mean)) / s_tt)
        if m == 0.0:
            raise ValueError("Calibration slope is zero.")
        b = r_mean - m * t_mean
        return (np.asarray(sample_means, dtype=float) - b) / m

    def apply(self, df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        """Vectorized correction for row-level data."""
        df = df.copy()
        df[f"corrected_{target_col}"] = (df[target_col] - self.intercept) / self.slope
        return df

    def propagate(self, summary_df: pd.DataFrame, target_col: str) -> pd.DataFrame:  # pylint: disable=too-many-locals
        """
        Runs vectorized Kragten propagation over sample repeatability and anchor
        measured/certified uncertainties.
        """
        unc_col = "u_measurement" if "u_measurement" in summary_df.columns else "sem"
        r_samp = summary_df["mean"].values.astype(float)
        u_samp = summary_df[unc_col].values.astype(float)

        _, r_anc, t_anc = self.get_anchor_arrays()
        u_r_anc = np.array([a["raw_sem"] for a in self.anchors_data], dtype=float)
        u_t_anc = np.array([a["true_unc"] for a in self.anchors_data], dtype=float)

        y0 = self.predict_from_anchor_means(r_anc, t_anc, r_samp)
        valid_u_samp = np.where((u_samp != 0) & (~np.isnan(u_samp)), u_samp, 0.0)
        var_meas = (valid_u_samp / self.slope) ** 2

        var_anchors = np.zeros(len(summary_df), dtype=float)
        self._anchor_meas_vars = {}
        for idx in range(len(self.anchors_data)):
            anc_name = str(self.anchors_data[idx]["name"])
            if u_r_anc[idx] != 0 and not np.isnan(u_r_anc[idx]):
                r_pert = r_anc.copy()
                r_pert[idx] += u_r_anc[idx]
                y_p = self.predict_from_anchor_means(r_pert, t_anc, r_samp)
                v_r = (y_p - y0) ** 2
                var_anchors += v_r
                self._anchor_meas_vars[anc_name] = v_r
            else:
                self._anchor_meas_vars[anc_name] = np.zeros(len(summary_df), dtype=float)

            if u_t_anc[idx] != 0 and not np.isnan(u_t_anc[idx]):
                t_pert = t_anc.copy()
                t_pert[idx] += u_t_anc[idx]
                y_p = self.predict_from_anchor_means(r_anc, t_pert, r_samp)
                var_anchors += (y_p - y0) ** 2

        summary_df = summary_df.copy()
        summary_df[f"corrected_{target_col}"] = (summary_df["mean"] - self.intercept) / self.slope

        return _append_budget_columns(summary_df, var_meas, var_anchors, self.slope)


class SinglePointOffset(CalibrationStrategy):
    """
    Single-Point Offset Normalization (Shift/Offset Correction).

    Formula:
        offset = raw_anchor_mean - true_anchor_val
        corrected = raw_value - offset
    """

    def __init__(self):
        super().__init__()
        self.anchor_name = ""
        self.r_anchor = 0.0
        self.u_r_anchor = 0.0
        self.t_anchor = 0.0
        self.u_t_anchor = 0.0
        self.offset = 0.0

    def fit(self, anchor_stats: pd.DataFrame, refs: Dict[str, ReferenceMaterial]):
        """Fits the single-point offset model."""
        if len(anchor_stats) != 1:
            raise ValueError(f"SinglePointOffset requires exactly 1 anchor standard. Found {len(anchor_stats)}.")
        name = anchor_stats.index[0]
        std = refs[name]

        self.anchor_name = name
        self.r_anchor = float(anchor_stats.loc[name, "mean"])
        self.u_r_anchor = float(anchor_stats.loc[name, "sem"])
        self.t_anchor = float(std.d_true)
        self.u_t_anchor = float(std.u_true)

        self.offset = self.r_anchor - self.t_anchor
        self.slope = 1.0
        self.intercept = self.offset
        self.r_squared = 1.0

    def get_anchor_arrays(self) -> Tuple[List[str], np.ndarray, np.ndarray]:
        """Returns anchor name, measured mean, and certified value."""
        return (
            [self.anchor_name],
            np.array([self.r_anchor], dtype=float),
            np.array([self.t_anchor], dtype=float),
        )

    def predict_from_anchor_means(
        self,
        anchor_means: np.ndarray,
        anchor_trues: np.ndarray,
        sample_means: np.ndarray,
    ) -> np.ndarray:
        """Vectorized single-point offset prediction."""
        offset = float(anchor_means[0]) - float(anchor_trues[0])
        return np.asarray(sample_means, dtype=float) - offset

    def apply(self, df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        """Vectorized correction subtracting constant offset."""
        df = df.copy()
        df[f"corrected_{target_col}"] = df[target_col] - self.offset
        return df

    def propagate(self, summary_df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        """Runs Kragten uncertainty propagation for single-point offset."""
        var_meas_list = []
        var_anchors_list = []
        var_r_anc_list = []
        unc_col = "u_measurement" if "u_measurement" in summary_df.columns else "sem"

        def prediction_model(args):
            r_s, r_anc, t_anc = args
            return r_s - (r_anc - t_anc)

        for _, row in summary_df.iterrows():
            r_samp = row["mean"]
            u_samp = row[unc_col]

            _, _, contribs = propagate_kragten_budget(
                model_func=prediction_model,
                params=[r_samp, self.r_anchor, self.t_anchor],
                uncertainties=[u_samp, self.u_r_anchor, self.u_t_anchor],
                param_names=["measurement", "r_anc", "t_anc"],
            )
            var_meas_list.append(contribs["measurement"])
            var_r_anc_list.append(contribs["r_anc"])
            var_anchors_list.append(contribs["r_anc"] + contribs["t_anc"])

        self._anchor_meas_vars = {self.anchor_name: np.asarray(var_r_anc_list, dtype=float)}
        summary_df = summary_df.copy()
        summary_df[f"corrected_{target_col}"] = summary_df["mean"] - self.offset

        return _append_budget_columns(summary_df, var_meas_list, var_anchors_list, self.slope)
