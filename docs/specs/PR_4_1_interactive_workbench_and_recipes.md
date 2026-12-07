# Metrological Specification: Interactive CF-IRMS Workbench & Reproducible Run Recipes

- **Slice ID:** `PR 4.1`
- **Target Branch:** `feat/interactive-workbench`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-07`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Analyst-guided outlier triage, contextual pre-calibration correction diagnostics, and auditable processing records.
- **ISO/IEC 17025:2017 (§7.11 & §7.5):** Control of data, traceability of analyst exclusions/decisions, and reproducible calculation records (`recipe.toml`).

---

## 2. Mathematical Formulation & Action-Cue Heuristics

- **Internal Convention:** `RunRecipe` and `isotools.app.helpers` introduce zero new mathematical estimators; all calibration, Kragten, Monte Carlo, and Welch-Satterthwaite calculations delegate directly to `Batch`, `CorrectionStage`, and `CalibrationStrategy`.
- **Contextual Action Cues (Advisory Only):** Each pre-calibration cue inspects the current `Batch` state (post-exclusions and post-upstream stages) against the active method precision $\sigma_{\text{method}}$ (`max(config.method_precision, 0.05)`):
  - **Memory (`evaluate_memory_cue`):** Fits `MemoryStage` without mutating `Batch`; recommends applying if auto-estimated carryover $m_1 \ge 0.005$.
  - **Blank (`evaluate_blank_cue`):** Computes mean blank area $A_{\text{blk}}$, mean $\delta_{\text{blk}}$, area ratio $A_{\text{blk}} / A_{\min}$ across non-blank valid rows, and maximum blank shift $|\Delta\delta_{\max}|$; recommends applying if $|\Delta\delta_{\max}| \ge 0.5 \cdot \sigma_{\text{method}}$ or $A_{\text{blk}} / A_{\min} \ge 0.01$.
  - **Linearity (`evaluate_linearity_cue`):** Evaluates OLS `check_linearity()` for the selected substance and area span $A_{\max} - A_{\min}$; recommends applying if $p \lt 0.05$ and $|\text{slope} \cdot (A_{\max} - A_{\min})| \ge \sigma_{\text{method}}$.
  - **Drift (`evaluate_drift_cue`):** Evaluates OLS drift regression over sequence rows $r_{\min} \dots r_{\max}$ for the selected monitor; recommends applying if $p \lt 0.05$ and $|\text{slope} \cdot (r_{\max} - r_{\min})| \ge \sigma_{\text{method}}$.

---

## 3. Public API & Schema Contract

- **`isotools/profiles/profile.py`:**
  - `LabProfile.from_toml_text(content: str, source_name: str = "<string>") -> LabProfile`
- **`isotools/profiles/recipe.py` (exported from `isotools.profiles` and `isotools`):**
  - `RunRecipe` dataclass with TOML sections `[recipe]`, `[exclusions]`, `[standards]`, `[memory]`, `[blank]`, `[linearity]`, `[drift]`, `[calibration]`, `[elemental]`.
  - Methods: `to_toml()`, `save_toml()`, `from_toml_text()`, `from_toml()`, `apply_to_batch(batch, process=True)`, `from_batch(batch, notes="")`, `get_system_config()`, `build_strategy()`.
- **`isotools/app/helpers.py` (zero `streamlit` dependency):**
  - `list_excel_sheets()`, `load_batch_from_bytes()`, `detect_known_standards()`, `build_demo_sequence_bytes()`
  - `evaluate_memory_cue()`, `evaluate_blank_cue()`, `evaluate_linearity_cue()`, `evaluate_drift_cue()`
  - `build_amplitude_triage_figure()`, `build_linearity_figure()`, `build_drift_figure()`, `build_calibration_figure()`, `build_uncertainty_budget_figure()`
  - `export_excel_bytes()`, `export_html_bytes()`
- **`isotools/app/streamlit_app.py` & `isotools/app/cli.py`:**
  - Optional `isotools[app]` extra (`streamlit>=1.38.0`), `isotools-app` CLI entry point, and zero-install client-side `stlite` WASM bundle (`web/index.html` + `scripts/build_wasm_site.py` + `.github/workflows/pages.yml`).

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Missing `streamlit` in core environments raises a clear install message in `isotools-app` without affecting `import isotools`.
- `RunRecipe` validates `system`, `blank_mode`, `linearity_mode`, `drift_method`, `strategy`, and `exclude_first_k >= 1` in `__post_init__`.
- Action cues gracefully return `status="unavailable"` when required columns (e.g., peak area), blank rows, or $\ge 3$ monitor/linearity replicates are absent.

---

## 5. Golden Reference Example

Applying a `RunRecipe` configured with exclusions, blank, linearity, drift, and `TwoPointLinear` to a `Batch` produces bit-for-bit identical (`atol=1e-12`) results to imperative `Batch` calls, and round-trips losslessly through `RunRecipe.to_toml()` $\rightarrow$ `RunRecipe.from_toml_text()` $\rightarrow$ `RunRecipe.from_batch()`.

---

## 6. Backward Compatibility & Deprecation Plan

- Purely additive modules (`isotools/profiles/recipe.py`, `isotools/app/`) and optional `[project.optional-dependencies].app`; zero impact on existing `v0.x` APIs or `tests/golden/`.

---

## 7. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md` and GFM math guidelines.
- [x] `LabProfile.from_toml_text` and `RunRecipe` implemented with strict `mypy` typing.
- [x] `isotools/app/helpers.py`, `cli.py`, `streamlit_app.py`, and `stlite` WASM site implemented.
- [x] `tests/test_recipe_and_app_helpers.py` and `make check` (`ruff`, `mypy`, `pytest`) pass with 0 errors.
