---
name: isotools-data-processing
description: >-
  Use this skill whenever processing, normalizing, or auditing Continuous-Flow Stable Isotope
  Ratio Mass Spectrometry (CF-IRMS) data files (.xls, .xlsx, .csv, .tsv, pandas.DataFrame) with
  isotools. Covers TOML LabProfile loading, all five isotope systems (d15N, d13C, d2H, d18O, d34S),
  diagnostic triage, composable pre-calibration stages (memory carryover, direct/indirect blank,
  linearity, linear/bracketing/quadratic drift), scale normalization (SinglePointOffset, TwoPointLinear,
  MultiPointLinear, WeightedLinear, YorkLinear), Kragten + Monte Carlo + Welch-Satterthwaite
  expanded uncertainty, homogeneity ANOVA, classical outlier tests, longitudinal QC (Shewhart,
  Westgard, CUSUM, Nordtest), PT scoring (z, z', zeta, En), and ISO/IEC 17025 Excel & HTML reporting.
---

# `isotools` CF-IRMS Data Processing Skill

This skill guides AI agents through processing raw mass spectrometry sequences and conducting metrological QA/QC with **isotools**, following the *FIRMS Good Practice Guide (3rd Edition, 2025)*, the *Principle of Identical Treatment* (Werner & Brand, 2001), and ISO/IEC 17025 / ISO 13528 conventions.

```mermaid
flowchart TD
    A["1. Inspect Input, LabProfile & SystemConfig"] --> B["2. Load Batch & Triage Initial Alerts"]
    B --> C["3. Register Anchors, Controls & Monitors"]
    C --> D["4. Pre-Calibration Stages<br/>(Memory -> Blank -> Linearity -> Drift)"]
    D --> E["5. Scale Normalization + Elemental %"]
    E --> F["6. Metrology & PIT Audit<br/>(Kragten, Expanded U, MC, ANOVA, PT)"]
    F --> G["7. Export Excel, HTML & QC Dashboards"]
```

For worked examples covering all five pipelines, inspect [`examples/README.md`](../../../examples/README.md) and [`docs/firms_compliance_matrix.md`](../../../docs/firms_compliance_matrix.md).

---

## Agent Decision Tables

### 1. System Configuration & Peak Number Defaults

| System Constant | Isotope / Scale | Element | Default `sample_peak_nr` | Expected Beam / Delta Columns |
| :--- | :--- | :--- | :--- | :--- |
| `NITROGEN` | $\delta^{15}\text{N}$ vs. `AIR-N2` | `N` | `2` | `Ampl 28` / `Area 28` / `d 15N/14N` (or `d15n`) |
| `CARBON_13C` | $\delta^{13}\text{C}$ vs. `VPDB` | `C` | `3` | `Ampl 44` / `Area 44` / `d 13C/12C` (or `d13c`) |
| `WATER_H` | $\delta^{2}\text{H}$ vs. `VSMOW-SLAP` | `H` | `3` | `Ampl 2` / `Area 2` / `d 2H/1H` or `d 3H2/2H2` (or `d2h`) |
| `WATER_O` | $\delta^{18}\text{O}$ vs. `VSMOW-SLAP` | `O` | `4` | `Ampl 28` / `Area 28` / `d 18O/16O` (or `d18o`) |
| `SULFUR_34S` | $\delta^{34}\text{S}$ vs. `VCDT` | `S` | `2` | `Ampl 64` / `Area 64` / `d 34S/32S` (or `d34s`) |

Override `method_precision`, `sample_peak_nr`, `blank_identifier`, `absolute_range`, or `amplitude_column` per laboratory via an external TOML `LabProfile`.

### 2. Choosing Pre-Calibration Stages

| Condition | Recommended Method | Notes |
| :--- | :--- | :--- |
| Liquid water carryover (`2H`, `18O`) or switching $\text{Ag}_2\text{S}$ sulfurs (`34S`) | `exclude_first_injections(k)` and/or `apply_memory_correction()` | Physical injection index $j$ is computed prior to exclusions. Auto-estimation requires step $\ge \max(5.0, 15 \cdot \sigma_{\text{method}})$. |
| Dedicated empty capsules/blanks present | `apply_blank_correction("Tin_Blank")` | Isolates blank rows automatically; omits argument only when `[lab].default_blank_identifier` or `[systems.<col>].blank_identifier` is set in `LabProfile`. |
| No reliable empty-capsule blank (varying-mass standards present) | `apply_indirect_blank_correction(["USGS40", "USGS41a"])` | Requires $\ge 4$ valid standard replicates, $\ge 2$ distinct certified `d_true` values, and varied peak areas (Ohlsson & Wallmark, 1999). |
| Significant delta vs. peak-area trend ($p \lt 0.05$) | `apply_linearity_correction(substance_name=...)` or explicit `slope=` | Check first with `check_linearity(...)`. |
| Smooth linear drift ($p \lt 0.05$) | `apply_drift_correction(monitor, method="linear")` | Check first with `check_drift()`. |
| Stepwise/non-monotonic drift between monitor blocks | `apply_drift_correction(monitor, method="bracketing")` | Piecewise linear interpolation across $\ge 2$ monitor blocks. |
| Parabolic / curved thermal drift ($\ge 4$ replicates, $\ge 3$ rows) | `apply_drift_correction(monitor, method="quadratic")` | Centered polynomial drift $c_1 \Delta r + c_2 \Delta r^2$. |

### 3. Choosing Calibration Strategy

| Calibration Strategy | Anchor Count ($K$) | Regression / Uncertainty Handling |
| :--- | :--- | :--- |
| `SinglePointOffset()` | $K = 1$ | Assumes unit slope $m = 1$; propagates anchor SEM + $u_{\text{true}}$. |
| `TwoPointLinear()` | $K = 2$ | Exact two-point bracketing; propagates both anchors via Kragten. |
| `MultiPointLinear()` | $K \ge 3$ | Ordinary Least Squares + Kragten propagation + $\chi^2$ lack-of-fit check in `batch.alerts`. |
| `WeightedLinear()` | $K \ge 3$ | Inverse-variance ($1/u_r^2$) WLS + Kragten propagation + $\chi^2$ lack-of-fit check. |
| `YorkLinear()` | $K \ge 2$ | York (2004) errors-in-variables jointly weighting anchor SEM ($u_r$) and certified $u_{\text{true}}$. |

---

## Step-by-Step Standard Operating Procedure

### Step 1: Load Sequence (`Batch`), Profile & Ingestion Reader

`Batch` auto-selects `IsodatReader` (`.xls`/`.xlsx`), `CsvReader` (`.csv`/`.tsv`/`.txt`), or `DataFrameReader` (`Batch.from_dataframe()`):

```python
from isotools import CARBON_13C, SULFUR_34S, WATER_O, Batch, CsvReader, LabProfile

profile = LabProfile.from_toml("examples/profiles/lih_profile.toml")

# Isodat Excel with external LabProfile
batch_o = Batch("water_run.xlsx", config=WATER_O, sheet_name="18O.wke", profile=profile)

# CSV/TSV sequence (vendor headers OR canonical columns like sample_name, d13c, area_44)
batch_c = Batch("solid_ea.csv", config=CARBON_13C)

# Custom delimiter or in-memory pandas.DataFrame
batch_tsv = Batch("run.tsv", config=SULFUR_34S, reader=CsvReader(SULFUR_34S, sep="\t"))
batch_df = Batch.from_dataframe(my_dataframe, config=CARBON_13C, profile=profile)
```

### Step 2: Inspect Initial Diagnostic Alerts & Exclude Bad Rows

Never discard rows silently; inspect `batch.alerts` and record physical reasons before calling pre-calibration fits:

```python
print(batch_o.alerts)

# Exclude confirmed failed injections (missing peak, signal drop, double drop, flyer)
batch_o.exclude_rows([16])

# Optional: exclude the first k physical injections per contiguous block in water runs
# batch_o.exclude_first_injections(2)
```

### Step 3: Register Standards (Anchors, Controls, Drift Monitors)

Core `DEFAULT_STANDARDS` contains **certified international IAEA / USGS / NIST RMs only**. Load lab-specific working standards from a `LabProfile` or pass a `list` of `ReferenceMaterial` objects to `custom_standards`:

```python
from isotools import ReferenceMaterial

custom_rm = ReferenceMaterial(
    name="Lab-Standard-A",
    d_true=-15.40,
    u_true=0.12,
    aliases=["LSA", "LabStdA"],
    target_column="d18o",
    category="working",
    matrix="water",
    scale="VSMOW-SLAP",
)

# Pass batch-local custom_standards as a list (does not mutate globals)
# batch = Batch("run.xlsx", config=WATER_O, custom_standards=[custom_rm])

batch_o.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])
batch_o.set_controls(["USGS45_O"])
batch_o.set_drift_monitors(["Buenos Aires_O"])
```

### Step 4: Evaluate & Apply Composable Pre-Calibration Stages

Regardless of call order, `Batch` re-executes stages in canonical physical sequence (**Exclusions $\rightarrow$ Memory $\rightarrow$ Blank $\rightarrow$ Linearity $\rightarrow$ Drift**):

```python
# 1. Memory carryover (optional)
# batch_o.apply_memory_correction(coefficients=None, max_injections=3)

# 2. Direct blank (resolved from profile if configured) or Indirect varying-mass blank
# batch_c.apply_blank_correction("Tin_Blank")
# batch_c.apply_indirect_blank_correction(["USGS40", "USGS41a"])

# 3. Linearity (only apply when statistically significant or externally characterized)
lin_stats = batch_c.check_linearity(substance_name="IAEA-600")
if not lin_stats.empty and lin_stats.loc["IAEA-600", "p_value"] < 0.05:
    batch_c.apply_linearity_correction(substance_name="IAEA-600")

# 4. Drift (check_drift() first; choose "linear", "bracketing", or "quadratic")
drift_stats = batch_o.check_drift()
if not drift_stats.empty and drift_stats.loc["Buenos Aires_O", "p_value"] < 0.05:
    batch_o.apply_drift_correction("Buenos Aires_O", method="linear")
```

### Step 5: Scale Normalization, Elemental `%` & Metadata Join

```python
from isotools import YorkLinear

batch_o.process(strategy=YorkLinear(), use_method_precision=False)

# For weighed solid EA runs (CARBON_13C, NITROGEN, SULFUR_34S) with 'amount' column:
# batch_c.calibrate_elemental_composition()

# Join sample metadata without affecting calibration grouping:
# batch_c.join_metadata(meta_df, on="sample_name")
```

### Step 6: Metrological Audit, Uncertainty Validation & Homogeneity/Outlier Checks

1. **Inspect Trueness, Uncertainty Budget & Alerts (including PIT Matrix Advisories):**
   ```python
   # Unrounded full precision for downstream validation
   rep_full = batch_o.get_report(round_decimals=None)
   qaqc_full = batch_o.get_qaqc(round_decimals=None)
   assert qaqc_full.empty or (qaqc_full["En_Score"] <= 1.0).all()

   # Expanded uncertainty U = coverage_factor * combined_uncertainty (Welch-Satterthwaite)
   print(rep_full[["corrected_d18o", "combined_uncertainty", "expanded_uncertainty", "coverage_factor", "eff_dof"]])
   print(batch_o.uncertainty_budget)

   # Check Scale Extrapolation, Lack-of-Fit chi2, and PIT matrix-mismatch advisories
   print(batch_o.alerts)
   ```
2. **GUM-S1 Monte Carlo Validation (Recommended for Non-Linear Blanks):**
   ```python
   from isotools import propagate_monte_carlo

   mc_df = propagate_monte_carlo(batch_o, n_trials=10_000, seed=42)
   ```
3. **Homogeneity ANOVA, Sampling Uncertainty & Classical Outlier Screening:**
   ```python
   from isotools import (
       cochran_test,
       combine_sampling_uncertainty,
       dixon_q_test,
       grubbs_test,
       test_homogeneity_anova,
   )

   hom = test_homogeneity_anova(unit_matrix, sigma_pt=0.25, criterion="iso13528")
   u_total = combine_sampling_uncertainty(rep_full["combined_uncertainty"], u_sampling=0.05, u_homogeneity=hom.u_bb)
   outlier_g = grubbs_test(replicate_values)
   ```

### Step 7: Export ISO/IEC 17025 Workbooks, HTML Dashboards & Longitudinal QC

```python
from isotools import (
    QualityControlLog,
    compute_top_down_uncertainty,
    evaluate_pt_table,
    generate_dual_isotope_html_report,
)

# Optional PT scoring from QAQC table or explicit PT table
pt_scores = evaluate_pt_table(batch_o.get_qaqc(round_decimals=None), sigma_pt=0.25)

# Multi-sheet Excel export (Results, QAQC, Uncertainty_Budget, Alerts, Replicates, Parameters, + optional Homogeneity & PT_Scores)
batch_o.save_report("Water_18O_Report.xlsx", homogeneity_result=hom, pt_scores=pt_scores)

# Standalone air-gapped HTML dashboard (auto-uses LabProfile name & logo)
batch_o.save_html_report("Water_18O_Report.html", offline=True)

# Dual-isotope HTML (computes d-excess for 2H/18O or atomic C/N when weight_pct_C & weight_pct_N exist)
generate_dual_isotope_html_report(batch_h, batch_o, "Dual_Water.html", offline=True, profile=profile)

# Longitudinal QC: Shewhart, Westgard, tabular CUSUM, & Nordtest TR 537 top-down U
qc_log = QualityControlLog("lab_qc_history.csv")
qc_log.record_batch(batch_o)
westgard_df = qc_log.evaluate_westgard_rules("USGS45_O", target_column="d18o")
cusum_df = qc_log.compute_cusum("USGS45_O", target_column="d18o")
qc_log.save_shewhart_html("USGS45_O", "Shewhart.html", offline=True)
qc_log.save_cusum_html("USGS45_O", "CUSUM.html", offline=True)
top_down_u = compute_top_down_uncertainty(qc_log, "USGS45_O", target_column="d18o")
```

---

## Common Agent Pitfalls & Guardrails

1. **`custom_standards` Must Be a `List[ReferenceMaterial]`:** Passing a `dict` instead of `[rm1, rm2]` raises `'str' object has no attribute 'matches'`. Always pass a list or `Sequence[ReferenceMaterial]`.
2. **Match `sample_peak_nr` on Synthetic/Custom DataFrames:** When creating DataFrames with a `peak_nr` column, set `peak_nr` to the active `config.sample_peak_nr` (`2` for `NITROGEN`/`SULFUR_34S`, `3` for `CARBON_13C`/`WATER_H`, `4` for `WATER_O`) or omit `peak_nr` cleanly in `DataFrameReader`/`CsvReader`.
3. **Always Use Unrounded Data Downstream:** Use `batch.get_report(round_decimals=None)` and `batch.get_qaqc(round_decimals=None)` before computing $d\text{-excess}$, `C/N`, PT scores, or Monte Carlo comparisons. To obtain the compact `v0.1.0` column list without `expanded_uncertainty`, pass `include_expanded=False`.
4. **Never Blindly Correct Non-Significant Trends:** Inspect `check_drift()` and `check_linearity()` $p$-values and $R^2$ first; fitting noise degrades precision and inflates `uncertainty_budget`.
5. **Non-Destructive Data Integrity:** Never edit `batch.replicates` raw columns directly; route all changes through `exclude_rows()`, `add_stage()`, or `Batch` correction methods.
6. **Avoid `v0.x` Deprecated Shims in New Code:** Prefer explicit TOML `LabProfile` configs and `from isotools import IsodatReader` over `isotools.utils.readers` or implicit `'bco cap'` blank defaults.
7. **KaTeX / GFM Math Hygiene in Agent Reports:** Place display `$$` blocks on dedicated lines with blank lines above and below, use `\text{...}` instead of `\mathrm{...}` for `\text{‰}`, use `\lt`/`\gt` inside math, and avoid `\bar{\delta}_` inline collisions (`\bar\delta_` instead).
