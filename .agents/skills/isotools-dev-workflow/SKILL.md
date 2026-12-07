---
name: isotools-dev-workflow
description: >-
  Developer workflow for maintaining and extending the isotools library (post-Step 3
  and upcoming Step 4 extensions). Enforces spec-first FIRMS 3rd Edition alignment, modular
  package boundaries (profiles, readers, pipeline, metrology), forward synthetic ground-truth
  verification, golden regression protection, showcase smoke coverage, and make check gates.
---

# `isotools` Developer & Metrology Workflow Skill

Use this skill whenever **modifying, refactoring, or extending the `isotools` library** (for running routine laboratory analyses, use `isotools-data-processing`).

## Architecture Map

Keep concerns cleanly separated across these package boundaries:
- **`isotools/profiles/`**: External TOML `LabProfile` and `SystemProfileOverride` (working RMs, method precisions, blank names, `sample_peak_nr`, report branding).
- **`isotools/readers/`**: `BaseReader` subclasses (`IsodatReader`, `CsvReader`, `DataFrameReader`, and future vendor formats).
- **`isotools/pipeline/`**: Composable `CorrectionStage` classes (`MemoryStage`, `BlankStage`, `IndirectBlankStage`, `LinearityStage`, `DriftStage`, `BracketingDriftStage`, `QuadraticDriftStage`) plus `PerturbationParam` declarations for joint Kragten and Monte Carlo propagation.
- **`isotools/strategies/`**: Scale normalization models (`SinglePointOffset`, `TwoPointLinear`, `MultiPointLinear`, `WeightedLinear`, `YorkLinear`).
- **`isotools/metrology/`**: FIRMS 3rd Edition / ISO 13528 / Nordtest estimators (`uncertainty.py`, `homogeneity.py`, `pt.py`).
- **`isotools/reporting/`**: ISO 17025 Excel workbooks (`excel.py`), standalone Jinja2/Plotly HTML dashboards (`html.py`, `templates/`), and longitudinal control charts (`qaqc_log.py`).

## Vertical-Slice PR Workflow

1. **Select Slice & Cut Branch**
   - Pick an atomic, single-concern slice (e.g., from [`BACKLOG.md`](../../BACKLOG.md)) and cut a dedicated branch from `main`.
   - Do not bundle unrelated refactors into one PR.

2. **Spec First (`docs/specs/`)**
   - Before writing any new mathematical method, calibration strategy, equilibration correction, or schema change, author its 1-page spec in `docs/specs/` using [`docs/specs/TEMPLATE.md`](../../docs/specs/TEMPLATE.md).
   - Pin exact equations, $1\sigma$ ($k=1$) internal conventions, column names, edge-case guards, and an analytical or published worked reference check.

3. **Respect Architectural Invariants**
   - **No monolith bloat:** Implement new pre-calibration corrections as `CorrectionStage` subclasses under `isotools/pipeline/` rather than adding inline math to `Batch` in `isotools/core.py`. Implement new vendor formats as `BaseReader` subclasses under `isotools/readers/`.
   - **International-only core standards:** `DEFAULT_STANDARDS` in `isotools/standards.py` holds only certified primary/secondary reference materials (IAEA/USGS/NIST/IUPAC) with verified $1\sigma$ uncertainties and citations. Lab-specific working standards, peak numbers, method precisions, blank names, and logos belong in external TOML `LabProfile` files.
   - **Backward compatibility through `v0.x`:** Keep deprecated `v0.1.0` shims functional with `DeprecationWarning` through `v0.x` until a deliberate `v1.0` cleanup.
   - **Strict typing on modular packages:** All modules under `isotools.profiles`, `isotools.readers`, `isotools.pipeline`, and `isotools.metrology` must satisfy `mypy` (`disallow_untyped_defs = true`, `no_implicit_optional = true` in `pyproject.toml`).

4. **Test with Synthetic Forward Ground Truth & Protect Golden Oracles**
   - Add targeted unit tests in `tests/` covering edge cases ($n=1$, `NaN`, zero variance) and spec worked examples.
   - For any new workflow or pre-calibration/calibration stage, extend the forward physical simulator in `tests/synthetic/` (`simulator.py`, `scenarios.py`) and add a **zero-noise exact inverse recovery test** in [`tests/test_synthetic_workflows.py`](../../tests/test_synthetic_workflows.py) (plus noisy Kragten vs. `propagate_monte_carlo()` checks where non-linear).
   - Keep `tests/golden/test_golden_pipelines.py` passing within `1e-12` and **never overwrite `examples/dual_isotope_water/synthetic_water_sequence.xlsx`**.

5. **Sync Reporting, Showcases & Documentation**
   - Surface new parameters, alerts, or worksheets cleanly in `isotools/reporting/excel.py`, `isotools/reporting/html.py`, and Jinja2 templates.
   - When adding a major workflow capability, add or update a runnable showcase in `examples/` (exposing `run(output_dir: Optional[Path] = None)` so [`tests/test_examples_smoke.py`](../../tests/test_examples_smoke.py) verifies it in CI without mutating checked-in artifacts).
   - Keep [`docs/`](../../docs/), [`BACKLOG.md`](../../BACKLOG.md), [`docs/firms_compliance_matrix.md`](../../docs/firms_compliance_matrix.md), and [`file_structure.md`](../../file_structure.md) synchronized, following KaTeX/GFM math formatting rules in [`AGENTS.md`](../../AGENTS.md).

6. **Verify Everything Before Finishing**
   - Run `uv lock --check` (if dependencies changed) and `make check` (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy isotools`, `uv run pytest`).
   - All checks must exit `0` with no unapproved skips.
