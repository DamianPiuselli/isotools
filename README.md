[![Tests](https://github.com/DamianPiuselli/isotools/actions/workflows/main.yml/badge.svg)](https://github.com/DamianPiuselli/isotools/actions/workflows/main.yml)
[![Lint & Typecheck](https://github.com/DamianPiuselli/isotools/actions/workflows/lint.yml/badge.svg)](https://github.com/DamianPiuselli/isotools/actions/workflows/lint.yml)

# isotools

**isotools** is a Python library designed for the automated processing, normalization, and uncertainty propagation of Continuous-Flow Stable Isotope Ratio Mass Spectrometry (CF-IRMS) data.

## Key Features

- **Batch-Centric Architecture**  
  Encapsulates raw data, sequence corrections, and diagnostic audits in a single reproducible `Batch` object.

- **Canonical Composable CF-IRMS Pipeline**  
  Deterministically executes composable `CorrectionStage` stages regardless of call order:  
  `Exclusions` $\rightarrow$ `Memory` $\rightarrow$ `Blank (Direct or Indirect)` $\rightarrow$ `Linearity` $\rightarrow$ `Drift (Linear, Bracketing, or Quadratic)` $\rightarrow$ `Scale Normalization (OLS, WLS, or York)`.

- **FIRMS 3rd Edition Metrology & Uncertainty Propagation**  
  Propagates sample repeatability, certified anchor uncertainties ($1\sigma$), and joint pre-calibration variance (`blank`, `linearity`, `drift`) via Kragten and GUM-S1 Monte Carlo (`propagate_monte_carlo`), reporting $u_c$ alongside Welch-Satterthwaite `expanded_uncertainty` ($U$), `coverage_factor` ($k$), and `eff_dof` ($\nu_{\text{eff}}$), plus Nordtest TR 537 top-down estimators, ISO 13528 homogeneity ANOVA, classical outlier tests (Cochran, Grubbs, Dixon $Q$), and PT scoring ($z$, $z'$, $\zeta$, $E_n$).

- **Multi-Lab Profiles & Pluggable Readers**  
  Separates certified international reference materials (`DEFAULT_STANDARDS`) from laboratory-specific working standards, method precisions, peak filters, and branding via external TOML `LabProfile` configurations, with pluggable `IsodatReader`, `CsvReader`, and `Batch.from_dataframe()` ingestion across $\delta^{15}\text{N}$, $\delta^{13}\text{C}$, $\delta^2\text{H}$, $\delta^{18}\text{O}$, and $\delta^{34}\text{S}$ (`SULFUR_34S`).

- **Automated QA/QC, Westgard Rules & CUSUM Charts**  
  Automated detection for missing peaks, double drops, area anomalies, replicate flyers, and PIT matrix checks, alongside Westgard rules ($1_{2s}$, $1_{3s}$, $2_{2s}$, $R_{4s}$, $4_{1s}$, $7_x$), tabular CUSUM, ISO 17025 $E_n$ scores, and longitudinal Shewhart/CUSUM charts (`QualityControlLog`).

- **Water Isotope & Elemental Models**  
  Gröning memory carryover correction and first $k$ injection filtering for water ($\delta^2\text{H}$, $\delta^{18}\text{O}$), plus elemental %C, %N, and atomic C/N calibration for solid EA-IRMS.

- **Standards Registry & Metadata Integration**  
  Pre-loaded IAEA, USGS, and NIST standards database with case-insensitive alias matching and seamless external field metadata joining (`batch.join_metadata()`).

- **ISO 17025 Audit Reporting**  
  Generates multi-sheet Excel workbooks (`.save_report()`, with optional `Homogeneity` and `PT_Scores` sheets) and standalone interactive Plotly HTML dashboards for single- and dual-isotope workflows with `LabProfile` branding and offline air-gapped support (`offline=True`).

## Installation

```bash
pip install git+https://github.com/DamianPiuselli/isotools.git
```

For local development (using `uv` or `pip`):

```bash
uv sync --dev
# or: pip install -e ".[dev]"
```

## Interactive Workbench (No Programming Required)

For IRMS analysts who prefer an interactive point-and-click workflow (choose CF-IRMS technique, isotope system, and reference scale; map arbitrary Excel/CSV/TSV columns and pick target sample peaks visually; define in-house working standards and export `LabProfile.toml`; triage alerts, inspect contextual action cues for memory/blank/linearity/drift, calibrate, and export Excel/HTML + reproducible `recipe.toml`):

- **Zero-install in-browser mode (WebAssembly / `stlite`):** Deployable via GitHub Pages (`.github/workflows/pages.yml`); all processing runs 100% locally inside the analyst's browser.
- **Local offline launcher:**
  ```bash
  pip install "isotools[app]"
  isotools-app
  # or with uv: make app
  ```

## Quickstart

```python
from isotools import WATER_O, Batch, LabProfile, MultiPointLinear

# 1. Load external lab profile & raw Isodat/CSV sequence
profile = LabProfile.from_toml("examples/profiles/lih_profile.toml")
run = Batch(
    "examples/dual_isotope_water/synthetic_water_sequence.xlsx", config=WATER_O, sheet_name="18O.wke", profile=profile
)
run.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])
run.set_drift_monitors(["Buenos Aires_O"])

# 2. Inspect alerts, exclude bad rows, and apply pre-calibration corrections
run.exclude_rows([16])
run.apply_drift_correction("Buenos Aires_O", method="linear")

# 3. Calibrate to international scale and propagate uncertainty (Kragten + Welch-Satterthwaite U)
run.process(strategy=MultiPointLinear())

# 4. Inspect uncertainty budget and export Excel / interactive HTML reports
print(run.uncertainty_budget)
run.save_report("Water_18O_Report.xlsx")
run.save_html_report("Water_18O_Report.html", offline=True)
```

### Canonical Processing Architecture

```mermaid
flowchart LR
    A["Ingestion<br/>Isodat / CSV / DataFrame<br/>+ LabProfile"] --> B["Stage 0<br/>Exclusions & First-k"]
    B --> C["Stage 0b<br/>Gröning Memory"]
    C --> D["Stage 1<br/>Direct / Indirect Blank"]
    D --> E["Stage 2<br/>Linearity"]
    E --> F["Stage 3<br/>Linear / Bracketing /<br/>Quadratic Drift"]
    F --> G["Stage 4<br/>Scale Normalization<br/>(OLS, WLS, York)<br/>+ Elemental %"]
    G --> H["Kragten & MC Budget<br/>Welch-Satterthwaite U<br/>Excel & HTML Reports"]
```

## Documentation

1.  **[Concepts and Workflow](docs/concepts_and_workflow.md):** The `Batch` lifecycle, composable `CorrectionStage` order, small-$N$ outlier philosophy + PIT checks, metadata joining, and reporting endpoints.
2.  **[Lab Profiles & Pluggable Readers](docs/lab_profiles_and_readers.md):** Onboarding external labs via TOML `LabProfile`, CSV / DataFrame ingestion, `sample_peak_nr`, and writing custom `BaseReader` subclasses.
3.  **[Calibration & Uncertainty](docs/calibration_and_uncertainty.md):** Mathematical reference for all 5 strategies (`SinglePointOffset`, `TwoPointLinear`, `MultiPointLinear`, `WeightedLinear`, `YorkLinear`), Kragten, GUM-S1 Monte Carlo, Welch-Satterthwaite $U$, and Nordtest TR 537.
4.  **[QA/QC, Homogeneity & Metrology](docs/qaqc_and_metrology.md):** ISO 13528 homogeneity ANOVA, Cochran/Grubbs/Dixon $Q$ tests, Westgard multi-rules, tabular CUSUM, and PT scoring ($z$, $z'$, $\zeta$, $E_n$).
5.  **[Managing Standards](docs/managing_standards.md):** Certified international IAEA/USGS/NIST reference materials across $\delta^{15}\text{N}$, $\delta^2\text{H}$, $\delta^{18}\text{O}$, $\delta^{13}\text{C}$, and $\delta^{34}\text{S}$.
6.  **[FIRMS Compliance Matrix](docs/firms_compliance_matrix.md):** Direct mapping of FIRMS Good Practice Guide (3rd Ed., 2025) requirements to `isotools` modules, specs, and tests.
7.  **[Workflow Recipes & API Reference](docs/recipes_and_api_reference.md):** Copy-pasteable recipes and complete public API reference.
8.  **[Migration Guide (v0.1.0 to v1.0)](docs/migration_v0_to_v1.md):** Eliminating deprecation warnings and migrating legacy workflows cleanly.
9.  **[AI Agent Data-Processing Skill](.agents/skills/isotools-data-processing/SKILL.md):** Standard operating runbook for AI agents analyzing CF-IRMS runs with `isotools`.

## End-to-End Showcases (`examples/`)

Run all 5 self-contained workflows and regenerate their interactive HTML dashboards and Excel workbooks with `make examples` (see [Examples Gallery](examples/README.md)):

-   [`examples/dual_isotope_water/`](examples/dual_isotope_water/README.md) — $\delta^{2}\text{H}$ / $\delta^{18}\text{O}$ with `LabProfile`, drift correction, anomaly triage, and $d\text{-excess}$.
-   [`examples/solid_ea_cn_stoichiometry/`](examples/solid_ea_cn_stoichiometry/README.md) — Weighed solid $\delta^{13}\text{C}$ / $\delta^{15}\text{N}$ with blank, linearity, `%C`/`%N`, atomic $\text{C/N}$, Kragten vs. Monte Carlo, and field metadata.
-   [`examples/varying_mass_york_and_drift/`](examples/varying_mass_york_and_drift/README.md) — Varying-mass `IndirectBlankStage` + `QuadraticDriftStage` + `YorkLinear` errors-in-variables calibration + PIT check.
-   [`examples/sulfur_vcdt_workflow/`](examples/sulfur_vcdt_workflow/README.md) — Bulk $\delta^{34}\text{S}$ (`SULFUR_34S`) vs. VCDT with memory carryover, `%S`, and `WeightedLinear`.
-   [`examples/longitudinal_qaqc_and_metrology/`](examples/longitudinal_qaqc_and_metrology/README.md) — Longitudinal `QualityControlLog` (Shewhart, Westgard, CUSUM, Nordtest), homogeneity ANOVA, outlier screening, and ISO 13528 PT scoring.

## Author, Contact & Bug Reports

Developed and maintained by **Damian Piuselli**.

- **GitHub:** [@DamianPiuselli](https://github.com/DamianPiuselli) · [DamianPiuselli/isotools](https://github.com/DamianPiuselli/isotools)
- **Bug Reports & Feature Requests:** [GitHub Issues](https://github.com/DamianPiuselli/isotools/issues)
- **Email:** [damianpiuselli@gmail.com](mailto:damianpiuselli@gmail.com)

---
*Developed for stable isotope researchers who want to move from spreadsheets to reproducible code.*
