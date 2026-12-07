# Concepts and Workflow

**isotools** is built around the concept of a **Batch**, which encapsulates all the data, quality control diagnostics, and mathematical corrections for a single analytical sequence. This approach replaces error-prone spreadsheet manipulation with a reproducible, auditable object-oriented lifecycle.

## The Canonical CF-IRMS Order of Operations

In Continuous-Flow Isotope Ratio Mass Spectrometry (CF-IRMS), following the *FIRMS Good Practice Guide for Isotope Ratio Mass Spectrometry* (Carter & Barwick) and the *Principle of Identical Treatment* (Werner & Brand, 2001), raw measured isotope delta values ($\delta_{\text{raw}}$) must be corrected in a strict physical sequence before scale normalization:

### Stage 0 — Row Exclusions & Injection Filtering (`exclude_rows`, `exclude_first_injections`)

*   Failed injections (missing sample peaks, double drops, severe amplitude anomalies, or integration outliers) are flagged and excluded first so they never bias blank averages, linearity slopes, drift slopes, or calibration fits.
*   In liquid water isotope analysis (TC/EA, equilibration, or laser spectroscopy), `batch.exclude_first_injections(n_skip)` automatically excludes the first $k$ injections of every contiguous vial block to eliminate early carryover-affected injections.

### Stage 0b — Sample-to-Sample Memory Correction (`apply_memory_correction`)

*   Compensates for instrumental memory (carryover) between consecutive vials $i-1$ and $i$ following Gröning (2011) and van Geldern & Barth (2012). For injection $j$ within a new vial block:

$$
\delta_{\text{mem,corr}, i, j} = \delta_{\text{raw}, i, j} + \frac{m_j}{1 - m_j} \times \left(\delta_{\text{raw}, i, j} - \bar{\delta}_{\text{final}, i-1}\right)
$$

*   Memory coefficients ($m_j$) can be supplied manually or estimated automatically (`coefficients=None`) from large step transitions between standards in the sequence.
*   **Physical Sequence Tracking:** Injection indexing $j$ within each vial block is determined strictly across the physical sequence order prior to exclusion filtering. If an operator excludes an earlier injection (e.g., injection 1 was flagged for air leakage), subsequent injections retain their true physical carryover index (e.g., injection 2 remains indexed as $j=1$ with coefficient $m_1$) rather than artificially shifting coefficients onto later, stable injections.

### Stage 1 — Blank Correction (`apply_blank_correction`, `apply_indirect_blank_correction`)

*   **Direct Empty-Capsule Blank (`BlankStage`):** Subtracts the mass-balance contribution of background or container blanks (e.g., tin capsules or filters) from both peak area and delta values:

$$
A_{\text{net}} = A_{\text{raw}} - \bar{A}_{\text{blk}}, \quad \delta_{\text{blank,corr}} = \frac{A_{\text{raw}} \times \delta_{\text{in}} - \bar{A}_{\text{blk}} \times \bar{\delta}_{\text{blk}}}{A_{\text{net}}}
$$

*   **Indirect Varying-Mass Blank (`IndirectBlankStage`):** When empty capsules fall below quantification limits or exhibit different combustion kinetics, `batch.apply_indirect_blank_correction(standards)` estimates $A_{\text{blk}}$ and $\delta_{\text{blk}}$ via Ohlsson & Wallmark (1999) regression on reference materials run across varying peak areas.
*   Applied before linearity because background contamination disproportionately shifts smaller peaks and would otherwise masquerade as an artificial linearity effect.
*   **Blank-Row Isolation:** Direct blank rows matching the active blank identifier are protected from self-subtraction where evaluating net area on the blank itself would produce a zero denominator:

$$
A_{\text{net}} = A_{\text{raw}} - \bar{A}_{\text{blk}} = 0 \implies \frac{0}{0} = \text{NaN}
$$

Furthermore, blank rows are automatically isolated so they do not contaminate the unknown sample results summary, client reports, or downstream `linearity_area_ref` calculations.

### Stage 2 — Linearity Correction (`apply_linearity_correction`)

*   Corrects for ion-source and amplifier size dependence (shifts in $\delta$ as a function of peak area or amplitude $A$) relative to a reference area $A_{\text{ref}}$:

$$
\delta_{\text{lin,corr}} = \delta_{\text{in}} - m_{\text{lin}} \times (A - A_{\text{ref}})
$$

*   The slope $m_{\text{lin}}$ can be inferred automatically from variable-mass standards within the run or transferred directly from a characterization sequence.

### Stage 3 — Drift Correction (`apply_drift_correction`)

*   Compensates for temporal instrumental drift across injection `row` using periodically interspersed drift monitor standards across three selectable methods (`method="linear" | "bracketing" | "quadratic"`):
    -   `"linear"` (`DriftStage`): linear OLS trend $\delta_{\text{in}} - m_{\text{drift}} \times \text{row}$.
    -   `"bracketing"` (`BracketingDriftStage`): piecewise linear interpolation between contiguous monitor blocks.
    -   `"quadratic"` (`QuadraticDriftStage`): centered quadratic polynomial drift $c_1 \Delta r + c_2 \Delta r^2$.

### Stage 4 — Scale Normalization & Elemental Composition (`process`, `calibrate_elemental_composition`)

*   Fits the chosen calibration strategy (`SinglePointOffset`, `TwoPointLinear`, `MultiPointLinear`, `WeightedLinear`, or `YorkLinear`) to the cleaned `working_value` of the registered **Anchor** standards, normalizes all replicates to the international scale (`VSMOW-SLAP`, `VPDB`, `AIR-N2`, `VCDT`), and propagates full-pipeline $1\sigma$ combined uncertainty (`combined_uncertainty`) via **Kragten propagation** alongside Welch-Satterthwaite expanded uncertainty (`expanded_uncertainty`, `coverage_factor`, `eff_dof`).
*   For weighed solid EA-IRMS runs (`CARBON_13C`, `NITROGEN`, `SULFUR_34S`), `batch.calibrate_elemental_composition()` uses peak areas and sample weights (`Amount`) against standards with known elemental mass fractions (`mass_fraction`) to compute %C (`weight_pct_C`, $w_{\text{C}}$), %N (`weight_pct_N`, $w_{\text{N}}$), and %S (`weight_pct_S`). When combined in `generate_dual_isotope_html_report()`, mass and molar atomic C/N ratios are automatically calculated:

$$
\text{C/N}_{\text{atomic}} = \frac{w_{\text{C}}}{w_{\text{N}}} \times \frac{14.0067}{12.011}
$$

### Deterministic Composable Execution

`Batch` manages Stages 0–3 declaratively via composable `CorrectionStage` instances (`isotools/pipeline/`) executed in canonical physical order by `Batch._recompute_working_values()`. Even if you register `drift`, `linearity`, `blank`, `memory`, or `exclude_rows` out of order—or update a stage—`isotools` automatically recomputes the entire chain in the canonical **Exclusions $\rightarrow$ Memory $\rightarrow$ Blank $\rightarrow$ Linearity $\rightarrow$ Drift** order without ever double-correcting earlier stages.

## QA/QC Diagnostics & Outlier Detection Suite

Automated outlier detection is critical for defending data integrity under ISO/IEC 17025. In `isotools`, `batch.detect_outliers()` runs automatically upon batch instantiation and is refreshed after `_recompute_working_values()` and `process()`. All detected anomalies are logged to `batch.alerts` without modifying raw data.

The diagnostic engine evaluates six distinct failure modes:

1.  **Missing Sample Peak / Autosampler Drop Failure:** When an autosampler misfires or a capsule fails to drop into the combustion tube, the expected peak row is absent from the filtered dataset. `isotools` tracks row sequences through the ingestion reader and flags missing rows alongside the preceding sample identifier.
2.  **Double Drop & Abnormal Response Factor Checks:**
    -   *Weighed runs (Amount present):* Evaluates the response factor $R = \text{Area} / \text{Amount}$. If $R \gt 1.5 \times \text{median}(R)$ and immediately follows a missing peak row, it is flagged as a `Double Drop Suspected`. If not preceded by a missing peak, it is flagged as an `Abnormal Area/Amount Ratio`.
    -   *Unweighed runs (Amount absent, e.g. liquid water):* In unweighed sequences, peak area reflects nominal injection volume. Injections with peak area $\lt 0.5 \times \text{median}(\text{Area})$ or $\gt 1.5 \times \text{median}(\text{Area})$ are flagged as `Abnormal Peak Area` (suspected double injection or syringe partial-clog).
3.  **Range & Anchor Scale Extrapolation Checks:**
    -   *Absolute Range Check:* Replicates outside the physically expected natural abundance span configured in `SystemConfig.absolute_range` are flagged.
    -   *Scale Extrapolation Alert:* Following normalization (`process()`), any sample or control whose mean calibrated delta lies outside the anchor calibration span $[\min(\delta), \max(\delta)]$ is flagged with a `Scale Extrapolation` warning.
4.  **Small $N$ Replicate Repeatability & Flyer Pinpointing:** Samples exhibiting standard deviation $\text{SD} \gt 3 \times \sigma_{\text{method}}$ are flagged for operator review.
5.  **Signal Amplitude Outliers:** Replicates whose major beam amplitude falls below 50% or exceeds 200% of the sequence median are flagged (`Amplitude Anomaly`).
6.  **Single-Replicate Fallback Notice:** Samples with only one valid replicate ($n = 1$) cannot compute empirical SEM; `isotools` automatically assigns the instrument method precision ($\sigma_{\text{method}}$) and logs an informative notice.
7.  **Principle of Identical Treatment (PIT) Matrix Check:** Following `process()`, `check_pit_matrix_alerts()` flags chemical-form/matrix heterogeneity mismatches across calibration anchors or between organic/inorganic standards when `matrix` metadata is present on `ReferenceMaterial`.

### Why Classical Outlier Tests Fail for Routine CF-IRMS ($n = 2\text{–}4$)
Classical parametric outlier tests such as **Grubbs' test** or **Dixon's Q-test** estimate sample variance purely from the internal replicate spread ($s$) of a single sample group. In routine CF-IRMS analysis, samples are typically measured in duplicates or triplicates ($n = 2\text{–}4$). At $n = 3$ ($\text{df} = 1$), a single anomalous injection inflates the group standard deviation $s$ so severely that the test statistic $|x_i - \bar{x}| / s$ is mathematically bounded ($\le 1.155$), giving Grubbs' test near-zero statistical power unless the outlier is dozens of standard deviations away.

Instead, `isotools` uses the known long-term **instrumental method repeatability** ($\sigma_{\text{method}}$, configured in `SystemConfig.method_precision`) as an external reference scale:
-   When a sample group standard deviation exceeds $3 \times \sigma_{\text{method}}$ with $n \ge 3$, `detect_outliers()` compares each replicate against the **group median** (which is robust against a single flyer for $n \ge 3$) and pinpoints suspected flyer rows directly in the alert reason (`Suspected flyer: Row X`).
-   When $n = 2$, the median equals the mean, making it mathematically impossible to distinguish which of the two replicates is the flyer from $\delta$ values alone; `isotools` flags both rows for operator review alongside amplitude and area/weight response diagnostics.

### Normalized Error ($E_n$) Trueness Scores
In `batch.qaqc`, control standards are evaluated using the ISO/IEC 17025 proficiency testing $E_n$ score (at $k = 2$, ~95% confidence):

$$
E_n = \frac{|\delta_{\text{measured}} - \delta_{\text{true}}|}{2 \times \sqrt{u_{\text{combined}}^2 + u_{\text{true}}^2}}
$$

A control standard passes trueness verification (`Within_Unc == True`) when $E_n \le 1.0$.

## External Sample Metadata Integration (`join_metadata`)

Analytical batches often require correlation with field metadata (sampling dates, GPS coordinates, soil horizons, catchment IDs). Rather than merging spreadsheets manually after export, `batch.join_metadata()` incorporates external metadata directly into the batch lifecycle:

```python
import pandas as pd

meta_df = pd.DataFrame(
    {
        "sample_name": ["Sample_01", "Sample_02"],
        "Site": ["Patagonia", "Pampa"],
        "Depth_cm": [15, 30],
    }
)

batch.join_metadata(meta_df, on="sample_name")
```

The metadata columns are automatically attached to `batch.replicates`, `batch.summary`, `batch.report`, exported Excel workbooks, and HTML reports without interfering with internal calibration grouping or anchor matching.

## Long-Term Laboratory QA/QC Tracking (`QualityControlLog`)

To monitor analytical stability across weeks, months, or years, `isotools` provides `QualityControlLog` with Shewhart charts, Westgard/Nelson multi-rules (`evaluate_westgard_rules`), tabular CUSUM (`compute_cusum`, `plot_cusum`, `save_cusum_html`), and Nordtest TR 537 top-down uncertainty estimation (`compute_top_down_uncertainty`) — see [QA/QC, Homogeneity & Metrology](qaqc_and_metrology.md):

```python
from isotools import QualityControlLog

qc_log = QualityControlLog("lab_qaqc_history.csv")
qc_log.record_batch(batch)

# Plot a Matplotlib Shewhart control chart (with +/- 2s warning and +/- 3s action limits)
qc_log.plot_shewhart("USGS35")

# Export a standalone interactive Plotly Shewhart HTML dashboard
qc_log.save_shewhart_html("USGS35", "USGS35_Shewhart_Chart.html")
```

## Reporting & Traceability

Once `.process()` has been executed:
-   `batch.report`: Returns a clean summary DataFrame with normalized $\delta$ values, 1$\sigma$ `combined_uncertainty`, Welch-Satterthwaite `expanded_uncertainty`, `coverage_factor`, `eff_dof`, replicate `count`, and elemental weight percents (`weight_pct_C`, `weight_pct_N`, `weight_pct_S`, if calibrated), rounded to 2 decimal places.
-   `batch.get_report(round_decimals=None, include_expanded=True)`: Returns unrounded floating-point data for custom downstream calculations (or pass `include_expanded=False` for the compact `v0.1.0` column set).
-   `batch.qaqc`: Returns a trueness verification table comparing calibrated **Control** standards against their certified values (`True_Value`, `u_True`, `Bias`, `En_Score`, `Within_Unc`). Call `batch.get_qaqc(round_decimals=None)` for full floating-point precision.
-   `batch.uncertainty_budget`: Returns the variance percentage breakdown (`pct_measurement`, `pct_anchors`, `pct_blank`, `pct_linearity`, `pct_drift`) for every group.
-   `batch.save_report("report.xlsx", round_decimals=None, homogeneity_result=None, pt_scores=None)`: Exports full-precision `Results`, `QAQC` (when control standards are registered), `Uncertainty_Budget`, `Alerts`, `Replicates`, and `Parameters` sheets (plus optional `Homogeneity` and `PT_Scores` worksheets) to an Excel workbook. Pass `round_decimals=2` to round results at export time.
-   `batch.save_html_report("report.html", offline=False, lab_name=None, logo_path=None)`: Generates a standalone, interactive ISO 17025 HTML report containing the processing lineage audit, diagnostic alert logs, interactive Plotly graphs, uncertainty budget table, and sortable tables. Set `offline=True` to embed the Plotly JavaScript library directly into the file for air-gapped laboratory workstations without internet access, and optionally supply `lab_name` / `logo_path` or a `LabProfile`.
-   `generate_dual_isotope_html_report(batch1, batch2, "dual_report.html", offline=False, lab_name=None, logo_path=None, profile=None)`: Combines two processed batches (e.g., $\delta^{2}\text{H}$ and $\delta^{18}\text{O}$ in water with $d\text{-excess}$ and GMWL/LMWL fits, or $\delta^{13}\text{C}$ and $\delta^{15}\text{N}$ with $\text{C/N}_{\text{atomic}}$ ratios) into a unified HTML dashboard.
