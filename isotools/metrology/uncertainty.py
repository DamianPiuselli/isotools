"""
FIRMS 3rd Edition metrology helpers: Welch-Satterthwaite expanded uncertainty,
GUM-S1 Monte Carlo propagation, and Nordtest top-down uncertainty estimation.
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from ..pipeline.base import CorrectionStage


def welch_satterthwaite(
    u_components: Sequence[float] | np.ndarray,
    dofs: Sequence[float] | np.ndarray,
) -> Tuple[float, float]:
    """
    Combines 1-sigma standard uncertainty components and computes Welch-Satterthwaite
    effective degrees of freedom (GUM JCGM 100:2008 Eq. G.2b).

    Type B components may pass `float('inf')` as degrees of freedom.
    Returns `(combined_uncertainty, eff_dof)`.
    """
    u_arr = np.asarray(u_components, dtype=float)
    dof_arr = np.asarray(dofs, dtype=float)
    if len(u_arr) != len(dof_arr):
        raise ValueError("u_components and dofs must have the same length.")
    if np.any(u_arr < 0):
        raise ValueError("Uncertainty components cannot be negative.")
    if np.any(dof_arr <= 0):
        raise ValueError("Degrees of freedom must be positive (or inf).")

    u_c = float(np.sqrt(np.sum(u_arr**2)))
    if u_c == 0.0:
        return 0.0, float("inf")

    finite_mask = np.isfinite(dof_arr) & (u_arr > 0)
    denom = float(np.sum((u_arr[finite_mask] ** 4) / dof_arr[finite_mask])) if np.any(finite_mask) else 0.0
    if denom <= 0.0:
        return u_c, float("inf")

    nu_eff = float((u_c**4) / denom)
    return u_c, nu_eff


def coverage_factor(
    eff_dof: float,
    confidence: float = 0.95,
    fixed_k: Optional[float] = None,
) -> float:
    """
    Computes the Student-t coverage factor k for a given effective degrees of freedom
    and confidence level (default 95%), or returns `fixed_k` if explicitly provided.
    """
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must lie strictly between 0 and 1 (got {confidence}).")
    if np.isnan(eff_dof) or eff_dof <= 0.0:
        raise ValueError(f"eff_dof must be positive or inf (got {eff_dof}).")
    if fixed_k is not None:
        if fixed_k <= 0:
            raise ValueError(f"fixed_k must be positive (got {fixed_k}).")
        return float(fixed_k)

    alpha_half = 0.5 + confidence / 2.0
    if np.isfinite(eff_dof):
        return float(sp_stats.t.ppf(alpha_half, df=eff_dof))
    return float(sp_stats.norm.ppf(alpha_half))


def _resolve_legacy_stage_dofs(batch: Any) -> Dict[str, float]:
    """Fallback DoF resolution for custom strategies lacking per-anchor/stage tracking."""
    anchor_dofs: Dict[str, float] = getattr(batch, "_anchor_dofs", {})
    finite_anc = [d for d in anchor_dofs.values() if np.isfinite(d) and d > 0]
    anchor_dof = float(sum(finite_anc)) if finite_anc else float("inf")

    stages: Dict[str, CorrectionStage] = getattr(batch, "stages", {})
    blank_stage = stages.get("blank")
    lin_stage = stages.get("linearity")
    drift_stage = stages.get("drift")
    return {
        "anchors": anchor_dof,
        "blank": float(blank_stage.dof) if blank_stage is not None else float("inf"),
        "linearity": float(lin_stage.dof) if lin_stage is not None else float("inf"),
        "drift": float(drift_stage.dof) if drift_stage is not None else float("inf"),
    }


def compute_batch_expanded_uncertainty(  # pylint: disable=too-many-locals
    batch: Any,
    confidence: float = 0.95,
    fixed_k: Optional[float] = None,
) -> pd.DataFrame:
    """
    Computes Welch-Satterthwaite effective degrees of freedom (`eff_dof`), coverage factor
    (`coverage_factor`), and expanded uncertainty (`expanded_uncertainty = k * u_c`)
    for every group in `batch.summary`.
    """
    if batch.summary is None:
        raise RuntimeError("Run .process() before computing expanded uncertainty.")

    summary_df = batch.summary
    prec = float(batch.config.method_precision) if batch.config.method_precision > 0 else 0.0
    use_mp = bool(getattr(batch, "use_method_precision", False))
    anchor_dofs: Dict[str, float] = getattr(batch, "_anchor_dofs", {})
    anchor_meas_vars: Optional[Dict[str, np.ndarray]] = getattr(batch.strategy, "_anchor_meas_vars", None)
    stage_type_a_terms: List[Tuple[np.ndarray, float]] = getattr(batch, "_stage_type_a_terms", [])
    legacy_dofs = _resolve_legacy_stage_dofs(batch) if not anchor_meas_vars else {}

    eff_dofs: List[float] = []
    k_vals: List[float] = []
    exp_uncs: List[float] = []

    for row_idx, (_, row) in enumerate(summary_df.iterrows()):
        u_c = float(row.get("combined_uncertainty", 0.0))
        count_val = int(row.get("count", 1))
        sem_val = row.get("sem", np.nan)

        # Type A measurement DoF only applies when empirical SD was not replaced/floored by Type B precision
        is_empirical = (
            (not use_mp)
            and count_val >= 2
            and pd.notna(sem_val)
            and (prec <= 0.0 or float(sem_val) >= (prec / np.sqrt(count_val)) - 1e-12)
        )
        meas_dof = float(count_val - 1) if is_empirical else float("inf")

        type_a_comps: List[float] = []
        type_a_dofs: List[float] = []

        # 1. Sample measurement Type A term
        pct_meas = float(row.get("pct_measurement", 0.0)) if "pct_measurement" in summary_df.columns else 0.0
        if np.isfinite(meas_dof) and pct_meas > 0.0 and u_c > 0.0:
            type_a_comps.append(u_c * float(np.sqrt(pct_meas / 100.0)))
            type_a_dofs.append(meas_dof)

        # 2. Anchor measurement Type A terms (excludes Type B u_true and floored anchor SEMs)
        if anchor_meas_vars:
            for anc_name, var_arr in anchor_meas_vars.items():
                a_dof = anchor_dofs.get(anc_name, float("inf"))
                if np.isfinite(a_dof) and a_dof > 0.0 and row_idx < len(var_arr):
                    v_a = float(var_arr[row_idx])
                    if v_a > 0.0:
                        type_a_comps.append(float(np.sqrt(v_a)))
                        type_a_dofs.append(float(a_dof))
        else:
            pct_anc = float(row.get("pct_anchors", 0.0)) if "pct_anchors" in summary_df.columns else 0.0
            a_dof_legacy = legacy_dofs.get("anchors", float("inf"))
            if np.isfinite(a_dof_legacy) and a_dof_legacy > 0.0 and pct_anc > 0.0 and u_c > 0.0:
                type_a_comps.append(u_c * float(np.sqrt(pct_anc / 100.0)))
                type_a_dofs.append(a_dof_legacy)

        # 3. Pre-calibration stage Type A terms (blank, linearity, drift)
        if stage_type_a_terms:
            for var_arr, s_dof in stage_type_a_terms:
                if np.isfinite(s_dof) and s_dof > 0.0 and row_idx < len(var_arr):
                    v_s = float(var_arr[row_idx])
                    if v_s > 0.0:
                        type_a_comps.append(float(np.sqrt(v_s)))
                        type_a_dofs.append(float(s_dof))
        elif legacy_dofs:
            for cat, col in (("blank", "pct_blank"), ("linearity", "pct_linearity"), ("drift", "pct_drift")):
                pct_s = float(row.get(col, 0.0)) if col in summary_df.columns else 0.0
                s_dof = legacy_dofs.get(cat, float("inf"))
                if np.isfinite(s_dof) and s_dof > 0.0 and pct_s > 0.0 and u_c > 0.0:
                    type_a_comps.append(u_c * float(np.sqrt(pct_s / 100.0)))
                    type_a_dofs.append(s_dof)

        if type_a_comps and u_c > 0.0:
            var_type_a = float(sum(u**2 for u in type_a_comps))
            var_type_b = max(0.0, (u_c**2) - var_type_a)
            comps = list(type_a_comps)
            dofs = list(type_a_dofs)
            if var_type_b > 0.0:
                comps.append(float(np.sqrt(var_type_b)))
                dofs.append(float("inf"))
            _, nu_eff = welch_satterthwaite(comps, dofs)
        else:
            nu_eff = float("inf")

        k_val = coverage_factor(nu_eff, confidence=confidence, fixed_k=fixed_k)
        eff_dofs.append(nu_eff)
        k_vals.append(k_val)
        exp_uncs.append(k_val * u_c)

    return pd.DataFrame(
        {
            "eff_dof": eff_dofs,
            "coverage_factor": k_vals,
            "expanded_uncertainty": exp_uncs,
        },
        index=summary_df.index,
    )


def propagate_monte_carlo(  # pylint: disable=too-many-locals
    batch: Any,
    n_trials: int = 10_000,
    seed: Optional[int] = None,
    confidence: float = 0.95,
    distribution: Literal["normal", "student_t"] = "normal",
) -> pd.DataFrame:
    """
    Runs GUM Supplement 1 (JCGM 101:2008) Monte Carlo uncertainty propagation across
    active pre-calibration stage parameters (including correlated stage covariances),
    anchor measured/certified uncertainties, and sample measurement uncertainties.
    """
    if batch.summary is None or batch.strategy is None:
        raise RuntimeError("Run .process() before running Monte Carlo propagation.")
    if n_trials < 100:
        raise ValueError(f"n_trials must be >= 100 (got {n_trials}).")
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must lie strictly between 0 and 1 (got {confidence}).")
    if distribution not in ("normal", "student_t"):
        raise ValueError(f"Unknown distribution '{distribution}'. Expected 'normal' or 'student_t'.")

    rng = np.random.default_rng(seed)
    strategy = batch.strategy

    anchor_names, r_anc_0, t_anc_0 = strategy.get_anchor_arrays()
    if hasattr(strategy, "anchors_data"):
        u_r_anc = np.array([float(a["raw_sem"]) for a in strategy.anchors_data], dtype=float)
        u_t_anc = np.array([float(a["true_unc"]) for a in strategy.anchors_data], dtype=float)
    elif hasattr(strategy, "u_r1"):
        u_r_anc = np.array([float(strategy.u_r1), float(strategy.u_r2)], dtype=float)
        u_t_anc = np.array([float(strategy.u_t1), float(strategy.u_t2)], dtype=float)
    else:
        u_r_anc = np.array([float(getattr(strategy, "u_r_anchor", 0.0))], dtype=float)
        u_t_anc = np.array([float(getattr(strategy, "u_t_anchor", 0.0))], dtype=float)

    summary_df = batch.summary
    summary_index = list(summary_df.index)
    r_samp_0 = summary_df["mean"].to_numpy(dtype=float)
    unc_col = "u_measurement" if "u_measurement" in summary_df.columns else "sem"
    u_samp = summary_df[unc_col].to_numpy(dtype=float)

    # Pre-calibration stage perturbation draws
    summary_data = batch.replicates[~batch.replicates["excluded"]].copy()
    summary_data = summary_data[~batch.is_blank_mask(summary_data)].copy()
    summary_data["group_name"] = summary_data["sample_name"].apply(batch.get_group_name)
    group_names_arr = summary_data["group_name"].to_numpy()

    pre_blank_col = (
        "d_memory_corrected"
        if (batch.memory_correction_applied and "d_memory_corrected" in summary_data.columns)
        else batch.config.target_column
    )
    base_vals = summary_data[pre_blank_col].to_numpy(dtype=float)
    ordered_stages = [s for s in sorted(batch.stages.values(), key=lambda st: st.order) if s.order > 10]

    base_params: Dict[str, float] = {}
    param_draws: Dict[str, np.ndarray] = {}
    for stage in ordered_stages:
        stage_specs = [
            p for p in stage.get_perturbation_params(summary_data) if p.uncertainty > 0 and not np.isnan(p.uncertainty)
        ]
        if not stage_specs:
            continue
        for p in stage_specs:
            base_params[p.name] = p.value
        names = [p.name for p in stage_specs]
        cov = stage.get_parameter_covariance(names)
        if cov is not None and cov.shape == (len(stage_specs), len(stage_specs)):
            means = np.array([p.value for p in stage_specs], dtype=float)
            joint_draws = rng.multivariate_normal(means, cov, size=n_trials)
            if distribution == "student_t" and np.isfinite(stage.dof) and stage.dof > 0.0:
                chi2_draws = rng.chisquare(df=float(stage.dof), size=n_trials)
                scale_t = np.sqrt(float(stage.dof) / np.maximum(chi2_draws, 1e-12))[:, None]
                joint_draws = means + (joint_draws - means) * scale_t
            for col_i, p in enumerate(stage_specs):
                col_draws = joint_draws[:, col_i]
                if p.name == "a_blk" and p.max_step is not None:
                    upper = p.value + 3.9 * p.max_step
                    col_draws = np.clip(col_draws, 1e-9, upper)
                param_draws[p.name] = col_draws
        else:
            for p in stage_specs:
                p_dof = p.dof if np.isfinite(p.dof) else stage.dof
                if distribution == "student_t" and np.isfinite(p_dof) and p_dof > 0.0:
                    draws = p.value + p.uncertainty * rng.standard_t(df=float(p_dof), size=n_trials)
                else:
                    draws = rng.normal(p.value, p.uncertainty, size=n_trials)
                if p.name == "a_blk" and p.max_step is not None:
                    upper = p.value + 3.9 * p.max_step
                    draws = np.clip(draws, 1e-9, upper)
                param_draws[p.name] = draws

    # Anchor & sample noise draws (optionally Student-t for small-n Type A inputs)
    anchor_dofs: Dict[str, float] = getattr(batch, "_anchor_dofs", {})
    r_anc_noise = np.zeros((n_trials, len(anchor_names)), dtype=float)
    for k, aname in enumerate(anchor_names):
        if u_r_anc[k] > 0.0 and not np.isnan(u_r_anc[k]):
            a_dof = anchor_dofs.get(aname, float("inf"))
            if distribution == "student_t" and np.isfinite(a_dof) and a_dof > 0.0:
                r_anc_noise[:, k] = u_r_anc[k] * rng.standard_t(df=float(a_dof), size=n_trials)
            else:
                r_anc_noise[:, k] = rng.normal(0.0, u_r_anc[k], size=n_trials)

    t_anc_draws = t_anc_0 + rng.normal(0.0, np.where(u_t_anc > 0, u_t_anc, 0.0), size=(n_trials, len(anchor_names)))

    prec = float(batch.config.method_precision) if batch.config.method_precision > 0 else 0.0
    use_mp = bool(getattr(batch, "use_method_precision", False))
    r_samp_noise = np.zeros((n_trials, len(summary_index)), dtype=float)
    for j, (_, row) in enumerate(summary_df.iterrows()):
        u_s = float(u_samp[j]) if np.isfinite(u_samp[j]) else 0.0
        if u_s <= 0.0:
            continue
        count_val = int(row.get("count", 1))
        sem_val = row.get("sem", np.nan)
        is_emp = (
            (not use_mp)
            and count_val >= 2
            and pd.notna(sem_val)
            and (prec <= 0.0 or float(sem_val) >= (prec / np.sqrt(count_val)) - 1e-12)
        )
        if distribution == "student_t" and is_emp:
            r_samp_noise[:, j] = u_s * rng.standard_t(df=float(count_val - 1), size=n_trials)
        else:
            r_samp_noise[:, j] = rng.normal(0.0, u_s, size=n_trials)

    # Precompute fast NumPy group-mean indexers when pre-calibration parameters vary
    unique_groups: List[Any] = list(dict.fromkeys(summary_index + list(anchor_names)))
    name_to_gid: Dict[Any, int] = {gname: idx for idx, gname in enumerate(unique_groups)}
    samp_pos = np.array([name_to_gid[n] for n in summary_index], dtype=int)
    anc_pos = np.array([name_to_gid[n] for n in anchor_names], dtype=int)
    row_gids = np.array([name_to_gid.get(g, -1) for g in group_names_arr], dtype=int)
    in_map = row_gids >= 0
    row_gids_valid = row_gids[in_map]
    n_unique_groups = len(unique_groups)

    def _fast_group_means(vals_arr: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        v = vals_arr[in_map]
        finite = np.isfinite(v)
        g_fin = row_gids_valid[finite]
        sums = np.bincount(g_fin, weights=v[finite], minlength=n_unique_groups)
        counts = np.bincount(g_fin, minlength=n_unique_groups)
        means = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)
        return means[samp_pos], means[anc_pos]

    # Nominal grouped means under unperturbed pre-cal params
    if param_draws:
        nom_vals = base_vals.copy()
        for stage in ordered_stages:
            nom_vals = stage.apply_with_params(nom_vals, summary_data, base_params)
        nom_samp, nom_anc = _fast_group_means(nom_vals)
    else:
        nom_samp = r_samp_0
        nom_anc = r_anc_0

    y_trials = np.empty((n_trials, len(summary_index)), dtype=float)
    for m in range(n_trials):
        if param_draws:
            p_m = dict(base_params)
            for pname, parr in param_draws.items():
                p_m[pname] = float(parr[m])
            vals = base_vals.copy()
            for stage in ordered_stages:
                vals = stage.apply_with_params(vals, summary_data, p_m)
            samp_m_vals, anc_m_vals = _fast_group_means(vals)
            delta_samp = samp_m_vals - nom_samp
            delta_anc = anc_m_vals - nom_anc
        else:
            delta_samp = 0.0
            delta_anc = 0.0

        anc_m = r_anc_0 + delta_anc + r_anc_noise[m]
        samp_m = r_samp_0 + delta_samp + r_samp_noise[m]
        y_trials[m] = strategy.predict_from_anchor_means(anc_m, t_anc_draws[m], samp_m)

    alpha = 1.0 - confidence
    q_low = 100.0 * (alpha / 2.0)
    q_high = 100.0 * (1.0 - alpha / 2.0)

    ci_low = np.nanpercentile(y_trials, q_low, axis=0)
    ci_high = np.nanpercentile(y_trials, q_high, axis=0)

    return pd.DataFrame(
        {
            "mc_mean": np.nanmean(y_trials, axis=0),
            "mc_std": np.nanstd(y_trials, ddof=1, axis=0),
            "mc_ci_low": ci_low,
            "mc_ci_high": ci_high,
            "mc_half_width": 0.5 * (ci_high - ci_low),
        },
        index=summary_df.index,
    )


@dataclass(frozen=True)
class TopDownUncertaintyResult:
    """Nordtest TR 537 top-down measurement uncertainty estimate from longitudinal QC data."""

    standard_name: str
    n_runs: int
    u_rw: float
    mean_bias: float
    sd_bias: float
    u_bias: float
    u_cref: float
    u_combined: float
    expanded_uncertainty: float
    coverage_factor: float


def compute_top_down_uncertainty(
    qc_source: Any,
    standard_name: str,
    u_cref: Optional[float] = None,
    target_column: Optional[str] = None,
    k: float = 2.0,
) -> TopDownUncertaintyResult:
    """
    Estimates long-term laboratory measurement uncertainty following Nordtest TR 537
    from a QualityControlLog instance or historical QC DataFrame.
    """
    if hasattr(qc_source, "get_control_history"):
        hist = qc_source.get_control_history(standard_name, target_column=target_column)
    elif isinstance(qc_source, pd.DataFrame):
        mask = qc_source["standard_name"].astype(str).str.strip().str.lower() == standard_name.strip().lower()
        if target_column and "target_column" in qc_source.columns:
            mask = mask & (
                qc_source["target_column"].astype(str).str.strip().str.lower() == target_column.strip().lower()
            )
        hist = qc_source[mask].copy()
    else:
        raise TypeError("qc_source must be a QualityControlLog or a pandas.DataFrame.")

    measured_all = hist["measured_value"].to_numpy(dtype=float)
    if "bias" in hist.columns:
        bias_all = hist["bias"].to_numpy(dtype=float)
    else:
        bias_all = measured_all - hist["true_value"].to_numpy(dtype=float)

    finite_mask = np.isfinite(measured_all) & np.isfinite(bias_all)
    measured = measured_all[finite_mask]
    bias = bias_all[finite_mask]
    hist_valid = hist[finite_mask]

    if len(measured) < 2:
        raise ValueError(
            f"Top-down uncertainty estimation requires at least 2 valid QC records for '{standard_name}' "
            f"(found {len(measured)})."
        )

    n_runs = len(measured)
    u_rw = float(np.std(measured, ddof=1))
    mean_bias = float(np.mean(bias))
    sd_bias = float(np.std(bias, ddof=1))

    if u_cref is not None:
        u_cref_val = float(u_cref)
    elif "u_true" in hist_valid.columns:
        u_true_valid = hist_valid["u_true"].dropna()
        u_cref_val = float(u_true_valid.iloc[-1]) if not u_true_valid.empty else 0.0
    else:
        u_cref_val = 0.0

    u_bias = float(np.sqrt(mean_bias**2 + (sd_bias**2) / n_runs + u_cref_val**2))
    u_combined = float(np.sqrt(u_rw**2 + u_bias**2))
    expanded = float(k * u_combined)

    return TopDownUncertaintyResult(
        standard_name=standard_name,
        n_runs=n_runs,
        u_rw=u_rw,
        mean_bias=mean_bias,
        sd_bias=sd_bias,
        u_bias=u_bias,
        u_cref=u_cref_val,
        u_combined=u_combined,
        expanded_uncertainty=expanded,
        coverage_factor=float(k),
    )
