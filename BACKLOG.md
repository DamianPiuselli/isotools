# isotools Development Backlog

Roadmap for evolving **isotools** from a single-lab CF-IRMS toolkit (`v0.1.0`) into a multi-lab, FIRMS Good Practice Guide (3rd Edition, 2025) aligned library (`v1.0`).

---

## Phase 0: Agent-Driven Development Setup

- [x] **Tag `v0.1.0` Baseline & Create Setup Branch (`chore/phase0-agent-dev-setup`)**
- [x] **Golden Numerical Regression Suite (`tests/golden/`)**
  - Freeze unrounded `v0.1.0` outputs (`water_2h`, `water_18o`, `nitrogen_twopoint_elemental`, `carbon_full_canonical`) to `1e-12` tolerance without mocking internal reader paths.
- [x] **Modern Toolchain & CI (`ruff` + `mypy` + `pytest` + `Makefile`)**
  - Replace `pylint` with `ruff` and incremental `mypy` in `pyproject.toml` and `.github/workflows/lint.yml`, add `make check`, and ensure `tomli` support on Python 3.10.
- [x] **Specs, Workflow Skill & Agent Rules**
  - Add `docs/specs/TEMPLATE.md`, `.agents/skills/isotools-dev-workflow/SKILL.md`, v1.0 invariants in `AGENTS.md`, and this slice-by-slice backlog.

---

## Step 1: Decouple Lab Specifics, Pluggable Ingestion, and $\delta^{34}\text{S}$

- [x] **PR 1.1 — Standards Taxonomy & External TOML Lab Profiles** (`feat/standards-and-lab-profiles`)
  - *Depends on:* Phase 0
  - *Scope:* Extend `ReferenceMaterial` (`category`, `matrix`, `scale`, `citation`, `lot`); restrict core `DEFAULT_STANDARDS` to certified international RMs; implement `isotools/profiles.py` (TOML `LabProfile` loader for working standards, method precisions, peak filters, blank identifier, lab branding); move LIH defaults into `examples/profiles/lih_profile.toml` with `DeprecationWarning` shims through `v0.x`.
  - *Acceptance:* Golden suite passes; existing LIH calls emit `DeprecationWarning` and still pass; `make check` passes.

- [x] **PR 1.2 — Pluggable Readers & Configurable Peak Filtering** (`feat/pluggable-readers`)
  - *Depends on:* PR 1.1
  - *Scope:* Define `BaseReader` protocol in `isotools/readers/`; move `IsodatReader` to `isotools/readers/isodat.py` (with deprecated shim at `isotools/utils/readers.py`); add `CsvReader` and `Batch.from_dataframe()`; allow `Batch(..., reader=...)` auto-detection; make peak filtering configurable via `SystemConfig` / `LabProfile`.
  - *Acceptance:* Golden suite passes untouched; CSV, DataFrame, and Isodat Excel inputs produce identical canonical `Batch.replicates`; `make check` passes.

- [x] **PR 1.3 — Bulk Sulfur ($\delta^{34}\text{S}$ vs. VCDT)** (`feat/sulfur-d34s`)
  - *Depends on:* PR 1.1 *(can run in parallel with PR 1.2)*
  - *Scope:* Spec in `docs/specs/`; add `SULFUR_34S` `SystemConfig` (`d34s`, `VCDT`, `S`, m/z 64/66 mappings); add certified VCDT standards (`IAEA-S-1`, `IAEA-S-2`, `IAEA-S-3`, `IAEA-SO-5`, `IAEA-SO-6`, `NBS-127`, `USGS42_S`, `USGS43_S`); verify `apply_memory_correction()`, `calibrate_elemental_composition()` (`weight_pct_S`), and Excel/HTML exports.
  - *Acceptance:* Worked reference test passes; `make check` passes.

---

## Step 2: Modular Pipeline & Expanded Pre-Calibration / Calibration Methods

- [x] **PR 2.1 — Extract Composable Pipeline Stages** (`refactor/pipeline-stages`)
  - *Depends on:* PR 1.2
  - *Scope:* Spec in `docs/specs/`; define `CorrectionStage` protocol (`fit`, `apply`, `export_params`, `apply_with_params`) under `isotools/pipeline/`; extract `MemoryStage`, `BlankStage`, `LinearityStage`, and `DriftStage` from `isotools/core.py`; remove `isotools.core` `mypy` override once clean.
  - *Acceptance:* All `tests/golden/` outputs match within `1e-12`; `Batch` delegates cleanly while preserving v0.x public methods; `make check` passes.

- [x] **PR 2.2 — Indirect (Varying-Mass) Blank & Bracketing / Quadratic Drift** (`feat/indirect-blank-and-drift`)
  - *Depends on:* PR 2.1 *(can run in parallel with PR 2.3)*
  - *Scope:* Spec in `docs/specs/`; implement `IndirectBlankStage` ($\delta_{\text{meas}}$ vs. $1/A$ regression with joint parameter propagation) and bracketing/piecewise + quadratic drift stages; wire into `Batch` and joint Kragten propagation.
  - *Acceptance:* Analytical/published worked examples pass; `tests/golden/` unchanged; `make check` passes.

- [x] **PR 2.3 — Weighted, York (Errors-in-Variables) Calibration & PIT Check** (`feat/weighted-york-calibration`)
  - *Depends on:* PR 2.1 *(can run in parallel with PR 2.2)*
  - *Scope:* Spec in `docs/specs/`; add `WeightedLinear` (WLS) and `YorkLinear` (York 2004 errors-in-variables propagating both anchor SEM and certified $u_{\text{true}}$) under `isotools/strategies/`; add Principle of Identical Treatment (PIT) matrix/chemical-form mismatch diagnostic alert in `isotools/diagnostics.py`.
  - *Acceptance:* Matches published York (2004) reference values; `make check` passes.

---

## Step 3: FIRMS 3rd Edition Metrology, Uncertainty & QA/QC Suite

- [x] **PR 3.1 — Expanded Uncertainty, Monte Carlo & Top-Down Estimators** (`feat/expanded-and-mc-uncertainty`)
  - *Depends on:* PR 2.1 *(can run in parallel with PR 3.2 and PR 3.3)*
  - *Scope:* Spec in `docs/specs/`; implement `isotools/metrology/uncertainty.py` with Welch-Satterthwaite effective degrees of freedom ($\nu_{\text{eff}}$), coverage factor ($k$), and `expanded_uncertainty` ($U$) alongside `combined_uncertainty` ($u_c$); GUM-S1 vectorized Monte Carlo engine over `CorrectionStage` + `CalibrationStrategy`; Nordtest top-down uncertainty from `QualityControlLog`.
  - *Acceptance:* Analytical GUM / GUM-S1 reference checks pass; `tests/golden/` core `u_c` unchanged; `make check` passes.

- [x] **PR 3.2 — Sampling, Homogeneity ANOVA & Classical Outlier Tests** (`feat/homogeneity-and-outliers`)
  - *Depends on:* Phase 0 *(can run in parallel with PR 3.1 and PR 3.3)*
  - *Scope:* Spec in `docs/specs/`; implement `isotools/metrology/homogeneity.py` with ISO 13528 / Fearn-Thompson one-way ANOVA ($s_w$, $s_{\text{bb}}$, $u_{\text{bb}}$), $u_{\text{sampling}}$ combination helper, and Cochran's, Grubbs', and Dixon's statistical outlier tests.
  - *Acceptance:* Matches ISO 13528 worked numerical examples; `make check` passes.

- [x] **PR 3.3 — Westgard Rules, CUSUM & Proficiency Testing Scoring** (`feat/westgard-cusum-pt-scoring`)
  - *Depends on:* Phase 0 *(can run in parallel with PR 3.1 and PR 3.2)*
  - *Scope:* Spec in `docs/specs/`; add Westgard/Nelson control-chart rules ($1_{2s}$, $1_{3s}$, $2_{2s}$, $R_{4s}$, $4_{1s}$, $7_x$) and CUSUM charts to `QualityControlLog`; implement $z$, $z'$, $\zeta$, and $E_n$ PT scoring in `isotools/metrology/pt.py`.
  - *Acceptance:* Synthetic shift/trend and ISO 13528 PT scoring tests pass; `make check` passes.

- [x] **PR 3.4 — v1.0 Reporting, Lab Branding & Documentation Sync** (`feat/v1-reporting-and-docs-sync`)
  - *Depends on:* PR 1.3, PR 2.2, PR 2.3, PR 3.1, PR 3.2, PR 3.3
  - *Scope:* Surface `expanded_uncertainty`, `coverage_factor`, `eff_dof`, $\delta^{34}\text{S}$ / `%S`, `LabProfile` branding, and homogeneity/PT summaries in `isotools/reporting/excel.py` and `isotools/reporting/html.py`; update `docs/`. *(Note: `v0.x` deprecated shims remain active with `DeprecationWarning` through `v0.x` and will be removed on the final `v1.0` release tag.)*
  - *Acceptance:* All Excel/HTML tests and `make check` pass.

---

## Deferred / Post-v1.0 (Step 4)

- Additional vendor readers (Elementar `lyticOS`/`IonOS`, Sercon, Nu, Picarro/LGR CRDS)
- Water equilibration ($\text{CO}_2$-$\text{H}_2\text{O}$ / $\text{H}_2$-$\text{H}_2\text{O}$) and comparative equilibration for exchangeable $\delta^2\text{H}$
- Instrument performance-check diagnostics (on-off / zero-enrichment stability, $\text{H}_3^+$ factor, reference gas linearity)
- Compound-specific IRMS (GC-IRMS multi-peak workflows)

---

<details>
<summary>Completed in v0.1.0 (Baseline Tag: v0.1.0)</summary>

- **Phase 1 — Core Robustness & Data Integrity:** Non-destructive intermediate columns and canonical CF-IRMS pipeline (`Batch._recompute_working_values()`), centralized `get_canonical_name` / `register_standard`, `IsodatReader` column validation and missing-peak detection.
- **Phase 2 — Usability & Reporting:** Multi-sheet ISO 17025 Excel workbook export (`Batch.save_report(round_decimals=None)`), canonical grouping in reports.
- **Phase 3 — Metrological Baseline:** Metadata joining (`Batch.join_metadata()`), elemental `%C`/`%N` calibration, mass-balance blank and OLS linearity corrections, Gröning memory carryover + first-$k$ injection exclusion, `QualityControlLog` with Shewhart charts, standalone single/dual-isotope HTML reports, and full-pipeline Kragten variance budgets (`batch.uncertainty_budget`).

</details>
