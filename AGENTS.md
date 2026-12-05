# AI Agents Guide - isotools

Welcome! This document provides guidance, architecture context, and instructions for AI agents (and human developers) working on the **isotools** codebase. It outlines the system roles, design principles, file structures, and common tasks.

## 1. Codebase Overview
**isotools** is a Python library designed for automated processing, normalization, and uncertainty propagation of Continuous-Flow Stable Isotope Ratio Mass Spectrometry (CF-IRMS) data.
For general information and installation instructions, see [README.md](README.md).

## 2. Core Architectural Roles
When working in a team or as an individual agent, tasks are typically split into the following functional roles:

> [!NOTE]
> If your task is **processing raw data files or writing user analysis scripts** using `isotools`, refer directly to the procedural runbook skill at [`.agents/skills/isotools-data-processing/SKILL.md`](.agents/skills/isotools-data-processing/SKILL.md). The sections below are for developers **maintaining or extending the library codebase**.

### A. Data Ingestion Specialist
*   **Focus:** Reading, parsing, and validating raw spectrometer Excel files.
*   **Core Files:**
    *   `isotools/utils/readers.py`: Contains the `IsodatReader` which handles loading, header validation, and numeric coercion.
    *   `isotools/config.py`: Contains `SystemConfig` definition (including `scale` and `element_symbol`) and isotopic system column mappings (`NITROGEN`, `WATER_H`, `WATER_O`, `CARBON_13C`).
*   **Key Rules:**
    *   All raw file column validations must fail gracefully with descriptive error messages.
    *   Do not modify the raw data columns; instead, map them to internal standard names non-destructively (each internal name mapped at most once).

### B. Calibration & Mathematical Strategy Engineer
*   **Focus:** Implementing pre-calibration corrections and calibration models to normalize raw machine delta values to international standards scales.
*   **Core Files:**
    *   `isotools/core.py`: Enforces the canonical CF-IRMS order of operations (`0. Exclusions & First-k Injection Filter -> 0b. Memory Correction -> 1. Blank Correction -> 2. Linearity Correction -> 3. Drift Correction -> 4. Scale Normalization & Elemental Composition`) via `Batch._recompute_working_values()`. Also manages `Batch.join_metadata()` and per-batch `custom_standards`.
    *   `isotools/elemental.py`: Implements elemental `%C`/`%N` response-factor calibration and summary merging.
    *   `isotools/strategies/normalization.py`: Contains `TwoPointLinear`, `MultiPointLinear`, and `SinglePointOffset`.
*   **Key Rules:**
    *   Any new calibration strategy must subclass `CalibrationStrategy` from `isotools/strategies/abstract.py`.
    *   Calibration fits are fitted using the `working_value` column of registered anchors.
    *   For multi-anchor calibrations ($K \ge 3$), `MultiPointLinear` propagates explicit anchor measured and certified uncertainties via Kragten (aligned with FIRMS/GUM) and evaluates a $\chi^2$ lack-of-fit diagnostic (`lack_of_fit_pvalue`) surfaced as a `batch.alerts` warning rather than inflating `combined_uncertainty`.

### C. Metrologist & Uncertainty Auditor
*   **Focus:** Scientific error propagation, uncertainty budgets, and quality control (QA/QC).
*   **Core Files:**
    *   `isotools/utils/kragten.py`: Contains `propagate_kragten` and `propagate_kragten_budget` numerical differentiation methods.
    *   `isotools/models.py`: Contains the `ReferenceMaterial` data model (including `mass_fraction` and `u_mass_fraction`).
    *   `isotools/standards.py`: Standard database of certified IAEA, USGS, NIST, and laboratory reference materials (strict $1\sigma$ $k=1$ standard uncertainties), aliases, `get_standard()`, and `register_standard()`.
    *   `isotools/qaqc_log.py`: Contains `QualityControlLog` for longitudinal laboratory QA/QC logging and Shewhart control chart generation.
*   **Key Rules:**
    *   Ensure all calibration strategies implement `.propagate()` using Kragten propagation so `batch.uncertainty_budget` captures `pct_measurement`, `pct_anchors`, `pct_blank`, `pct_linearity`, and `pct_drift` variance contributions (with pre-calibration parameters perturbed jointly across anchors and samples).
    *   Adhere strictly to the FIRMS Good Practice Guide and GUM (JCGM 100:2008) for uncertainty propagation: model fit adequacy or lack-of-fit diagnostics belong in `batch.alerts`, never as ad-hoc inflation terms inside `combined_uncertainty`.
    *   Maintain strict checks for outlier flagging (missing sample peak, double drop response factor, unweighed peak-area anomaly, small $N$ median-based replicate flyer pinpointing, scale extrapolation alerts, range, amplitude, and $n=1$ fallback).

### D. Reporting & Visualization Specialist
*   **Focus:** Exporting analysis summaries to Excel and generating interactive dashboards.
*   **Core Files:**
    *   `isotools/reporting/html.py`: Handles Plotly graph creation and Jinja2 HTML rendering (`generate_html_report` and `generate_dual_isotope_html_report`, including $d\text{-excess}$ and $\text{C/N}_{\text{atomic}}$). Supports `offline=True` for self-contained Plotly JS embedding and configurable `lab_name` / `logo_path`.
    *   `isotools/reporting/excel.py`: Handles multi-sheet Excel export (`export_batch_to_excel` with `Results`, `QAQC`, `Uncertainty_Budget`, `Alerts`, `Replicates`, and `Parameters` sheets, unrounded by default via `round_decimals=None`).
    *   `isotools/diagnostics.py`: Automated CF-IRMS outlier, amplitude/area anomaly, extrapolation, and repeatability alert checks (`Batch.detect_outliers()`).
    *   `isotools/plotting.py`: Matplotlib diagnostic plotting helpers (`Batch.plot_drift()` and `Batch.plot_calibration()`).
    *   `isotools/core.py`: Contains the `Batch` class with `.save_report()`, `.save_html_report()`, `.get_report(round_decimals=None)`, and `.get_qaqc(round_decimals=None)` endpoints.
*   **Key Rules:**
    *   Keep HTML reports fully standalone (embed Plotly graphs using non-binary HTML injection).
    *   Always use unrounded floating-point data (`get_report(round_decimals=None)`) for downstream calculations (such as $d\text{-excess}$ and `QualityControlLog`) to avoid cumulative rounding errors.
    *   Separate metadata, results, uncertainty budgets, and QA/QC data into structured sheets in the Excel exporter.

## 3. General Development Guidelines for Agents
*   **Documentation Integrity:** Preserve all existing comments and docstrings unless explicitly asked to modify them.
*   **Non-Destructive Operations:** Keep raw measurements intact. Save intermediate corrections in distinct columns (e.g., `d_memory_corrected`, `d_blank_corrected`, `d_linearity_corrected`, `d_drift_corrected`, `working_value`, `corrected_d18o`).
*   **Standard Naming:** Always use `get_canonical_name` from the `Batch` class to resolve messy raw standard names into their canonical form before processing.
*   **Testing:** Always write corresponding tests in `tests/` for any new configuration, reader improvement, or math correction.

### v1.0 Architecture & Development Invariants
When implementing any slice on the v1.0 roadmap (see [`.agents/skills/isotools-dev-workflow/SKILL.md`](.agents/skills/isotools-dev-workflow/SKILL.md)):
*   **Spec-First Rule:** Write a concise specification in `docs/specs/` (using [`docs/specs/TEMPLATE.md`](docs/specs/TEMPLATE.md)) before implementing new FIRMS 3rd Edition math, uncertainty estimators, or schema changes.
*   **Composable Pipeline Stages:** Once `isotools/pipeline/` is introduced (PR 2.1), new pre-calibration corrections must be implemented as `CorrectionStage` classes rather than adding math directly to `Batch` in `isotools/core.py`.
*   **International-Only Core Standards:** Core `DEFAULT_STANDARDS` may only contain certified international primary/secondary reference materials (IAEA, USGS, NIST, IUPAC) with $1\sigma$ uncertainties and citations. Lab-specific working standards, peak numbers, method precisions, blank identifiers, and branding belong in external TOML `LabProfile` configurations.
*   **Backward Compatibility Policy:** Keep `v0.1.0` public imports, lab preset aliases, and defaults working with `DeprecationWarning` throughout `v0.x`; remove deprecated shims cleanly in `v1.0`.
*   **Golden Regression Protection:** Keep `tests/golden/` passing (within `1e-12`) across all refactors unless an intentional, explicitly documented bug fix updates a snapshot.
*   **Strict Typing on New Packages:** All new modules under `isotools.profiles`, `isotools.readers`, `isotools.pipeline`, and `isotools.metrology` must satisfy `mypy` (`disallow_untyped_defs = true`, `no_implicit_optional = true`).

## 4. Report Writing & Markdown/HTML Compatibility Guidelines
To ensure reports render seamlessly across Markdown editors (e.g., MarkText) and exported standalone HTML documents:

*   **Strict Math Block Formatting (KaTeX / MathJax Compatibility):**
    *   Place display math `$$` on its own dedicated line surrounded by blank lines above and below. Never inline `$$` on the same line as text or list items.
    *   Use `\text{...}` instead of `\mathrm{...}` for non-ASCII units and labels (e.g., `\text{‰}`, `\text{V s}`, `\text{sample}`). `\mathrm{}` panics in KaTeX on non-ASCII symbols (`‰`, `°`, `\mu`).
    *   Keep subscripts ASCII-clean (`\delta_{\text{sample}}` or `\delta^{13}\text{C}`).
    *   **GitHub GFM MathJax Compatibility:** Write `\bar\delta_` / `\bar A_` instead of `\bar{\delta}_` / `\bar{A}_` inside inline math (avoids `}_` triggering Markdown italics), avoid `\%` or `\,` inside math (GFM strips backslashes before punctuation), avoid punctuation (`-`, `/`) directly touching `$`, avoid `($...)$)`, and use `\lt`/`\gt` instead of `<`/`>`.
    *   **GitHub Rendering Verification:** After editing repository documentation containing math, verify zero unrendered `$` or mangled `<math-renderer>` expressions via `https://api.github.com/markdown` (`mode="gfm"`).
*   **Symbol & Unit Formatting:**
    *   Do not use raw Unicode middle dots `·` (`U+00B7`) inside math delimiters (`$ ... $`), as they trigger `\cdotp` font fallback artifacts in KaTeX. Use standard spaces `\text{V s}` for units or `\times` for multiplication (`3 \times \sigma`).
*   **Markdown-to-HTML Compilation & Asset Embedding:**
    *   **Author with Relative Paths:** Author `.md` files using relative image paths (`assets/fig1.png`) so the Markdown source is clean and previewable in editors.
    *   **Math Protection in Build Scripts:** Protect LaTeX math blocks (using letter-only tokens like `MATHBLOCKXYZ0000`) before running Markdown parsers to prevent conversion of math underscores (`_`) into `<em>` HTML tags.
    *   **Post-Math Base64 Injection:** Inject Base64 image Data URIs (`data:image/png;base64,...`) into `<img>` tags *after* math protection and restoration are complete.
    *   **Image Responsive Styling:** Include explicit CSS rules (`max-width: 100%; max-height: 480px; display: block; margin: 20px auto;`) to prevent high-DPI figures from overflowing page boundaries.

## 5. Useful Tasks
*   **View Roadmap / Tasks:** Check [BACKLOG.md](BACKLOG.md) to see current development phase tasks.
*   **Full Verification Suite:** Run `make check` before finishing any task (executes `ruff check`, `ruff format --check`, `mypy isotools`, and `pytest`).
*   **Individual Checks:** Run `make lint`, `make typecheck`, `make test`, or `make format` (or directly `uv run pytest`, `uv run ruff check .`, `uv run mypy isotools`).
