# Metrological Specification: Westgard Rules, CUSUM & Proficiency Testing Scoring

- **Slice ID:** `PR 3.3`
- **Target Branch:** `feat/westgard-cusum-pt-scoring`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Internal quality control charting (Westgard / Nelson rules, tabular CUSUM) and external proficiency testing performance scores ($z$, $z'$, $\zeta$, $E_n$).
- **ISO 13528:2022:** Statistical methods for use in proficiency testing by interlaboratory comparison.
- **Westgard et al. (1981), *Clin. Chem.* 27(3), 493–501:** Multi-rule Shewhart control procedure ($1_{2s}$, $1_{3s}$, $2_{2s}$, $R_{4s}$, $4_{1s}$, $7_x$).
- **Montgomery (2019):** Tabular standardized CUSUM ($C^+$, $C^-$) with reference value $k$ and decision interval $h$.

---

## 2. Mathematical Formulation & Uncertainty Convention

### Proficiency Testing Scores (`compute_pt_scores`)
Given laboratory value $x_{\text{lab}}$ (1$\sigma$ uncertainty $u_{\text{lab}}$, coverage $k_{\text{lab}}$), assigned PT value $x_{\text{pt}}$ (1$\sigma$ uncertainty $u_{\text{pt}}$, coverage $k_{\text{pt}}$), and standard deviation for proficiency assessment $\sigma_{\text{pt}}$:

$$
z = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sigma_{\text{pt}}}, \qquad z' = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sqrt{\sigma_{\text{pt}}^2 + u_{\text{pt}}^2}}
$$

$$
\zeta = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sqrt{u_{\text{lab}}^2 + u_{\text{pt}}^2}}, \qquad E_n = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sqrt{(k_{\text{lab}} u_{\text{lab}})^2 + (k_{\text{pt}} u_{\text{pt}})^2}}
$$

Classification: $|z|, |z'|, |\zeta| \le 2.0$ is `satisfactory`, $2.0 \lt |\cdot| \lt 3.0$ is `questionable`, and $|\cdot| \ge 3.0$ is `unsatisfactory`; $|E_n| \le 1.0$ is `satisfactory` else `unsatisfactory`.

### Tabular Standardized CUSUM (`QualityControlLog.compute_cusum`)
From standardized residuals $z_i = (y_i - \mu) / \sigma$:

$$
C_i^+ = \max(0,\, C_{i-1}^+ + z_i - k_{\text{slack}}), \qquad C_i^- = \min(0,\, C_{i-1}^- + z_i + k_{\text{slack}})
$$

Flagged `out_of_control = True` when $C_i^+ \gt h$ or $C_i^- \lt -h$ (defaults $k_{\text{slack}} = 0.5$, $h = 5.0$).

### Westgard Multi-Rule Evaluation (`QualityControlLog.evaluate_westgard_rules`)
Evaluates `1_2s` (`WARNING`, $|z_i| \gt 2$), and `REJECT` rules `1_3s` ($|z_i| \gt 3$), `2_2s` (2 consecutive $\gt 2$ on the same side), `R_4s` ($z_i \cdot z_{i-1} \lt 0$ and $|z_i - z_{i-1}| \gt 4$), `4_1s` (4 consecutive $\gt 1$ on the same side), and `7_x` (7 consecutive on the same side of the mean).

---

## 3. Public API & DataFrame Schema Contract

- `isotools/metrology/pt.py` (re-exported from `isotools.metrology` and `isotools`):
  - `PTScoreResult` frozen dataclass
  - `compute_pt_scores(...) -> PTScoreResult`
  - `evaluate_pt_table(df, ...) -> pd.DataFrame`
- `QualityControlLog` extensions in `isotools/qaqc_log.py`:
  - `evaluate_westgard_rules(standard_name, target_column=None, target_value=None, target_sd=None) -> pd.DataFrame`
  - `compute_cusum(standard_name, target_column=None, target_value=None, target_sd=None, k_slack=0.5, h_limit=5.0) -> pd.DataFrame`
  - `plot_cusum(...) -> plt.Axes`
  - `save_cusum_html(...) -> None`

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Missing `sigma_pt` leaves `z_score` / `z_prime_score` as `None`; `z_classification` falls back gracefully from `z_score` to `z_prime_score` to `zeta_score`.
- Zero or negative `sigma_pt` / `target_sd` / `h_limit` raises `ValueError`.
- Single-point or zero-dispersion QC histories produce zero $z$-scores without division by zero.

---

## 5. Golden Reference Example

- ISO 13528 worked check: $x_{\text{lab}} = 10.45$, $x_{\text{pt}} = 10.00$, $\sigma_{\text{pt}} = 0.20$, $u_{\text{lab}} = 0.12$, $u_{\text{pt}} = 0.08$, $k=2$ yields $z = 2.25$ (`questionable`), $z' = 2.0889...$, $\zeta = 3.1201...$, $E_n = 1.5600...$ (`unsatisfactory`).

---

## 6. Backward Compatibility & Deprecation Plan

- `QualityControlLog` CSV schema and existing `plot_shewhart` / `save_shewhart_html` behavior are preserved intact.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `isotools/metrology/pt.py` implemented with strict typing (`mypy`) and exported.
- [x] `QualityControlLog` extended with Westgard rules, CUSUM, and charts.
- [x] `tests/test_westgard_cusum_pt.py` and `make check` pass.
