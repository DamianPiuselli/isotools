# Calibration and Uncertainty

`isotools` prioritizes rigorous error propagation to ensure that reported isotope values are scientifically defensible and compliant with ISO/IEC 17025 and GUM (JCGM 100:2008) traceability principles.

## Calibration Strategies

The library supports three calibration models (subclassing `CalibrationStrategy` in `isotools.strategies`) to normalize pre-calibrated working delta values ($\delta_{\text{meas}}$) to international reference scales (e.g., VSMOW-SLAP, VPDB, AIR-N2).

All strategies model the instrument response as:

$$
\delta_{\text{meas}} = m \times \delta_{\text{true}} + b
$$

and invert the relationship to normalize sample measurements:

$$
\delta_{\text{corrected}} = \frac{\delta_{\text{meas}} - b}{m}
$$

### 1. Single-Point Offset (`SinglePointOffset`)
Used when a single anchor reference material is available (assumes unit scale factor $m = 1$ and corrects for an additive offset $b$):

$$
\delta_{\text{corrected}} = \delta_{\text{meas}} - (\bar{\delta}_{\text{anchor,meas}} - \delta_{\text{anchor,true}})
$$

### 2. Two-Point Linear Normalization (`TwoPointLinear`)
The standard two-anchor normalization technique recommended by IUPAC/IAEA. It uses two reference materials spanning the expected isotopic range of the samples to solve exactly for scale compression/expansion ($m$) and offset ($b$):

$$
m = \frac{\bar{\delta}_{\text{meas,2}} - \bar{\delta}_{\text{meas,1}}}{\delta_{\text{true,2}} - \delta_{\text{true,1}}}, \quad b = \bar{\delta}_{\text{meas,1}} - m \times \delta_{\text{true,1}}
$$

### 3. Multi-Point Linear OLS (`MultiPointLinear`)
For analytical sequences with $K \ge 3$ anchor standards, Ordinary Least Squares (OLS) regression is used to fit measured working values against certified anchor delta values across all registered anchors.

Following the FIRMS Good Practice Guide and GUM (JCGM 100:2008), `MultiPointLinear` propagates the explicit anchor measurement SEMs $u(\bar\delta_{\text{meas},i})$ and certified uncertainties $u(\delta_{\text{true},i})$ through the OLS regression inside the Kragten perturbations — which naturally accounts for slope/intercept uncertainty and inverse-regression leverage without artificially inflating sample uncertainty.

When $K \ge 3$, `MultiPointLinear` also computes the **OLS calibration fit residual standard error** ($s_{y/x}$) and a **$\chi^2$ goodness-of-fit diagnostic** against the expected per-anchor variance $\sigma_i^2 = u^2(\bar\delta_{\text{meas},i}) + m^2 \times u^2(\delta_{\text{true},i})$:

$$
s_{y/x} = \sqrt{\frac{\sum_{i=1}^{K} \left(\bar{\delta}_{\text{meas},i} - (m \times \delta_{\text{true},i} + b)\right)^2}{K - 2}}, \quad \chi^2 = \sum_{i=1}^{K} \frac{\left(\bar{\delta}_{\text{meas},i} - (m \times \delta_{\text{true},i} + b)\right)^2}{u^2(\bar{\delta}_{\text{meas},i}) + m^2 \times u^2(\delta_{\text{true},i})}
$$

If the $\chi^2$ test indicates significant lack-of-fit ($p \lt 0.05$ at $K - 2$ degrees of freedom), `Batch.detect_outliers()` emits a **`Calibration Lack-of-Fit`** alert in `batch.alerts` so the analyst can investigate matrix mismatch, detector nonlinearity, or unremoved pre-calibration effects rather than masking them inside inflated error bars.

## Full-Pipeline Uncertainty Propagation (The Kragten Method)

Analytical partial-derivative formulas for error propagation become cumbersome and error-prone in multi-stage CF-IRMS pipelines. `isotools` uses the **Kragten Numerical Differentiation** method (`isotools.utils.kragten.propagate_kragten` and `propagate_kragten_budget`).

### How It Works
1.  **Identify Inputs:** For each sample, the model collects all uncertain input quantities ($x_i$):
    *   Sample replicate measurement uncertainty $u(\bar\delta_{\text{sample}})$ (empirical SEM floored by $\sigma_{\text{method}} / \sqrt{n}$, or instrumental method precision).
    *   Anchor measured uncertainties $u(\bar{\delta})$ and certified uncertainties $u(\delta_{\text{true}})$.
    *   **Pre-calibration correction parameters** ($\bar A_{\text{blk}}, \bar\delta_{\text{blk}}, m_{\text{lin}}, m_{\text{drift}}$) when those corrections are active.
2.  **Numerical Perturbation:** Each calibration input is perturbed one at a time by its standard uncertainty $u(x_i)$, and the calibration model is re-evaluated to compute individual sensitivity shifts:

$$
\Delta y_i = f(x_1, \dots, x_i + u(x_i), \dots) - f(x_1, \dots, x_k)
$$

Shared pre-calibration parameters ($\bar A_{\text{blk}}, \bar\delta_{\text{blk}}, m_{\text{lin}}, m_{\text{drift}}$) are perturbed **jointly across both anchor replicates and sample replicates** through the end-to-end calibration equation. This preserves exact invariance to arbitrary reference area choices ($A_{\text{ref}}$) and properly cancels shared systematic errors when samples and anchors share similar peak sizes or sequence positions.
3.  **Quadrature Combination:** The resulting variance contributions are combined in quadrature to obtain the combined standard uncertainty $u_c$:

$$
u_c(y) = \sqrt{\sum_{i=1}^{k} (\Delta y_i)^2}
$$

### Pre-Calibration Uncertainty Components
When pre-calibration stages are active on a `Batch`, `Batch._compute_precalibration_uncertainties()` quantifies their combined-scale variances (`var_blank`, `var_linearity`, `var_drift`) via joint central-difference Kragten perturbations through both anchors and samples:
-   **Blank Correction (`var_blank`):** Jointly perturbs the mean blank peak area $\bar A_{\text{blk}}$ (by `sem_area`) and mean blank delta $\bar\delta_{\text{blk}}$ (by `sem_delta`) through the mass-balance equation for both anchors and samples before scale normalization.
-   **Linearity Correction (`var_linearity`):** Jointly perturbs the linearity slope $m_{\text{lin}}$ (by its OLS standard error $s_{m_{\text{lin}}}$) across both anchors and samples, ensuring exact invariance to $A_{\text{ref}}$.
-   **Drift Correction (`var_drift`):** Jointly perturbs the drift slope $m_{\text{drift}}$ (by its OLS standard error $s_{m_{\text{drift}}}$) across both anchors and samples, capturing both offset and slope coupling when anchors span different sequence positions.

### Uncertainty Budget Decomposition (`batch.uncertainty_budget`)
`propagate_kragten_budget()` records the squared percentage variance contribution of each error category:

$$
\text{Contribution}_i = \frac{(\Delta y_i)^2}{u_c^2} \times 100
$$

After calling `batch.process()`, inspect `batch.uncertainty_budget` (also exported to the `Uncertainty_Budget` Excel sheet and HTML report) to view the percentage breakdown across:
-   `pct_measurement`: Sample replicate scatter (`SEM` floored by $\sigma_{\text{method}} / \sqrt{n}$, or $\sigma_{\text{method}} / \sqrt{n}$)
-   `pct_anchors`: Reference material certified and measured uncertainties
-   `pct_blank`: Blank mass-balance correction uncertainty
-   `pct_linearity`: Peak-size linearity slope uncertainty
-   `pct_drift`: Temporal drift slope uncertainty

### Sample Measurement Uncertainty Basis
By default (`batch.process(strategy, use_method_precision=False)`):
-   Sample and anchor measurement uncertainties use the empirical **Standard Error of the Mean (SEM)** of their replicates ($s / \sqrt{n}$), floored by the configured instrumental method precision, $\max(\text{SEM}, \sigma_{\text{method}} / \sqrt{n})$, so identical small $N$ replicates ($n = 2$ with $\text{SEM} = 0$) do not receive an unrealistically zero measurement uncertainty.
-   If a sample has only a single replicate ($n = 1$), `isotools` automatically falls back to the configured instrumental repeatability (`config.method_precision`) and logs a diagnostic notice in `batch.alerts`.
-   If `use_method_precision=True` is passed to `batch.process()`, all sample and anchor measurement uncertainties use $\sigma_{\text{method}} / \sqrt{n}$.

## Elemental Composition Uncertainty (`calibrate_elemental_composition`)

For weighed solid samples analyzed by EA-IRMS, `batch.calibrate_elemental_composition()` calculates the instrumental response factor $k$ (mg of element per $\text{V s}$ of peak area) by fitting standard elemental mass against integrated peak area through the origin:

$$
k = \frac{\sum_{i=1}^{N_{\text{std}}} A_i \times M_i}{\sum_{i=1}^{N_{\text{std}}} A_i^2}
$$

where the certified elemental mass for standard $i$ is:

$$
M_i = \text{Amount}_i \times \frac{w_i}{100}
$$

The total relative uncertainty of the response factor $u_{\text{rel}}(k)$ combines replicate variation across standards and the certified uncertainty of the reference material's mass fraction (`ReferenceMaterial.u_mass_fraction`) in quadrature:

$$
u_{\text{rel}}(k) = \sqrt{u_{\text{rel,rep}}^2 + u_{\text{rel,cert}}^2}
$$

For each sample group, the combined standard uncertainty of the elemental weight percent $u(w_{\text{sample}})$ combines the empirical sample replicate SEM and calibration response factor uncertainty:

$$
u(w_{\text{sample}}) = \sqrt{\text{SEM}^2(w) + \left(w_{\text{sample}} \times u_{\text{rel}}(k)\right)^2}
$$

## Dual-Isotope Derived Uncertainties

When combining two isotopic dimensions in `generate_dual_isotope_html_report()`, secondary geochemical tracers are calculated with full first-order Taylor series error propagation:

### 1. Deuterium Excess ($d\text{-excess}$)
In meteoric water analysis ($\delta^{2}\text{H}$ and $\delta^{18}\text{O}$):

$$
d = \delta^{2}\text{H} - 8 \times \delta^{18}\text{O}
$$

Assuming covariance between independently normalized hydrogen and oxygen analytical batches is negligible ($\text{cov} \approx 0$):

$$
u(d) = \sqrt{u^2(\delta^{2}\text{H}) + 64 \times u^2(\delta^{18}\text{O})}
$$

### 2. Atomic $\text{C/N}$ Ratio ($\text{C/N}_{\text{atomic}}$)
In organic matter and particulate ecology (%C and %N):

$$
\text{C/N}_{\text{mass}} = \frac{w_{\text{C}}}{w_{\text{N}}}, \quad \text{C/N}_{\text{atomic}} = \frac{w_{\text{C}}}{w_{\text{N}}} \times \frac{14.0067}{12.011}
$$

Propagating the elemental uncertainties:

$$
u(\text{C/N}_{\text{atomic}}) = \text{C/N}_{\text{atomic}} \times \sqrt{\left(\frac{u(w_{\text{C}})}{w_{\text{C}}}\right)^2 + \left(\frac{u(w_{\text{N}})}{w_{\text{N}}}\right)^2}
$$

---

## Expanded Pre-Calibration & Regression Strategies (FIRMS 3rd Edition)

### 1. Varying-Mass Indirect Blank (`IndirectBlankStage`)
When dedicated empty-capsule blanks are unavailable or unreliable, `batch.apply_indirect_blank_correction(standards)` fits Ohlsson & Wallmark (1999):

$$
\delta_{\text{meas}, i} - T_i = c + \frac{\theta_1}{A_i} + \theta_2 \left(\frac{-T_i}{A_i}\right)
$$

where $\hat{A}_{\text{blk}} = \theta_2$ and $\hat{\delta}_{\text{blk}} = \theta_1 / \theta_2 + c$, propagating parameter covariance jointly into Kragten and Monte Carlo uncertainty estimates.

### 2. Piecewise Bracketing & Quadratic Drift (`BracketingDriftStage`, `QuadraticDriftStage`)
`batch.apply_drift_correction(monitor, method=...)` supports `"linear"`, `"bracketing"` (piecewise linear interpolation across contiguous monitor blocks), and `"quadratic"` ($c_1 \Delta r + c_2 \Delta r^2$ centered at monitor mean row), all wired into `Batch.stages` for joint uncertainty propagation.

### 3. Weighted & Errors-in-Variables Calibration (`WeightedLinear`, `YorkLinear`)
* **`WeightedLinear`:** Weighted least squares using inverse anchor measurement variance ($1/u_r^2$).
* **`YorkLinear`:** Iterative York et al. (2004) regression jointly weighting anchor measurement SEM ($u_r$) and certified reference uncertainty ($u_{\text{true}}$), reporting $\chi^2_{\text{red}}$ and lack-of-fit $p$-values alongside Kragten uncertainties.

---

## FIRMS / GUM Expanded Uncertainty, Monte Carlo & Top-Down Estimators

### 1. Welch-Satterthwaite Expanded Uncertainty (`isotools.metrology.uncertainty`)
`Batch.process()` preserves 1$\sigma$ `combined_uncertainty` ($u_c$) internally while computing effective degrees of freedom $\nu_{\text{eff}}$ via Welch-Satterthwaite and Student-$t$ expanded uncertainty $U = k \cdot u_c$ (`expanded_uncertainty`, `coverage_factor`, `eff_dof`):

$$
\nu_{\text{eff}} = \frac{u_c^4}{\sum_i \frac{u_i^4}{\nu_i}}, \qquad k = t_{(1+p)/2,\, \nu_{\text{eff}}}, \qquad U = k \cdot u_c
$$

Type B terms (method precision floor, certified $u_{\text{true}}$) carry $\nu_i = \infty$.

### 2. GUM-S1 Monte Carlo (`propagate_monte_carlo`)
Draws joint Gaussian trials across active stage `PerturbationParam`s, anchor means/certificates, and sample means, propagating non-linear transformations (such as blank mass balance) to report `mc_mean`, `mc_std`, and empirical `[mc_ci_low, mc_ci_high]`.

### 3. Nordtest TR 537 Top-Down Estimator (`compute_top_down_uncertainty`)
Combines longitudinal within-lab reproducibility ($u_{R_w}$) and bias uncertainty ($u_{\text{bias}}$) from `QualityControlLog`:

$$
u_{\text{bias}} = \sqrt{\bar b^2 + \frac{s_b^2}{n} + u_{C_{\text{ref}}}^2}, \qquad u_c = \sqrt{u_{R_w}^2 + u_{\text{bias}}^2}, \qquad U = k \cdot u_c
$$

---

## Homogeneity, Sampling, Outliers & PT Scoring (`isotools.metrology`)

* **Homogeneity ANOVA (`test_homogeneity_anova`):** ISO 13528:2022 Annex B / ISO Guide 35 one-way ANOVA ($s_w$, $s_{\text{bb}}$, repeatability-limited $u_{\text{bb}}^*$, $u_{\text{bb}} = \max(s_{\text{bb}}, u_{\text{bb}}^*)$) with ISO 13528 ($0.3\sigma_{\text{pt}}$) and Fearn-Thompson checks, plus quadrature combination via `combine_sampling_uncertainty()`.
* **Classical Outlier Tests:** Cochran's variance test (`cochran_test`), Grubbs' single-outlier test (`grubbs_test`), and Rorabacher (1991) Dixon $Q_{10}$ test (`dixon_q_test` for $3 \le N \le 10$).
* **Longitudinal QC & PT Scoring:** `QualityControlLog.evaluate_westgard_rules()` ($1_{2s}$, $1_{3s}$, $2_{2s}$, $R_{4s}$, $4_{1s}$, $7_x$), `QualityControlLog.compute_cusum()`, and ISO 13528 PT scoring (`compute_pt_scores`, `evaluate_pt_table`) for $z$, $z'$, $\zeta$, and $E_n$.
