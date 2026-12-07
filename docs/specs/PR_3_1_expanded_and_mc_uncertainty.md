# Metrological Specification: Expanded Uncertainty, Monte Carlo & Top-Down Estimators

- **Slice ID:** `PR 3.1`
- **Target Branch:** `feat/expanded-and-mc-uncertainty`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Expanded measurement uncertainty ($U = k \cdot u_c$) and alternative uncertainty combination approaches (Kragten, GUM-S1 Monte Carlo, and top-down reproducibility + bias).
- **GUM (JCGM 100:2008):** Welch-Satterthwaite effective degrees of freedom ($\nu_{\text{eff}}$) and Student-$t$ coverage factors $k$.
- **GUM Supplement 1 (JCGM 101:2008):** Propagation of distributions using a Monte Carlo method.
- **Nordtest Report TR 537 (Magnusson et al.):** Top-down measurement uncertainty combining within-laboratory reproducibility ($u_{R_w}$) and method/laboratory bias ($u_{\text{bias}}$) from longitudinal QC logs.

---

## 2. Mathematical Formulation & Uncertainty Convention

### Welch-Satterthwaite Expanded Uncertainty
Given $1\sigma$ component uncertainties $u_i$ with degrees of freedom $\nu_i$ ($\nu_i = \infty$ for Type B terms):

$$
\nu_{\text{eff}} = \frac{u_c^4}{\sum_i \frac{u_i^4}{\nu_i}}, \qquad k = t_{(1 + p)/2,\, \nu_{\text{eff}}}, \qquad U = k \cdot u_c
$$

### GUM-S1 Monte Carlo (`propagate_monte_carlo`)
Draws $M$ joint random realizations across active pre-calibration stage `PerturbationParam`s (using multivariate draws when stage parameter covariances are present), anchor measured means, anchor certified values $\mathcal{N}(T_k, u_{T,k})$, and sample measurement means, evaluating the end-to-end calibration pipeline for each trial to obtain `mc_mean`, `mc_std`, and quantile intervals `[mc_ci_low, mc_ci_high]`. Supports `distribution="normal"` (default) and `distribution="student_t"` (shifted/scaled $t_{\nu}$ draws for small-$n$ Type A inputs per JCGM 101:2008 §6.4.9).

### Top-Down / Nordtest TR 537 (`compute_top_down_uncertainty`)
From $n \ge 2$ longitudinal QC runs of a control standard with certified $1\sigma$ uncertainty $u_{C_{\text{ref}}}$:

$$
u_{R_w} = s(\text{measured}), \qquad u_{\text{bias}} = \sqrt{\bar b^2 + \frac{s_b^2}{n} + u_{C_{\text{ref}}}^2}, \qquad u_c = \sqrt{u_{R_w}^2 + u_{\text{bias}}^2}, \qquad U = k \cdot u_c
$$

---

## 3. Public API & DataFrame Schema Contract

- `isotools/metrology/uncertainty.py`:
  - `welch_satterthwaite(u_components, dofs) -> Tuple[float, float]`
  - `coverage_factor(eff_dof, confidence=0.95, fixed_k=None) -> float`
  - `compute_batch_expanded_uncertainty(batch, confidence=0.95, fixed_k=None) -> pd.DataFrame`
  - `propagate_monte_carlo(batch, n_trials=10_000, seed=None, confidence=0.95, distribution="normal") -> pd.DataFrame`
  - `TopDownUncertaintyResult` dataclass & `compute_top_down_uncertainty(qc_source, standard_name, u_cref=None, target_column=None, k=2.0) -> TopDownUncertaintyResult`
- `Batch.process()` populates `expanded_uncertainty`, `coverage_factor`, and `eff_dof` on `batch.summary` alongside `combined_uncertainty`.
- `Batch.get_report(round_decimals=2, include_expanded=True)` exposes `expanded_uncertainty`, `coverage_factor`, and `eff_dof` by default (opt-out via `include_expanded=False`).

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Type B components (`method_precision` floor, `u_true`, manual slopes) contribute $\nu_i = \infty$ (zero denominator term) and are strictly separated from Type A anchor measurement SEMs (`_anchor_dofs`) and stage Type A fits; when all components are Type B, $\nu_{\text{eff}} = \infty$ and $k = z_{(1+p)/2} \approx 1.96$.
- `propagate_monte_carlo` safely bounds sampled `a_blk` strictly below the minimum observed raw peak area so $A_{\text{net}} \gt 0$.
- `compute_top_down_uncertainty` requires at least $n = 2$ historical QC entries.

---

## 5. Golden Reference Example

1. **Welch-Satterthwaite:** $u_1 = 0.3$ ($\nu_1 = 4$), $u_2 = 0.4$ ($\nu_2 = \infty$) $\implies u_c = 0.5$, $\nu_{\text{eff}} = 0.5^4 / (0.3^4 / 4) = 30.86419753...$, $k = t_{0.975, 30.86419753} \approx 2.040$, $U \approx 1.020$.
2. **Existing Golden Suite:** All `combined_uncertainty` ($u_c$) and `pct_*` values in `tests/golden/snapshots.json` remain unchanged within `1e-12`.

---

## 6. Backward Compatibility & Deprecation Plan

- `combined_uncertainty` ($1\sigma$, $k=1$) remains intact on `Batch.summary`, `Batch.report`, `Batch.uncertainty_budget`, and `Batch.qaqc`.
- `Batch.get_report(..., include_expanded=False)` returns the exact `v0.1.0` column set.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `isotools/metrology/uncertainty.py` implemented with strict typing (`mypy`).
- [x] `Batch.process()` and `Batch.get_report()` updated and exported.
- [x] `tests/test_metrology_uncertainty.py` and `tests/golden/` pass; `make check` exits 0.
