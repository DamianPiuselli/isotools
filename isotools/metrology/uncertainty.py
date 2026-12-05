"""
FIRMS 3rd Edition metrology helpers: Welch-Satterthwaite expanded uncertainty,
GUM-S1 Monte Carlo propagation, and Nordtest top-down uncertainty estimation.
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from ..pipeline.base import PerturbationParam
from ..pipeline.blank import BlankStage, IndirectBlankStage
from ..pipeline.drift import BracketingDriftStage, DriftStage, QuadraticDriftStage
from ..pipeline.linearity import LinearityStage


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
    if fixed_k is not None:
        if fixed_k <= 0:
            raise ValueError(f"fixed_k must be positive (got {fixed_k}).")
        return float(fixed_k)

    alpha_half = 0.5 + confidence / 2.0
    if np.isfinite(eff_dof) and eff_dof >= 1.0:
        return float(sp_stats.t.ppf(alpha_half, df=eff_dof))
    return float(sp_stats.norm.ppf(alpha_half))


def _resolve_stage_dofs(batch: Any) -> Dict[str, float]:
    """Determines effective degrees of freedom for active anchor and pre-calibration stages."""
    anchor_counts: Dict[str, int] = getattr(batch, "_anchor_counts", {})
    use_mp = bool(getattr(batch, "use_method_precision", False))
    anchor_dof_sum = sum(max(n_k - 1, 0) for n_k in anchor_counts.values())
    anchor_dof = float(anchor_dof_sum) if (anchor_dof_sum > 0 and not use_mp) else float("inf")

    stages: Dict[str, Any] = getattr(batch, "stages", {})
    blank_dof = float("inf")
    blank_stage = stages.get("blank")
    if isinstance(blank_stage, IndirectBlankStage) and blank_stage.n_blanks >= 4:
        blank_dof = float(blank_stage.n_blanks - 3)
    elif isinstance(blank_stage, BlankStage) and blank_stage.n_blanks >= 2:
        blank_dof = float(blank_stage.n_blanks - 1)

    lin_dof = float("inf")
    lin_stage = stages.get("linearity")
    if isinstance(lin_stage, LinearityStage) and not lin_stage.is_direct and lin_stage.substance_name:
        valid = batch.replicates[~batch.replicates["excluded"]]
        matched = batch.match_substance_rows(valid, lin_stage.substance_name)
        if len(matched) >= 3:
            lin_dof = float(len(matched) - 2)

    drift_dof = float("inf")
    drift_stage = stages.get("drift")
    if isinstance(drift_stage, DriftStage) and drift_stage.resolved_monitor:
        valid = batch.replicates[~batch.replicates["excluded"]]
        n_mon = int(
            valid["sample_name"]
            .apply(lambda x: batch.get_canonical_name(x, batch.drift_monitors) == drift_stage.resolved_monitor)
            .sum()
        )
        if n_mon >= 3:
            drift_dof = float(n_mon - 2)
    elif isinstance(drift_stage, QuadraticDriftStage) and drift_stage.resolved_monitor:
        valid = batch.replicates[~batch.replicates["excluded"]]
        n_mon = int(
            valid["sample_name"]
            .apply(lambda x: batch.get_canonical_name(x, batch.drift_monitors) == drift_stage.resolved_monitor)
            .sum()
        )
        if n_mon >= 4:
            drift_dof = float(n_mon - 3)
    elif isinstance(drift_stage, BracketingDriftStage) and len(drift_stage.block_rows) >= 2:
        drift_dof = float(len(drift_stage.block_rows) - 1)

    return {
        "anchors": anchor_dof,
        "blank": blank_dof,
        "linearity": lin_dof,
        "drift": drift_dof,
    }


def compute_batch_expanded_uncertainty(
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
    stage_dofs = _resolve_stage_dofs(batch)
    prec = float(batch.config.method_precision) if batch.config.method_precision > 0 else 0.0
    use_mp = bool(getattr(batch, "use_method_precision", False))

    eff_dofs: List[float] = []
    k_vals: List[float] = []
    exp_uncs: List[float] = []

    for _, row in summary_df.iterrows():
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

        comps: List[float] = []
        dofs: List[float] = []
        for cat, col in (
            ("measurement", "pct_measurement"),
            ("anchors", "pct_anchors"),
            ("blank", "pct_blank"),
            ("linearity", "pct_linearity"),
            ("drift", "pct_drift"),
        ):
            pct = float(row.get(col, 0.0)) if col in summary_df.columns else 0.0
            if pct > 0.0 and u_c > 0.0:
                comps.append(u_c * float(np.sqrt(pct / 100.0)))
                dofs.append(meas_dof if cat == "measurement" else stage_dofs[cat])

        if comps:
            _, nu_eff = welch_satterthwaite(comps, dofs)
        else:
            nu_eff = meas_dof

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
) -> pd.DataFrame:
    """
    Runs GUM Supplement 1 (JCGM 101:2008) Monte Carlo uncertainty propagation across
    active pre-calibration stage parameters, anchor measured/certified uncertainties,
    and sample measurement uncertainties.
    """
    if batch.summary is None or batch.strategy is None:
        raise RuntimeError("Run .process() before running Monte Carlo propagation.")
    if n_trials < 100:
        raise ValueError(f"n_trials must be >= 100 (got {n_trials}).")
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must lie strictly between 0 and 1 (got {confidence}).")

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

    param_specs: List[PerturbationParam] = []
    for stage in ordered_stages:
        param_specs.extend(stage.get_perturbation_params(summary_data))

    base_params: Dict[str, float] = {p.name: p.value for p in param_specs}
    param_draws: Dict[str, np.ndarray] = {}
    for p in param_specs:
        if p.uncertainty > 0 and not np.isnan(p.uncertainty):
            draws = rng.normal(p.value, p.uncertainty, size=n_trials)
            if p.name == "a_blk" and p.max_step is not None:
                # Keep sampled blank area strictly below smallest raw peak area
                upper = p.value + 3.9 * p.max_step
                draws = np.clip(draws, None, upper)
            param_draws[p.name] = draws

    # Anchor & sample noise draws
    r_anc_noise = rng.normal(0.0, np.where(u_r_anc > 0, u_r_anc, 0.0), size=(n_trials, len(anchor_names)))
    t_anc_draws = t_anc_0 + rng.normal(0.0, np.where(u_t_anc > 0, u_t_anc, 0.0), size=(n_trials, len(anchor_names)))
    r_samp_noise = rng.normal(0.0, np.where(u_samp > 0, u_samp, 0.0), size=(n_trials, len(summary_index)))

    # Nominal grouped means under unperturbed pre-cal params
    if param_draws:
        nom_vals = base_vals.copy()
        for stage in ordered_stages:
            nom_vals = stage.apply_with_params(nom_vals, summary_data, base_params)
        nom_grouped = pd.Series(nom_vals).groupby(group_names_arr).mean()
        nom_samp = nom_grouped.reindex(summary_index).to_numpy(dtype=float)
        nom_anc = nom_grouped.reindex(anchor_names).to_numpy(dtype=float)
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
            grp_m = pd.Series(vals).groupby(group_names_arr).mean()
            delta_samp = grp_m.reindex(summary_index).to_numpy(dtype=float) - nom_samp
            delta_anc = grp_m.reindex(anchor_names).to_numpy(dtype=float) - nom_anc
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

    if len(hist) < 2:
        raise ValueError(
            f"Top-down uncertainty estimation requires at least 2 QC records for '{standard_name}' (found {len(hist)})."
        )

    measured = hist["measured_value"].to_numpy(dtype=float)
    if "bias" in hist.columns:
        bias = hist["bias"].to_numpy(dtype=float)
    else:
        bias = measured - hist["true_value"].to_numpy(dtype=float)

    n_runs = len(hist)
    u_rw = float(np.std(measured, ddof=1))
    mean_bias = float(np.mean(bias))
    sd_bias = float(np.std(bias, ddof=1))

    if u_cref is not None:
        u_cref_val = float(u_cref)
    elif "u_true" in hist.columns:
        u_cref_val = float(hist["u_true"].iloc[-1])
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
