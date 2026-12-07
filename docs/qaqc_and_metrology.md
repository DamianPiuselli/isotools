# QA/QC, Homogeneity, Outlier Tests & Proficiency Testing

Alongside per-batch calibration and Kragten/Monte Carlo uncertainty budgets, **isotools** implements the FIRMS Good Practice Guide (3rd Edition, 2025), ISO 13528:2022, ISO Guide 35, and Nordtest TR 537 metrological suite across `isotools.metrology` and `isotools.qaqc_log`.

---

## 1. Longitudinal Quality Control (`QualityControlLog`)

`QualityControlLog` records calibrated control-standard metrics across analytical batches into an append-safe CSV (`record_batch()`) and evaluates chronological stability with **Shewhart**, **Westgard**, **CUSUM**, and **Nordtest top-down** methods.

### Westgard / Nelson Multi-Rule Evaluation (`evaluate_westgard_rules`)

Standardized control residuals $z_i = (y_i - \mu) / \sigma$ are evaluated sequentially against six classical multi-rules:

| Rule | Criterion | Status | Physical Meaning |
| :--- | :--- | :--- | :--- |
| `1_2s` | $\|z_i\| \gt 2$ | `WARNING` | Single warning exceedance |
| `1_3s` | $\|z_i\| \gt 3$ | `REJECT` | Severe random error / outlier |
| `2_2s` | 2 consecutive points $\gt +2$ or $\lt -2$ | `REJECT` | Systematic shift |
| `R_4s` | $z_i \cdot z_{i-1} \lt 0$ and $\|z_i - z_{i-1}\| \gt 4$ | `REJECT` | Excessive run-to-run dispersion |
| `4_1s` | 4 consecutive points $\gt +1$ or $\lt -1$ | `REJECT` | Persistent moderate bias shift |
| `7_x` | 7 consecutive points on same side of mean | `REJECT` | Sustained baseline drift / offset |

```python
from isotools import QualityControlLog

qc_log = QualityControlLog("lab_qc_log.csv")
westgard_df = qc_log.evaluate_westgard_rules("IAEA-600", target_column="d15n")
print(westgard_df[["acquisition_date", "z_score", "rules_triggered", "status"]])
```

### Tabular Standardized CUSUM (`compute_cusum`, `plot_cusum`, `save_cusum_html`)

Cumulative Sum charts detect small, persistent shifts ($\sim 0.5\text{--}1.5\sigma$) faster than Shewhart $\pm 3s$ limits:

$$
C_i^+ = \max(0,\, C_{i-1}^+ + z_i - k_{\text{slack}}), \qquad C_i^- = \min(0,\, C_{i-1}^- + z_i + k_{\text{slack}})
$$

Rows with $C_i^+ \gt h$ or $C_i^- \lt -h$ (defaults $k_{\text{slack}} = 0.5$, $h = 5.0$) are marked `out_of_control = True`:

```python
cusum_df = qc_log.compute_cusum("IAEA-600", target_column="d15n", k_slack=0.5, h_limit=5.0)
qc_log.plot_cusum("IAEA-600", target_column="d15n")
qc_log.save_cusum_html("IAEA-600", "IAEA600_CUSUM.html", target_column="d15n", offline=True)
```

### Nordtest TR 537 Top-Down Uncertainty (`compute_top_down_uncertainty`)

Combines empirical within-laboratory reproducibility ($u_{R_w}$) and method/laboratory bias ($u_{\text{bias}}$) from historical QC records of a control standard with certified $1\sigma$ uncertainty $u_{C_{\text{ref}}}$:

$$
u_{R_w} = s(\text{measured}), \qquad u_{\text{bias}} = \sqrt{\bar b^2 + \frac{s_b^2}{n} + u_{C_{\text{ref}}}^2}
$$

$$
u_c = \sqrt{u_{R_w}^2 + u_{\text{bias}}^2}, \qquad U = k \cdot u_c
$$

```python
from isotools import compute_top_down_uncertainty

top_down = compute_top_down_uncertainty(qc_log, "IAEA-600", target_column="d15n", k=2.0)
print(top_down.u_combined, top_down.expanded_uncertainty)
```

---

## 2. Homogeneity ANOVA & Sampling Uncertainty

For reference material characterization, proficiency testing items, or bulk sample heterogeneity checks across $m \ge 2$ units with $n_i \ge 2$ replicates ($N = \sum n_i$ and effective replicate count $n_0 = \frac{1}{m-1}\left(N - \frac{\sum n_i^2}{N}\right)$), `test_homogeneity_anova()` computes one-way random-effects ANOVA per ISO 13528:2022 Annex B and ISO Guide 35:

$$
s_w = \sqrt{MS_{\text{within}}}, \qquad s_{\text{bb}} = \sqrt{\max\!\left(0, \frac{MS_{\text{between}} - MS_{\text{within}}}{n_0}\right)}
$$

$$
u_{\text{bb}}^* = \sqrt{\frac{MS_{\text{within}}}{n_0}} \cdot \left(\frac{2}{\nu_{\text{within}}}\right)^{1/4}, \qquad u_{\text{bb}} = \max(s_{\text{bb}}, u_{\text{bb}}^*)
$$

When proficiency standard deviation `sigma_pt` is provided, `criterion="iso13528"` checks $s_{\text{bb}} \le 0.3\sigma_{\text{pt}}$, while `criterion="fearn_thompson"` evaluates the Fearn & Thompson (2001) critical bound $\sqrt{F_1 (0.3\sigma_{\text{pt}})^2 + F_2 MS_{\text{within}}}$.

Combine analytical uncertainty ($u_{\text{analytical}}$), sampling uncertainty ($u_{\text{sampling}}$), and between-unit homogeneity uncertainty ($u_{\text{bb}}$) in quadrature with `combine_sampling_uncertainty()`:

```python
from isotools import combine_sampling_uncertainty, test_homogeneity_anova

hom = test_homogeneity_anova(bottle_matrix, sigma_pt=0.20, criterion="iso13528")
u_total = combine_sampling_uncertainty(
    batch.get_report(round_decimals=None)["combined_uncertainty"],
    u_sampling=0.08,
    u_homogeneity=hom.u_bb,
)
```

---

## 3. Classical Outlier Hypothesis Tests

While routine CF-IRMS duplicates/triplicates rely on external method repeatability ($\sigma_{\text{method}}$) in `Batch.detect_outliers()`, larger characterization datasets ($n \ge 3$) or multi-unit variance studies can apply classical tests from `isotools`:

- **`cochran_test(groups, alpha=0.05)`:** Cochran's $C = s_{\max}^2 / \sum s_i^2$ one-sided variance outlier test across $p \ge 2$ groups with equal $n \ge 2$ replicates.
- **`grubbs_test(values, alpha=0.05, two_sided=True)`:** Grubbs' $G = \max_i |x_i - \bar x| / s$ single-outlier test ($N \ge 3$) with exact Student-$t$ critical thresholds.
- **`dixon_q_test(values, alpha=0.05)`:** Two-sided Dixon's $Q_{10}$ gap-to-range test for small samples ($3 \le N \le 10$) using Rorabacher (1991) critical tables ($\alpha \in \{0.10, 0.05, 0.01\}$).

---

## 4. ISO 13528 Proficiency Testing (PT) Scoring

`compute_pt_scores()` and `evaluate_pt_table()` evaluate laboratory measurements ($x_{\text{lab}}, u_{\text{lab}}$) against assigned PT values ($x_{\text{pt}}, u_{\text{pt}}, \sigma_{\text{pt}}$):

$$
z = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sigma_{\text{pt}}}, \qquad z' = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sqrt{\sigma_{\text{pt}}^2 + u_{\text{pt}}^2}}
$$

$$
\zeta = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sqrt{u_{\text{lab}}^2 + u_{\text{pt}}^2}}, \qquad E_n = \frac{x_{\text{lab}} - x_{\text{pt}}}{\sqrt{(k_{\text{lab}} u_{\text{lab}})^2 + (k_{\text{pt}} u_{\text{pt}})^2}}
$$

Performance classifications follow ISO 13528:2022 (`|score| <= 2.0` $\rightarrow$ `satisfactory`, `2.0 < |score| < 3.0` $\rightarrow$ `questionable`, `|score| >= 3.0` $\rightarrow$ `unsatisfactory`; and `|E_n| <= 1.0` $\rightarrow$ `satisfactory` else `unsatisfactory`).

Both `HomogeneityResult` and PT score tables can be embedded directly as `Homogeneity` and `PT_Scores` worksheets in Excel reports:

```python
from isotools import evaluate_pt_table

pt_scores = evaluate_pt_table(batch.get_qaqc(round_decimals=None), sigma_pt=0.20)
batch.save_report("QAQC_Audit.xlsx", homogeneity_result=hom, pt_scores=pt_scores)
```
