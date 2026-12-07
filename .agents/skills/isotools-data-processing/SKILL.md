---
name: isotools-data-processing
description: >-
  Use this skill whenever processing, normalizing, or performing QA/QC diagnostics on
  Continuous-Flow Stable Isotope Ratio Mass Spectrometry (CF-IRMS) data files (Isodat Excel .xls/.xlsx).
  Provides the standard 7-step operating procedure for loading raw sequences, evaluating memory, blank,
  linearity, and drift corrections, calibrating isotope scales (SinglePointOffset, TwoPointLinear, MultiPointLinear),
  triaging outliers, joining metadata, and exporting ISO 17025 Excel and interactive HTML reports.
---

# `isotools` CF-IRMS Data Processing Skill

This skill guides AI agents through processing raw mass spectrometry sequences with **isotools** according to the *Principle of Identical Treatment* (Werner & Brand, 2001) and ISO/IEC 17025 metrology standards.

```mermaid
flowchart TD
    A["1. Inspect Raw Data & Choose SystemConfig"] --> B["2. Instantiate Batch & Inspect Initial Alerts"]
    B --> C["3. Register Anchors, Controls & Drift Monitors"]
    C --> D["4. Evaluate & Apply Pre-Calibration Corrections"]
    D --> E["5. Calibrate via batch.process()"]
    E --> F["6. Audit QA/QC En_Scores, Extrapolations & Uncertainty Budget"]
    F --> G["7. Export Excel, HTML & Shewhart QC Reports"]
```

---

## Step-by-Step Standard Operating Procedure

### Step 1: Inspect Raw File & Select `SystemConfig`
Before loading the data into Python, examine the raw Excel file (`.xls` or `.xlsx`) to determine sheet names, column headers, and isotope system:

- **Nitrogen ($\delta^{15}\text{N}$):** `from isotools import NITROGEN`. Expects `Ampl 28` / `Area 28` and `d 15N/14N`.
- **Water Hydrogen ($\delta^{2}\text{H}$):** `from isotools import WATER_H`. Expects `Ampl 2` / `Area 2` and `d 2H/1H`.
- **Water Oxygen ($\delta^{18}\text{O}$):** `from isotools import WATER_O`. Expects `Ampl 28` / `Area 28` and `d 18O/16O`.
- **Carbon ($\delta^{13}\text{C}$):** `from isotools import CARBON_13C`. Expects `Ampl 44` / `Area 44` and `d 13C/12C`.
- **Sulfur ($\delta^{34}\text{S}$):** `from isotools import SULFUR_34S`. Expects `Ampl 64` / `Area 64` and `d 34S/32S` (vs. VCDT).

If a laboratory uses a TOML profile, custom `.csv`/`.tsv`, or an in-memory `DataFrame`:

```python
from isotools import WATER_O, Batch, LabProfile

profile = LabProfile.from_toml("examples/profiles/lih_profile.toml")
batch = Batch("my_sequence.xlsx", config=WATER_O, sheet_name="18O.wke", profile=profile)
# Or CSV / DataFrame ingestion:
# batch = Batch("my_sequence.csv", config=NITROGEN, profile=profile)
# batch = Batch.from_dataframe(df, config=SULFUR_34S, profile=profile)
```

---

### Step 2: Diagnostic Triage & Row Exclusions
`Batch` automatically validates headers and runs initial diagnostic checks upon loading:

```python
# Inspect all automated diagnostic flags
print(batch.alerts)
```

#### Diagnostic Evaluation Rules:
1. **Missing Sample Peaks:** Rows missing from the expected sequence indicate an autosampler drop failure.
2. **Double Drops / Abnormal Response:** In weighed runs, response factor $\gt 1.5\times$ run median indicates a double drop or weighing error. In unweighed runs (liquid water), peak area $\lt 0.5\times$ or $\gt 1.5\times$ run median indicates injection anomalies.
3. **Severe Signal Amplitude Drops:** Amplitudes < 50% of run median frequently indicate partial blockages or leaks.
4. **Replicate Flyers ($n \ge 3$):** Sample standard deviations $\gt 3 \times \sigma_{\text{method}}$ pinpoint specific flyer rows compared to the group median.

#### Applying Exclusions:
Never exclude data silently. Document the specific row number and physical reason:

```python
# Exclude specific corrupted rows
batch.exclude_rows([16, 22])

# For liquid water sequences, eliminate early carryover injections per vial
batch.exclude_first_injections(2)
```

---

### Step 3: Register Standards (Anchors, Controls, Monitors)
Standards must be registered using names or aliases found in `isotools.standards` (or custom `ReferenceMaterial` objects):

```python
# Anchors: Used to fit the calibration curve
batch.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])

# Controls: Used to check accuracy (trueness En score)
batch.set_controls(["USGS45_O", "USGS47_O"])

# Drift Monitors: Interspersed standard used to monitor instrumental drift
batch.set_drift_monitors(["Buenos Aires_O"])
```

If using a custom laboratory standard:
```python
from isotools import ReferenceMaterial, register_standard

lab_std = ReferenceMaterial(
    name="Lab-Water-1",
    d_true=-15.40,
    u_true=0.15,
    aliases=["lw1", "inhouse_1"],
    target_column="d18o",
)
register_standard(lab_std)
batch.set_anchors(["Lab-Water-1", "VSMOW2_O", "SLAP2_O"])

# Or pass project-specific standards locally without mutating DEFAULT_STANDARDS:
# batch = Batch("my_sequence.xlsx", config=WATER_O, custom_standards=[lab_std])
```

---

### Step 4: Evaluate & Apply Pre-Calibration Corrections
The CF-IRMS canonical order of operations (**Memory $\rightarrow$ Blank $\rightarrow$ Linearity $\rightarrow$ Drift**) is automatically enforced by `isotools`.

1. **Memory Carryover Correction (Gröning 2011):**
   ```python
   # Auto-estimate carryover coefficients or supply manual array
   batch.apply_memory_correction(coefficients=None, max_injections=3)
   ```
2. **Blank Correction (Direct or Varying-Mass Indirect):**
   ```python
   # Direct empty capsules (uses LabProfile blank_identifier if omitted)
   batch.apply_blank_correction(blank_identifier="Tin_Blank")
   # Or indirect varying-mass blank (Ohlsson & Wallmark):
   # batch.apply_indirect_blank_correction(["USGS40", "USGS41a"])
   ```
3. **Linearity Dependence (Area / Amplitude):**
   ```python
   lin_stats = batch.check_linearity(substance_name="USGS35")
   print(lin_stats)
   # Only apply if slope is statistically significant (e.g. p < 0.05) or known from characterization
   if not lin_stats.empty and lin_stats.loc["USGS35", "p_value"] < 0.05:
       batch.apply_linearity_correction(substance_name="USGS35")
   ```
4. **Temporal Instrumental Drift (Linear, Bracketing, or Quadratic):**
   ```python
   drift_stats = batch.check_drift()
   print(drift_stats)
   # Supports method="linear" | "bracketing" | "quadratic"
   if not drift_stats.empty and drift_stats.loc["Buenos Aires_O", "p_value"] < 0.05:
       batch.apply_drift_correction("Buenos Aires_O", method="linear")
   ```

---

### Step 5: Normalize Scales & Calibrate Elemental Composition
Choose the appropriate calibration model:
- `SinglePointOffset()`: 1 anchor ($K = 1$). Assumes unit slope $m = 1$.
- `TwoPointLinear()`: 2 anchors ($K = 2$). Classic IAEA/IUPAC linear bracketing.
- `MultiPointLinear()`: 3 or more anchors ($K \ge 3$). OLS with Kragten propagation and $\chi^2$ lack-of-fit diagnostics in `batch.alerts`.
- `WeightedLinear()`: 3 or more anchors ($K \ge 3$) weighted by inverse anchor measurement variance ($1/u_r^2$).
- `YorkLinear()`: Errors-in-variables regression (York 2004) jointly accounting for both $u_r$ and certified $u_{\text{true}}$.

```python
from isotools import MultiPointLinear

# Execute calibration and uncertainty propagation
batch.process(strategy=MultiPointLinear(), use_method_precision=False)

# For solid EA-IRMS runs with sample weights (Amount)
# batch.calibrate_elemental_composition()

# Optional: Join field/sample metadata
# batch.join_metadata(metadata_dataframe, on="sample_name")
```

---

### Step 6: Metrological Verification & Audit
Always inspect the processed batch quality before exporting results:

```python
# 1. Trueness verification on Control standards (En <= 1.0)
print(batch.qaqc)
assert (batch.qaqc["En_Score"] <= 1.0).all(), "Quality control standard failed En <= 1.0!"

# 2. Check for post-normalization Scale Extrapolation alerts
extrap_alerts = batch.alerts[batch.alerts["reason"].str.contains("Scale Extrapolation")]
if not extrap_alerts.empty:
    print("Warning: Samples extrapolate beyond anchor calibration span:\n", extrap_alerts)

# 3. Uncertainty budget decomposition & optional GUM-S1 Monte Carlo check
print(batch.uncertainty_budget)
# batch.report includes combined_uncertainty (1-sigma) + expanded_uncertainty (U = k * u_c)
# from isotools import propagate_monte_carlo
# mc_df = propagate_monte_carlo(batch, n_trials=10_000, seed=42)
```

---

### Step 7: Export Client & Audit Reports
Export auditable Excel spreadsheets and interactive HTML dashboards:

```python
# Multi-sheet Excel export (Results, QAQC, Uncertainty_Budget, Alerts, Replicates, Parameters)
# Full floating-point precision by default (round_decimals=None)
batch.save_report("Analysis_Results.xlsx")

# Standalone interactive Plotly HTML report
# Use offline=True for air-gapped lab workstations without internet access
batch.save_html_report("Analysis_Report.html", offline=True, lab_name=None, logo_path=None)

# For dual-isotope runs (e.g. 2H and 18O or 13C and 15N)
from isotools import generate_dual_isotope_html_report

generate_dual_isotope_html_report(
    batch_h,
    batch_o,
    "Dual_Isotope_Report.html",
    title="Hydrology Dual Isotope Analysis",
    offline=True,
)

# For long-term lab QA/QC tracking (Shewhart, Westgard, CUSUM, Nordtest, & PT)
from isotools import QualityControlLog, compute_top_down_uncertainty, evaluate_pt_table

qc_log = QualityControlLog("lab_qc_history.csv")
qc_log.record_batch(batch)  # skips duplicate sequence/date/standard rows by default
qc_log.save_shewhart_html("USGS35", "USGS35_Shewhart.html", offline=True)
qc_log.save_cusum_html("USGS35", "USGS35_CUSUM.html", offline=True)
westgard = qc_log.evaluate_westgard_rules("USGS35")
nordtest_u = compute_top_down_uncertainty(qc_log, "USGS35")
pt_scores = evaluate_pt_table(batch.get_qaqc(round_decimals=None), sigma_pt=0.25)
```

---

## Agent Guardrails & Best Practices

1. **Non-Destructive Integrity:** Never mutate raw columns in `batch.data_view` or `batch.replicates`. All corrections must proceed through standard `Batch` methods (`apply_blank_correction`, `apply_drift_correction`, etc.).
2. **Never Blindly Apply Corrections:** Always check `check_drift()` and `check_linearity()` before applying drift or linearity corrections. If $p \ge 0.05$ or $R^2 \approx 0$, applying a correction injects artificial noise rather than removing a physical trend.
3. **Use Unrounded Data for Downstream Math:** When computing custom metrics or passing data to external scientific libraries, use `batch.get_report(round_decimals=None)` and `batch.get_qaqc(round_decimals=None)` to avoid cumulative rounding errors.
4. **Mathematical Formatting in Summaries:** Place display math `$$` on dedicated lines with blank lines above and below, use `\text{...}` instead of `\mathrm{...}` for non-ASCII units (`\text{‰}`), avoid `\%`/`\,`/`}_` italic collisions inside inline math, avoid `-` or `/` touching `$`, and use `\lt`/`\gt` for inequalities.
