"""
Weighted Least Squares (WLS) and York (2004) errors-in-variables calibration strategies.
"""

import warnings
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from ..models import ReferenceMaterial
from .abstract import CalibrationStrategy
from .normalization import _append_budget_columns


@dataclass(frozen=True)
class YorkFitResult:
    """Result container for York et al. (2004) bivariate straight-line regression."""

    slope: float
    intercept: float
    slope_std_err: float
    intercept_std_err: float
    chi_squared: float
    reduced_chi_squared: float
    lack_of_fit_pvalue: float
    n_iter: int


def fit_york(  # pylint: disable=too-many-locals
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray,
    sx: Sequence[float] | np.ndarray,
    sy: Sequence[float] | np.ndarray,
    r: Optional[Sequence[float] | np.ndarray] = None,
    tol: float = 1e-12,
    max_iter: int = 200,
) -> YorkFitResult:
    """
    Fits y = b*x + a accounting for uncertainties in both x (sx) and y (sy)
    using the unified York et al. (2004) equations in singularity-safe sigma^2 form.
    """
    x_arr = np.asarray(x, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    sx_arr = np.asarray(sx, dtype=float)
    sy_arr = np.asarray(sy, dtype=float)
    r_arr = np.zeros_like(x_arr) if r is None else np.asarray(r, dtype=float)

    n = len(x_arr)
    if n < 2:
        raise ValueError("fit_york requires at least 2 data points.")
    if len(set(x_arr.tolist())) < 2:
        raise ValueError("fit_york requires at least 2 distinct x values.")
    if np.any(sx_arr < 0) or np.any(sy_arr < 0):
        raise ValueError("Standard deviations sx and sy cannot be negative.")
    if not np.all(np.isfinite(r_arr)) or np.any(np.abs(r_arr) >= 1.0):
        raise ValueError("Correlation coefficients r must satisfy |r| < 1.")

    if np.all(sx_arr == 0) and np.all(sy_arr == 0):
        sy_eff = np.ones_like(sy_arr)
    elif np.any((sx_arr == 0) & (sy_arr == 0)):
        # If an individual point has exact zero variance in both axes, use small floor on sy
        sy_eff = np.where((sx_arr == 0) & (sy_arr == 0), 1e-12, sy_arr)
    else:
        sy_eff = sy_arr

    # Initial OLS slope guess
    slope_init, _, _, _, _ = sp_stats.linregress(x_arr, y_arr)
    b = float(slope_init)

    w_arr = np.ones(n, dtype=float)
    x_bar = 0.0
    y_bar = 0.0
    beta = np.zeros(n, dtype=float)
    n_iter = 0
    converged = False

    for it in range(1, max_iter + 1):
        n_iter = it
        denom = sy_eff**2 + (b**2) * (sx_arr**2) - 2.0 * b * r_arr * sx_arr * sy_eff
        denom = np.maximum(denom, 1e-30)
        w_arr = 1.0 / denom
        w_sum = float(np.sum(w_arr))
        x_bar = float(np.sum(w_arr * x_arr) / w_sum)
        y_bar = float(np.sum(w_arr * y_arr) / w_sum)

        u_vec = x_arr - x_bar
        v_vec = y_arr - y_bar
        beta = w_arr * (u_vec * (sy_eff**2) + b * v_vec * (sx_arr**2) - (b * u_vec + v_vec) * r_arr * sx_arr * sy_eff)

        denom_b = float(np.sum(w_arr * beta * u_vec))
        if denom_b == 0.0:
            converged = True
            break
        b_new = float(np.sum(w_arr * beta * v_vec) / denom_b)
        if abs(b_new - b) < tol:
            b = b_new
            converged = True
            break
        b = b_new

    if not converged:
        warnings.warn(f"fit_york did not converge within {max_iter} iterations.", RuntimeWarning, stacklevel=2)

    # Recompute final weights/centroids at converged b
    denom = np.maximum(sy_eff**2 + (b**2) * (sx_arr**2) - 2.0 * b * r_arr * sx_arr * sy_eff, 1e-30)
    w_arr = 1.0 / denom
    w_sum = float(np.sum(w_arr))
    x_bar = float(np.sum(w_arr * x_arr) / w_sum)
    y_bar = float(np.sum(w_arr * y_arr) / w_sum)
    u_vec = x_arr - x_bar
    v_vec = y_arr - y_bar
    beta = w_arr * (u_vec * (sy_eff**2) + b * v_vec * (sx_arr**2) - (b * u_vec + v_vec) * r_arr * sx_arr * sy_eff)

    a = float(y_bar - b * x_bar)
    x_adj = x_bar + beta
    x_adj_bar = float(np.sum(w_arr * x_adj) / w_sum)
    u_adj = x_adj - x_adj_bar

    info_b = float(np.sum(w_arr * (u_adj**2)))
    se_b = float(1.0 / np.sqrt(info_b)) if info_b > 0 else 0.0
    se_a = float(np.sqrt(1.0 / w_sum + (x_adj_bar**2) * (se_b**2)))

    residuals = y_arr - (b * x_arr + a)
    chi2 = float(np.sum(w_arr * (residuals**2)))
    if n >= 3:
        dof = n - 2
        mswd = chi2 / dof
        pval = float(sp_stats.chi2.sf(chi2, df=dof))
    else:
        mswd = 0.0
        pval = 1.0

    return YorkFitResult(
        slope=float(b),
        intercept=a,
        slope_std_err=se_b,
        intercept_std_err=se_a,
        chi_squared=chi2,
        reduced_chi_squared=float(mswd),
        lack_of_fit_pvalue=pval,
        n_iter=n_iter,
    )


class WeightedLinear(CalibrationStrategy):
    """
    Multi-Point Weighted Least Squares (WLS) normalization weighting each anchor
    by inverse measurement variance (1 / u_r^2).
    """

    def __init__(self) -> None:
        super().__init__()
        self.anchors_data: List[Dict[str, float | str]] = []
        self.weights: np.ndarray = np.array([], dtype=float)
        self.residual_std_err: float = 0.0
        self.reduced_chi_squared: float = 0.0
        self.lack_of_fit_pvalue: float = 1.0

    def fit(self, anchor_stats: pd.DataFrame, refs: Dict[str, ReferenceMaterial]) -> None:
        self.anchors_data = []
        x_raw: List[float] = []
        y_true: List[float] = []
        u_r_list: List[float] = []

        for name in anchor_stats.index:
            std = refs[name]
            raw_mean = float(anchor_stats.loc[name, "mean"])
            raw_sem = float(anchor_stats.loc[name, "sem"])
            true_val = float(std.d_true)
            true_unc = float(std.u_true)

            self.anchors_data.append(
                {
                    "name": str(name),
                    "raw_mean": raw_mean,
                    "raw_sem": raw_sem,
                    "true_val": true_val,
                    "true_unc": true_unc,
                }
            )
            x_raw.append(raw_mean)
            y_true.append(true_val)
            u_r_list.append(raw_sem)

        if len(x_raw) < 2:
            raise ValueError("WeightedLinear requires at least 2 anchor standards.")
        if len(set(y_true)) < 2:
            raise ValueError("WeightedLinear requires anchors with at least two distinct certified d_true values.")

        t_arr = np.array(y_true, dtype=float)
        r_arr = np.array(x_raw, dtype=float)
        u_r_arr = np.array(u_r_list, dtype=float)
        if np.all(u_r_arr > 0):
            w_arr = 1.0 / (u_r_arr**2)
        else:
            w_arr = np.ones_like(r_arr)

        w_sum = float(np.sum(w_arr))
        t_mean = float(np.sum(w_arr * t_arr) / w_sum)
        r_mean = float(np.sum(w_arr * r_arr) / w_sum)
        dt = t_arr - t_mean
        s_tt = float(np.sum(w_arr * dt * dt))
        if s_tt == 0.0:
            raise ValueError("Calibration anchors must have distinct certified d_true values.")
        slope = float(np.sum(w_arr * dt * (r_arr - r_mean)) / s_tt)
        if slope == 0.0:
            raise ValueError("Calibration slope is zero.")
        intercept = float(r_mean - slope * t_mean)

        ss_res_w = float(np.sum(w_arr * ((r_arr - (slope * t_arr + intercept)) ** 2)))
        ss_tot_w = float(np.sum(w_arr * ((r_arr - r_mean) ** 2)))
        r2 = 1.0 - (ss_res_w / ss_tot_w) if ss_tot_w > 0 else 1.0

        self.weights = w_arr
        self.slope = slope
        self.intercept = intercept
        self.r_squared = float(r2)

        k_anc = len(x_raw)
        if k_anc >= 3:
            residuals = r_arr - (self.slope * t_arr + self.intercept)
            dof = k_anc - 2
            self.residual_std_err = float(np.sqrt(np.sum(residuals**2) / dof))
            sigma_sq = np.array(
                [float(a["raw_sem"]) ** 2 + (self.slope * float(a["true_unc"])) ** 2 for a in self.anchors_data],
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
        return (
            [str(a["name"]) for a in self.anchors_data],
            np.array([float(a["raw_mean"]) for a in self.anchors_data], dtype=float),
            np.array([float(a["true_val"]) for a in self.anchors_data], dtype=float),
        )

    def predict_from_anchor_means(
        self,
        anchor_means: np.ndarray,
        anchor_trues: np.ndarray,
        sample_means: np.ndarray,
    ) -> np.ndarray:
        t_arr = np.asarray(anchor_trues, dtype=float)
        r_arr = np.asarray(anchor_means, dtype=float)
        w_arr = self.weights if len(self.weights) == len(t_arr) else np.ones_like(t_arr)
        w_sum = float(np.sum(w_arr))
        t_mean = float(np.sum(w_arr * t_arr) / w_sum)
        r_mean = float(np.sum(w_arr * r_arr) / w_sum)
        dt = t_arr - t_mean
        s_tt = float(np.sum(w_arr * dt * dt))
        if s_tt == 0.0:
            raise ValueError("Calibration anchors must have distinct certified d_true values.")
        m = float(np.sum(w_arr * dt * (r_arr - r_mean)) / s_tt)
        if m == 0.0:
            raise ValueError("Calibration slope is zero.")
        b = r_mean - m * t_mean
        return (np.asarray(sample_means, dtype=float) - b) / m

    def apply(self, df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        df = df.copy()
        df[f"corrected_{target_col}"] = (df[target_col] - self.intercept) / self.slope
        return df

    def propagate(self, summary_df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        unc_col = "u_measurement" if "u_measurement" in summary_df.columns else "sem"
        r_samp = summary_df["mean"].to_numpy(dtype=float)
        u_samp = summary_df[unc_col].to_numpy(dtype=float)

        _, r_anc, t_anc = self.get_anchor_arrays()
        u_r_anc = np.array([float(a["raw_sem"]) for a in self.anchors_data], dtype=float)
        u_t_anc = np.array([float(a["true_unc"]) for a in self.anchors_data], dtype=float)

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


class YorkLinear(CalibrationStrategy):
    """
    Errors-in-variables linear calibration using York et al. (2004), jointly accounting
    for anchor measurement uncertainty (u_r) and certified RM uncertainty (u_true).
    """

    def __init__(self) -> None:
        super().__init__()
        self.anchors_data: List[Dict[str, float | str]] = []
        self.u_r_anc: np.ndarray = np.array([], dtype=float)
        self.u_t_anc: np.ndarray = np.array([], dtype=float)
        self.slope_std_err: float = 0.0
        self.intercept_std_err: float = 0.0
        self.residual_std_err: float = 0.0
        self.reduced_chi_squared: float = 0.0
        self.lack_of_fit_pvalue: float = 1.0

    def fit(self, anchor_stats: pd.DataFrame, refs: Dict[str, ReferenceMaterial]) -> None:
        self.anchors_data = []
        x_raw: List[float] = []
        y_true: List[float] = []
        u_r_list: List[float] = []
        u_t_list: List[float] = []

        for name in anchor_stats.index:
            std = refs[name]
            raw_mean = float(anchor_stats.loc[name, "mean"])
            raw_sem = float(anchor_stats.loc[name, "sem"])
            true_val = float(std.d_true)
            true_unc = float(std.u_true)

            self.anchors_data.append(
                {
                    "name": str(name),
                    "raw_mean": raw_mean,
                    "raw_sem": raw_sem,
                    "true_val": true_val,
                    "true_unc": true_unc,
                }
            )
            x_raw.append(raw_mean)
            y_true.append(true_val)
            u_r_list.append(raw_sem)
            u_t_list.append(true_unc)

        if len(x_raw) < 2:
            raise ValueError("YorkLinear requires at least 2 anchor standards.")
        if len(set(y_true)) < 2:
            raise ValueError("YorkLinear requires anchors with at least two distinct certified d_true values.")

        t_arr = np.array(y_true, dtype=float)
        r_arr = np.array(x_raw, dtype=float)
        u_t_arr = np.array(u_t_list, dtype=float)
        u_r_arr = np.array(u_r_list, dtype=float)

        fit_res = fit_york(t_arr, r_arr, u_t_arr, u_r_arr)
        if fit_res.slope == 0.0:
            raise ValueError("Calibration slope is zero.")

        self.u_r_anc = u_r_arr
        self.u_t_anc = u_t_arr
        self.slope = fit_res.slope
        self.intercept = fit_res.intercept
        self.slope_std_err = fit_res.slope_std_err
        self.intercept_std_err = fit_res.intercept_std_err
        self.reduced_chi_squared = fit_res.reduced_chi_squared
        self.lack_of_fit_pvalue = fit_res.lack_of_fit_pvalue

        residuals = r_arr - (self.slope * t_arr + self.intercept)
        ss_tot = float(np.sum((r_arr - np.mean(r_arr)) ** 2))
        ss_res = float(np.sum(residuals**2))
        self.r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 1.0
        self.residual_std_err = float(np.sqrt(ss_res / (len(x_raw) - 2))) if len(x_raw) >= 3 else 0.0

    def get_anchor_arrays(self) -> Tuple[List[str], np.ndarray, np.ndarray]:
        return (
            [str(a["name"]) for a in self.anchors_data],
            np.array([float(a["raw_mean"]) for a in self.anchors_data], dtype=float),
            np.array([float(a["true_val"]) for a in self.anchors_data], dtype=float),
        )

    def predict_from_anchor_means(
        self,
        anchor_means: np.ndarray,
        anchor_trues: np.ndarray,
        sample_means: np.ndarray,
    ) -> np.ndarray:
        fit_res = fit_york(
            np.asarray(anchor_trues, dtype=float),
            np.asarray(anchor_means, dtype=float),
            self.u_t_anc,
            self.u_r_anc,
        )
        if fit_res.slope == 0.0:
            raise ValueError("Calibration slope is zero.")
        return (np.asarray(sample_means, dtype=float) - fit_res.intercept) / fit_res.slope

    def apply(self, df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        df = df.copy()
        df[f"corrected_{target_col}"] = (df[target_col] - self.intercept) / self.slope
        return df

    def propagate(self, summary_df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        unc_col = "u_measurement" if "u_measurement" in summary_df.columns else "sem"
        r_samp = summary_df["mean"].to_numpy(dtype=float)
        u_samp = summary_df[unc_col].to_numpy(dtype=float)

        _, r_anc, t_anc = self.get_anchor_arrays()
        y0 = self.predict_from_anchor_means(r_anc, t_anc, r_samp)
        valid_u_samp = np.where((u_samp != 0) & (~np.isnan(u_samp)), u_samp, 0.0)
        var_meas = (valid_u_samp / self.slope) ** 2

        var_anchors = np.zeros(len(summary_df), dtype=float)
        self._anchor_meas_vars = {}
        for idx in range(len(self.anchors_data)):
            anc_name = str(self.anchors_data[idx]["name"])
            if self.u_r_anc[idx] != 0 and not np.isnan(self.u_r_anc[idx]):
                r_pert = r_anc.copy()
                r_pert[idx] += self.u_r_anc[idx]
                y_p = self.predict_from_anchor_means(r_pert, t_anc, r_samp)
                v_r = (y_p - y0) ** 2
                var_anchors += v_r
                self._anchor_meas_vars[anc_name] = v_r
            else:
                self._anchor_meas_vars[anc_name] = np.zeros(len(summary_df), dtype=float)
            if self.u_t_anc[idx] != 0 and not np.isnan(self.u_t_anc[idx]):
                t_pert = t_anc.copy()
                t_pert[idx] += self.u_t_anc[idx]
                y_p = self.predict_from_anchor_means(r_anc, t_pert, r_samp)
                var_anchors += (y_p - y0) ** 2

        summary_df = summary_df.copy()
        summary_df[f"corrected_{target_col}"] = (summary_df["mean"] - self.intercept) / self.slope
        return _append_budget_columns(summary_df, var_meas, var_anchors, self.slope)
