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

## Quickstart

```python
from isotools import Batch, WATER_O, MultiPointLinear

# 1. Load data and register standards
run = Batch("water_run.xlsx", config=WATER_O, sheet_name="18O.wke")
run.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])
run.set_drift_monitors(["Buenos Aires_O"])

# 2. Inspect alerts, exclude bad rows, and apply pre-calibration corrections
run.exclude_rows([16])
run.apply_drift_correction("Buenos Aires_O")

# 3. Calibrate to international scale and propagate uncertainty
run.process(strategy=MultiPointLinear())

# 4. Inspect uncertainty budget and export Excel / interactive HTML reports
print(run.uncertainty_budget)
run.save_report("Water_18O_Report.xlsx")
run.save_html_report("Water_18O_Report.html")
```

## Documentation

For detailed information, see:

1.  **[Concepts and Workflow](docs/concepts_and_workflow.md):** Understanding the `Batch` lifecycle, the canonical CF-IRMS order of operations, small $N$ outlier philosophy, metadata integration, and `QualityControlLog` Shewhart charts.
2.  **[Calibration and Uncertainty](docs/calibration_and_uncertainty.md):** Mathematical details of calibration strategies (`SinglePointOffset`, `TwoPointLinear`, `MultiPointLinear`), $\chi^2$ lack-of-fit diagnostics, full-pipeline Kragten propagation, and `batch.uncertainty_budget`.
3.  **[Managing Standards](docs/managing_standards.md):** Built-in IAEA/USGS/NIST standards registry, elemental mass fractions, isotope disambiguation, and custom registration.
4.  **[Workflow Recipes & API Reference](docs/recipes_and_api_reference.md):** Copy-pasteable workflow recipes (Dual-Isotope Water, Weighed Solid C/N with elemental `%C`/`%N`, Long-Term QA/QC) and comprehensive public API reference.
5.  **[AI Agent Data-Processing Skill](.agents/skills/isotools-data-processing/SKILL.md):** Procedural runbook for AI agents assisting laboratory analysts with data ingestion, outlier triage, calibration, and report generation.
6.  **[Worked Examples](examples/dual_isotope_water/):** Complete synthetic dual-isotope water ($\delta^{2}\text{H}$ and $\delta^{18}\text{O}$) generator and ISO 17025 report pipeline.

---
*Developed for stable isotope researchers who want to move from spreadsheets to reproducible code.*
