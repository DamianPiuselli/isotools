"""
FIRMS 3rd Edition metrology helpers for homogeneity ANOVA (ISO 13528 / ISO Guide 35),
sampling uncertainty combination, and classical outlier tests (Cochran, Grubbs, Dixon Q).
"""

import warnings
from dataclasses import dataclass
from typing import Any, Literal, Mapping, Optional, Sequence

import numpy as np
import pandas as pd
from numpy.typing import ArrayLike
from scipy import stats as sp_stats

# Two-sided Dixon Q_10 critical values from Rorabacher (1991), Anal. Chem. 63(2), 139-146.
_DIXON_Q10_TABLE: dict[float, dict[int, float]] = {
    0.10: {3: 0.941, 4: 0.765, 5: 0.642, 6: 0.560, 7: 0.507, 8: 0.468, 9: 0.437, 10: 0.412},
    0.05: {3: 0.970, 4: 0.829, 5: 0.710, 6: 0.625, 7: 0.568, 8: 0.526, 9: 0.493, 10: 0.466},
    0.01: {3: 0.994, 4: 0.926, 5: 0.821, 6: 0.740, 7: 0.680, 8: 0.634, 9: 0.598, 10: 0.568},
}


@dataclass(frozen=True)
class HomogeneityResult:
    """Result of one-way ANOVA homogeneity assessment per ISO 13528 / ISO Guide 35."""

    n_units: int
    n_replicates: float
    grand_mean: float
    ms_between: float
    ms_within: float
    f_statistic: float
    f_pvalue: float
    s_within: float
    s_between: float
    u_bb_min: float
    u_bb: float
    sigma_pt: Optional[float]
    criterion: str
    critical_value: Optional[float]
    is_sufficiently_homogeneous: Optional[bool]


@dataclass(frozen=True)
class OutlierTestResult:
    """Result of a classical statistical outlier hypothesis test."""

    test_name: str
    statistic: float
    critical_value: float
    p_value: Optional[float]
    alpha: float
    is_outlier: bool
    flagged_index: Optional[int]
    flagged_value: Optional[float]


def _extract_groups(
    data: Any,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
) -> list[np.ndarray]:
    """Converts 2D array-like, mapping of sequences, or long DataFrame into validated 1D unit arrays."""
    groups: list[np.ndarray] = []
    if isinstance(data, pd.DataFrame):
        if group_col and value_col:
            for _, grp_df in data.groupby(group_col, sort=False):
                arr = pd.to_numeric(grp_df[value_col], errors="raise").dropna().to_numpy(dtype=float)
                groups.append(arr)
        else:
            mat = data.to_numpy(dtype=float)
            for row in mat:
                groups.append(row[~np.isnan(row)])
    elif isinstance(data, Mapping):
        for vals in data.values():
            arr = np.asarray(vals, dtype=float).ravel()
            groups.append(arr[~np.isnan(arr)])
    else:
        arr_obj = np.asarray(data, dtype=object)
        if arr_obj.ndim == 2:
            for row in arr_obj:
                row_f = np.asarray(row, dtype=float).ravel()
                groups.append(row_f[~np.isnan(row_f)])
        elif arr_obj.ndim == 1:
            for item in data:
                row_f = np.asarray(item, dtype=float).ravel()
                groups.append(row_f[~np.isnan(row_f)])
        else:
            raise ValueError("data must be a 2D array/sequence of unit replicate sequences, mapping, or DataFrame.")

    if len(groups) < 2:
        raise ValueError(f"Homogeneity ANOVA requires at least 2 units (got {len(groups)}).")
    for idx, g in enumerate(groups):
        if len(g) < 2:
            raise ValueError(f"Each unit must have at least 2 replicate measurements (unit {idx} has {len(g)}).")
        if not np.all(np.isfinite(g)):
            raise ValueError(f"Unit {idx} contains non-finite values.")
    return groups


def test_homogeneity_anova(
    data: Any,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
    sigma_pt: Optional[float] = None,
    criterion: Literal["iso13528", "fearn_thompson"] = "iso13528",
    alpha: float = 0.05,
) -> HomogeneityResult:
    """
    Performs one-way random-effects ANOVA homogeneity evaluation according to
    ISO 13528:2022 Annex B and ISO Guide 35 / Fearn & Thompson (2001).
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must lie strictly between 0 and 1 (got {alpha}).")

    groups = _extract_groups(data, group_col=group_col, value_col=value_col)
    m = len(groups)
    ns = np.array([len(g) for g in groups], dtype=float)
    total_n = float(np.sum(ns))
    df_between = m - 1
    df_within = int(total_n) - m
    if df_within < 1:
        raise ValueError("Total observations must exceed the number of units.")

    all_vals = np.concatenate(groups)
    grand_mean = float(np.mean(all_vals))
    group_means = np.array([float(np.mean(g)) for g in groups], dtype=float)

    ss_between = float(np.sum(ns * (group_means - grand_mean) ** 2))
    ss_within = float(sum(float(np.sum((g - gm) ** 2)) for g, gm in zip(groups, group_means, strict=True)))

    ms_between = ss_between / float(df_between)
    ms_within = ss_within / float(df_within)
    n_0 = (total_n - float(np.sum(ns**2)) / total_n) / float(df_between)

    if ms_within > 0.0:
        f_stat = ms_between / ms_within
        f_pval = float(sp_stats.f.sf(f_stat, dfn=df_between, dfd=df_within))
    elif ms_between == 0.0:
        f_stat = 0.0
        f_pval = 1.0
    else:
        f_stat = float("inf")
        f_pval = 0.0

    s_within = float(np.sqrt(max(0.0, ms_within)))
    s_between = float(np.sqrt(max(0.0, (ms_between - ms_within) / n_0)))
    u_bb_min = float(np.sqrt(ms_within / n_0) * ((2.0 / float(df_within)) ** 0.25))
    u_bb = float(max(s_between, u_bb_min))

    critical_value: Optional[float] = None
    is_sufficient: Optional[bool] = None
    sigma_pt_val: Optional[float] = None

    if sigma_pt is not None:
        sigma_pt_val = float(sigma_pt)
        if sigma_pt_val <= 0.0:
            raise ValueError(f"sigma_pt must be positive (got {sigma_pt}).")
        allowable = 0.3 * sigma_pt_val
        if criterion == "iso13528":
            critical_value = float(allowable)
        elif criterion == "fearn_thompson":
            f1 = float(sp_stats.chi2.ppf(1.0 - alpha, df=df_between)) / float(df_between)
            f2 = (float(sp_stats.f.ppf(1.0 - alpha, dfn=df_between, dfd=df_within)) - 1.0) / n_0
            critical_value = float(np.sqrt(max(0.0, f1 * (allowable**2) + f2 * ms_within)))
        else:
            raise ValueError(f"Unknown homogeneity criterion '{criterion}'. Expected 'iso13528' or 'fearn_thompson'.")
        is_sufficient = bool(s_between <= critical_value)
    elif criterion not in ("iso13528", "fearn_thompson"):
        raise ValueError(f"Unknown homogeneity criterion '{criterion}'. Expected 'iso13528' or 'fearn_thompson'.")

    return HomogeneityResult(
        n_units=m,
        n_replicates=float(n_0),
        grand_mean=grand_mean,
        ms_between=ms_between,
        ms_within=ms_within,
        f_statistic=f_stat,
        f_pvalue=f_pval,
        s_within=s_within,
        s_between=s_between,
        u_bb_min=u_bb_min,
        u_bb=u_bb,
        sigma_pt=sigma_pt_val,
        criterion=criterion,
        critical_value=critical_value,
        is_sufficiently_homogeneous=is_sufficient,
    )


test_homogeneity_anova.__test__ = False  # type: ignore[attr-defined]


def combine_sampling_uncertainty(
    u_analytical: float | np.ndarray | pd.Series,
    u_sampling: float | np.ndarray | pd.Series = 0.0,
    u_homogeneity: float | np.ndarray | pd.Series = 0.0,
) -> float | np.ndarray | pd.Series:
    """
    Combines 1-sigma analytical, sampling, and homogeneity (between-bottle) uncertainties
    in quadrature: sqrt(u_analytical^2 + u_sampling^2 + u_homogeneity^2).
    """
    u_a = np.asarray(u_analytical, dtype=float)
    u_s = np.asarray(u_sampling, dtype=float)
    u_h = np.asarray(u_homogeneity, dtype=float)

    if np.any(u_a < 0) or np.any(u_s < 0) or np.any(u_h < 0):
        raise ValueError("Uncertainty components cannot be negative.")

    combined = np.sqrt(u_a**2 + u_s**2 + u_h**2)
    if isinstance(u_analytical, pd.Series):
        return pd.Series(combined, index=u_analytical.index, name=u_analytical.name)
    if np.ndim(combined) == 0:
        return float(combined)
    return combined


def cochran_test(groups: Sequence[ArrayLike] | np.ndarray, alpha: float = 0.05) -> OutlierTestResult:
    """
    Performs Cochran's one-sided variance outlier test across `p >= 2` groups of
    equal replicate size `n >= 2`.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must lie strictly between 0 and 1 (got {alpha}).")

    parsed = [np.asarray(g, dtype=float).ravel() for g in groups]
    p = len(parsed)
    if p < 2:
        raise ValueError(f"Cochran's test requires at least 2 groups (got {p}).")
    lengths = {len(g) for g in parsed}
    if len(lengths) != 1:
        raise ValueError("Cochran's test requires equal replicate counts across all groups.")
    n = next(iter(lengths))
    if n < 2:
        raise ValueError(f"Each group must have at least 2 replicates (got {n}).")
    for g in parsed:
        if not np.all(np.isfinite(g)):
            raise ValueError("Group data contain non-finite values.")

    variances = np.array([float(np.var(g, ddof=1)) for g in parsed], dtype=float)
    total_var = float(np.sum(variances))
    df1 = n - 1
    df2 = (p - 1) * (n - 1)
    f_crit = float(sp_stats.f.ppf(1.0 - alpha / float(p), dfn=df1, dfd=df2))
    c_crit = 1.0 / (1.0 + float(p - 1) / f_crit)

    if total_var == 0.0:
        return OutlierTestResult(
            test_name="Cochran C",
            statistic=0.0,
            critical_value=c_crit,
            p_value=1.0,
            alpha=alpha,
            is_outlier=False,
            flagged_index=None,
            flagged_value=None,
        )

    idx_max = int(np.argmax(variances))
    max_var = float(variances[idx_max])
    c_stat = max_var / total_var

    if c_stat >= 1.0:
        p_val = 0.0
    else:
        f_stat = float(p - 1) * c_stat / (1.0 - c_stat)
        p_val = min(1.0, float(p) * float(sp_stats.f.sf(f_stat, dfn=df1, dfd=df2)))

    is_out = bool(c_stat > c_crit)
    return OutlierTestResult(
        test_name="Cochran C",
        statistic=float(c_stat),
        critical_value=float(c_crit),
        p_value=float(p_val),
        alpha=alpha,
        is_outlier=is_out,
        flagged_index=idx_max if is_out else None,
        flagged_value=float(max_var) if is_out else None,
    )


def grubbs_test(
    values: ArrayLike,
    alpha: float = 0.05,
    two_sided: Optional[bool] = None,
    alternative: Literal["two-sided", "max", "min"] = "two-sided",
) -> OutlierTestResult:
    """
    Performs Grubbs' single-outlier test on `values` (`N >= 3`).
    Supports two-sided (`alternative="two-sided"`) and valid one-sided upper/lower
    tests (`alternative="max"` or `"min"`).
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must lie strictly between 0 and 1 (got {alpha}).")
    if alternative not in ("two-sided", "max", "min"):
        raise ValueError(f"alternative must be 'two-sided', 'max', or 'min' (got {alternative!r}).")

    if two_sided is not None:
        if two_sided is False and alternative == "two-sided":
            warnings.warn(
                "Passing two_sided=False is deprecated; specify alternative='max' or "
                "alternative='min' for a valid one-sided Grubbs test.",
                DeprecationWarning,
                stacklevel=2,
            )
            alternative = "max"
        elif two_sided is True and alternative != "two-sided":
            raise ValueError("Conflicting arguments: two_sided=True with one-sided alternative.")

    x = np.asarray(values, dtype=float).ravel()
    n = len(x)
    if n < 3:
        raise ValueError(f"Grubbs' test requires at least 3 values (got {n}).")
    if not np.all(np.isfinite(x)):
        raise ValueError("Input values contain non-finite entries.")

    sides = 2 if alternative == "two-sided" else 1
    p_tail = alpha / float(sides * n)
    t_crit = float(sp_stats.t.ppf(1.0 - p_tail, df=n - 2))
    g_crit = float(((n - 1) / np.sqrt(n)) * np.sqrt((t_crit**2) / (float(n - 2) + t_crit**2)))

    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1))
    if sd == 0.0:
        return OutlierTestResult(
            test_name="Grubbs G",
            statistic=0.0,
            critical_value=g_crit,
            p_value=1.0,
            alpha=alpha,
            is_outlier=False,
            flagged_index=None,
            flagged_value=None,
        )

    if alternative == "two-sided":
        deviations = np.abs(x - mean)
        idx_max = int(np.argmax(deviations))
        g_stat = float(deviations[idx_max] / sd)
    elif alternative == "max":
        idx_max = int(np.argmax(x))
        g_stat = float((x[idx_max] - mean) / sd)
    else:
        idx_max = int(np.argmin(x))
        g_stat = float((mean - x[idx_max]) / sd)

    if g_stat <= 0.0:
        return OutlierTestResult(
            test_name="Grubbs G",
            statistic=g_stat,
            critical_value=g_crit,
            p_value=1.0,
            alpha=alpha,
            is_outlier=False,
            flagged_index=None,
            flagged_value=None,
        )

    denom = float(n - 1) ** 2 - float(n) * (g_stat**2)
    if denom <= 0.0:
        p_val = 0.0
    else:
        t_stat = float(np.sqrt(max(0.0, float(n * (n - 2)) * (g_stat**2) / denom)))
        p_val = min(1.0, float(sides * n) * float(sp_stats.t.sf(t_stat, df=n - 2)))

    is_out = bool(g_stat > g_crit)
    return OutlierTestResult(
        test_name="Grubbs G",
        statistic=g_stat,
        critical_value=g_crit,
        p_value=float(p_val),
        alpha=alpha,
        is_outlier=is_out,
        flagged_index=idx_max if is_out else None,
        flagged_value=float(x[idx_max]) if is_out else None,
    )


def dixon_q_test(values: ArrayLike, alpha: float = 0.05) -> OutlierTestResult:
    """
    Performs two-sided Dixon's Q_10 outlier test for small samples (`3 <= N <= 10`)
    using critical values from Rorabacher (1991).
    """
    if alpha not in _DIXON_Q10_TABLE:
        supported = sorted(_DIXON_Q10_TABLE.keys())
        raise ValueError(f"alpha must be one of {supported} for Dixon Q test (got {alpha}).")

    x = np.asarray(values, dtype=float).ravel()
    n = len(x)
    if n < 3 or n > 10:
        raise ValueError(f"Dixon's Q test requires 3 <= N <= 10 observations (got {n}).")
    if not np.all(np.isfinite(x)):
        raise ValueError("Input values contain non-finite entries.")

    q_crit = float(_DIXON_Q10_TABLE[alpha][n])
    order = np.argsort(x)
    x_sorted = x[order]
    data_range = float(x_sorted[-1] - x_sorted[0])

    if data_range == 0.0:
        return OutlierTestResult(
            test_name="Dixon Q",
            statistic=0.0,
            critical_value=q_crit,
            p_value=None,
            alpha=alpha,
            is_outlier=False,
            flagged_index=None,
            flagged_value=None,
        )

    q_low = float(x_sorted[1] - x_sorted[0]) / data_range
    q_high = float(x_sorted[-1] - x_sorted[-2]) / data_range
    if q_high >= q_low:
        q_stat = q_high
        cand_idx = int(order[-1])
    else:
        q_stat = q_low
        cand_idx = int(order[0])

    is_out = bool(q_stat > q_crit)
    return OutlierTestResult(
        test_name="Dixon Q",
        statistic=q_stat,
        critical_value=q_crit,
        p_value=None,
        alpha=alpha,
        is_outlier=is_out,
        flagged_index=cand_idx if is_out else None,
        flagged_value=float(x[cand_idx]) if is_out else None,
    )
