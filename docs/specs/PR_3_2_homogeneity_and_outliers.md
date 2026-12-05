# Metrological Specification: Sampling, Homogeneity ANOVA & Classical Outlier Tests

- **Slice ID:** `PR 3.2`
- **Target Branch:** `feat/homogeneity-and-outliers`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Homogeneity assessment of reference/bulk materials, sampling uncertainty combination, and classical small-sample outlier tests (Cochran, Grubbs, Dixon Q).
- **ISO 13528:2022 (Annex B) & ISO Guide 35:2017:** One-way random-effects ANOVA for homogeneity ($s_w$, $s_{\text{bb}}$, $u_{\text{bb}}^*$, $u_{\text{bb}}$), sufficient homogeneity check against $0.3\sigma_{\text{pt}}$, and the Fearn & Thompson (2001) criterion.
- **Eurachem / CITAC Guide:** Uncertainty estimation from sampling ($u_c = \sqrt{u_{\text{analytical}}^2 + u_{\text{sampling}}^2 + u_{\text{bb}}^2}$).
- **Rorabacher (1991), *Anal. Chem.* 63(2), 139–146:** Critical values for two-sided Dixon $Q_{10}$ outlier tests ($3 \le N \le 10$).

---

## 2. Mathematical Formulation & Uncertainty Convention

### Homogeneity ANOVA (`test_homogeneity_anova`)
For $m \ge 2$ units with $n_i \ge 2$ replicates ($N = \sum n_i$) and effective group size $n_0 = \frac{1}{m-1}\left(N - \frac{\sum n_i^2}{N}\right)$:

$$
s_w = \sqrt{MS_{\text{within}}}, \qquad s_{\text{bb}} = \sqrt{\max\!\left(0, \frac{MS_{\text{between}} - MS_{\text{within}}}{n_0}\right)}
$$

$$
u_{\text{bb}}^* = \sqrt{\frac{MS_{\text{within}}}{n_0}} \cdot \left(\frac{2}{\nu_{\text{within}}}\right)^{1/4}, \qquad u_{\text{bb}} = \max(s_{\text{bb}}, u_{\text{bb}}^*)
$$

With proficiency standard deviation $\sigma_{\text{pt}}$:
- **ISO 13528:** sufficiently homogeneous if $s_{\text{bb}} \le 0.3\sigma_{\text{pt}}$.
- **Fearn & Thompson (2001):** critical bound $c = F_1 (0.3\sigma_{\text{pt}})^2 + F_2 MS_{\text{within}}$, where $F_1 = \chi^2_{1-\alpha,\, m-1}/(m-1)$ and $F_2 = (F_{1-\alpha,\, m-1, \nu_{\text{within}}} - 1)/n_0$; sufficiently homogeneous if $s_{\text{bb}} \le \sqrt{c}$.

### Sampling Uncertainty Combination (`combine_sampling_uncertainty`)

$$
u_{\text{total}} = \sqrt{u_{\text{analytical}}^2 + u_{\text{sampling}}^2 + u_{\text{bb}}^2}
$$

### Classical Outlier Tests
- **Cochran's $C$ test:** $C = s_{\max}^2 / \sum_{i=1}^p s_i^2$ with equal replicate size $n \ge 2$.
- **Grubbs' $G$ test:** $G = \max_i |x_i - \bar x| / s$ ($N \ge 3$) using exact Student-$t$ critical thresholds.
- **Dixon's $Q_{10}$ test:** $Q = \max(x_{(2)} - x_{(1)}, x_{(N)} - x_{(N-1)}) / (x_{(N)} - x_{(1)})$ for $3 \le N \le 10$ using Rorabacher (1991) tables at $\alpha \in \{0.10, 0.05, 0.01\}$.

---

## 3. Public API & DataFrame Schema Contract

- `isotools/metrology/homogeneity.py` (re-exported from `isotools.metrology` and `isotools`):
  - `HomogeneityResult` frozen dataclass
  - `test_homogeneity_anova(data, group_col=None, value_col=None, sigma_pt=None, criterion="iso13528", alpha=0.05) -> HomogeneityResult`
  - `combine_sampling_uncertainty(u_analytical, u_sampling=0.0, u_homogeneity=0.0)`
  - `OutlierTestResult` frozen dataclass
  - `cochran_test(groups, alpha=0.05) -> OutlierTestResult`
  - `grubbs_test(values, alpha=0.05, two_sided=True) -> OutlierTestResult`
  - `dixon_q_test(values, alpha=0.05) -> OutlierTestResult`

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- When $MS_{\text{between}} \le MS_{\text{within}}$, $s_{\text{bb}} = 0$ and `u_bb` safely falls back to the repeatability-limited $u_{\text{bb}}^*$.
- `cochran_test` enforces $p \ge 2$ groups with equal $n \ge 2$ replicates; `grubbs_test` enforces $N \ge 3$; `dixon_q_test` enforces $3 \le N \le 10$ and $\alpha \in \{0.10, 0.05, 0.01\}$.
- Zero within-group variance or zero sample dispersion returns `is_outlier=False` without division by zero.

---

## 5. Golden Reference Example

- Balanced ISO 13528 homogeneity dataset ($m=10$, $n=2$): exact match between analytical hand calculation and `test_homogeneity_anova` ($s_w$, $s_{\text{bb}}$, $u_{\text{bb}}^*$, $u_{\text{bb}}$).
- Unbalanced / zero-$s_{\text{bb}}$ fallback ($MS_{\text{between}} \lt MS_{\text{within}}$): $s_{\text{bb}} = 0$ and $u_{\text{bb}} = u_{\text{bb}}^*$.

---

## 6. Backward Compatibility & Deprecation Plan

- Purely additive module under `isotools/metrology/`; existing `Batch.detect_outliers()` and `tests/golden/` behavior are unchanged.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `isotools/metrology/homogeneity.py` implemented with strict typing (`mypy`).
- [x] Exported from `isotools/metrology/__init__.py` and `isotools/__init__.py`.
- [x] `tests/test_homogeneity_and_outliers.py` and `make check` pass.
