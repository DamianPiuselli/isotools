# Metrological Specification: Weighted & York Linear Calibration and PIT Advisory

- **Slice ID:** `PR 2.3`
- **Target Branch:** `feat/weighted-york-calibration`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Calibration regression accounting for unequal anchor uncertainties and errors-in-variables; Principle of Identical Treatment (Werner & Brand, 2001).
- **York et al. (2004):** *"Unified equations for the slope, intercept, and standard errors of the best straight line"*, *Am. J. Phys.* 72(3), 367–375.
- **GUM (JCGM 100:2008):** Kragten numerical propagation over sample repeatability, anchor measured SEM, and certified anchor uncertainty ($1\sigma$).

---

## 2. Mathematical Formulation & Uncertainty Convention

### `WeightedLinear` (WLS)
Given anchors $k = 1 \dots K$ ($K \ge 2$) with weights $w_k = 1 / u_{r,k}^2$ (equal weights if any $u_{r,k} \le 0$):

$$
m = \frac{\sum_k w_k (t_k - \bar t_w)(r_k - \bar r_w)}{\sum_k w_k (t_k - \bar t_w)^2}, \qquad b = \bar r_w - m \bar t_w
$$

### `YorkLinear` (`fit_york`)
Fits $Y = b X + a$ ($X_k = t_k$, $Y_k = r_k$, $\sigma_{X,k} = u_{t,k}$, $\sigma_{Y,k} = u_{r,k}$) using York et al. (2004) in $\sigma^2$-form (singularity-free when $\sigma_{X,k} = 0$ for primary scale anchors):

$$
W_k = \frac{1}{\sigma_{Y,k}^2 + b^2 \sigma_{X,k}^2 - 2 b r_k \sigma_{X,k} \sigma_{Y,k}}
$$

$$
\beta_k = W_k \left[ U_k \sigma_{Y,k}^2 + b V_k \sigma_{X,k}^2 - (b U_k + V_k) r_k \sigma_{X,k} \sigma_{Y,k} \right], \qquad b_{\text{new}} = \frac{\sum_k W_k \beta_k V_k}{\sum_k W_k \beta_k U_k}
$$

with goodness-of-fit $\chi^2 = \sum_k W_k (Y_k - b X_k - a)^2$, $\text{MSWD} = \chi^2 / (K - 2)$ ($K \ge 3$), and Kragten propagation preserving $1\sigma$ uncertainties without ad-hoc inflation.

---

## 3. Public API & DataFrame Schema Contract

- `isotools/strategies/weighted.py`:
  - `YorkFitResult(slope, intercept, slope_std_err, intercept_std_err, chi_squared, reduced_chi_squared, lack_of_fit_pvalue, n_iter)`
  - `fit_york(x, y, sx, sy, r=None, tol=1e-12, max_iter=200) -> YorkFitResult`
  - `WeightedLinear(CalibrationStrategy)`
  - `YorkLinear(CalibrationStrategy)`
- `isotools/diagnostics.py`:
  - `check_pit_matrix_alerts(batch, valid) -> List[Dict]` wired into `detect_batch_outliers(batch)`.

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Primary anchors with `u_true == 0.0` (e.g. `NBS19`, `VSMOW`, `IAEA-S-1`) remain finite and stable via $\sigma^2$-form weights.
- All-zero anchor variances fall back cleanly to OLS.
- PIT advisory alerts inspect `ReferenceMaterial.matrix` across anchors and optional `"matrix"` metadata column on samples; never modifies numerical values or `combined_uncertainty`.

---

## 5. Golden Reference Example

Pearson's 1901 10-point dataset with York (1966) weights ($x = [0.0 \dots 7.4]$, $y = [5.9 \dots 1.5]$, $w_x = [1000 \dots 1]$, $w_y = [1 \dots 1000]$) must yield:
- `slope = -0.480533407`
- `intercept = 5.47991022`
- `slope_std_err = 0.0579850...` (York 2004 exact)
- `intercept_std_err = 0.2949707...` (York 2004 exact)

---

## 6. Backward Compatibility & Deprecation Plan

- Purely additive strategies and advisory alerts; zero breaking changes to `SinglePointOffset`, `TwoPointLinear`, `MultiPointLinear`, or `tests/golden/`.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `WeightedLinear`, `YorkLinear`, and `fit_york` implemented and exported.
- [x] `check_pit_matrix_alerts` integrated into `detect_batch_outliers`.
- [x] `tests/test_weighted_york_and_pit.py` and untouched `tests/golden/` pass; `make check` exits 0.
