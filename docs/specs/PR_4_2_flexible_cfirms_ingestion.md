# Metrological Specification: Flexible CF-IRMS Ingestion, Technique/Scale Selection, and Interactive Column/Peak Mapping

- **Slice ID:** `PR 4.2`
- **Target Branch:** `main`
- **Status:** Implemented
- **Author / Date:** `isotools` / 2026-12-07

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Chapter 2 (Measurement Scales & Scale Normalization), Chapter 4 (Continuous-Flow IRMS Sample Preparation & Sequence Design), Chapter 6 (Quality Control & Reference Materials).
- **GUM / ISO:** JCGM 100:2008 / ISO/IEC 17025 (traceability of reference scales and reproducible reduction recipes).
- **IUPAC / IAEA / USGS Certificates:**
  - Coplen (1994), *Pure & Applied Chemistry* 66:273–276 — NBS 19 VPDB primary scale definition ($\delta^{13}\text{C} = +1.95\text{‰}$, $\delta^{18}\text{O} = -2.20\text{‰}$).
  - Assonov et al. (2020), IAEA-603 Reference Sheet ($\delta^{18}\text{O}_{\text{VPDB}} = -2.37 \pm 0.04\text{‰}$, $k=1$).
  - Coplen et al. (2006), *Analytical Chemistry* 78:2439–2441 — NBS 18 ($\delta^{18}\text{O}_{\text{VPDB}} = -23.2 \pm 0.1\text{‰}$, $k=1$) and legacy LSVEC ($\delta^{13}\text{C}_{\text{VPDB-LSVEC}} = -46.6\text{‰}$, discontinued for $\delta^{13}\text{C}$ by IUPAC/IAEA in 2017 due to $\text{CO}_2$ absorption drift).

---

## 2. Mathematical Formulation & Scale Compatibility Convention

- **Internal Convention:** All uncertainties stored and propagated internally remain $1\sigma$ ($k = 1$) standard uncertainties. Decoupling ingestion layout, technique, isotope system, and reference scale does not alter any downstream Kragten, Welch-Satterthwaite, or Monte Carlo equations; all scale normalizations remain linear affine or York/WLS mappings:

$$
\delta_{\text{calibrated}} = f(\delta_{\text{working}}; \text{anchors}_{\text{scale}})
$$

- **Scale Compatibility Predicate (`scales_compatible(std_scale, requested_scale)`):**
  - If either `std_scale` or `requested_scale` is empty or `None`, compatibility evaluates to `True` (preserving compatibility for user-defined or legacy untyped standards).
  - Otherwise, let $S_{\text{std}}$ and $S_{\text{req}}$ be the uppercase trimmed scale names:
    - Exact match ($S_{\text{std}} = S_{\text{req}}$) evaluates to `True`.
    - Legacy two-anchor carbon compatibility: when $S_{\text{req}} = \text{"VPDB-LSVEC"}$ and $S_{\text{std}} = \text{"VPDB"}$, compatibility evaluates to `True` so `NBS19`, `IAEA-603`, `USGS40`, etc. remain selectable alongside `LSVEC`.
    - Conversely, when $S_{\text{req}} = \text{"VPDB"}$ and $S_{\text{std}} = \text{"VPDB-LSVEC"}$, compatibility evaluates to `False`, keeping `LSVEC` off modern `VPDB` calibrations unless explicitly requested.
    - For oxygen (`d18o`), `"VSMOW-SLAP"` and `"VPDB"` are mutually exclusive (`False`), preventing cross-scale carbonate/water anchor contamination.

---

## 3. Public API & DataFrame Schema Contract

- **Module / Classes / Functions:**
  - `isotools/standards.py`:
    - `NBS19_O`, `IAEA603_O`, `NBS18_O`, `LSVEC_C`
    - `scales_compatible(std_scale: Optional[str], requested_scale: Optional[str]) -> bool`
    - `get_standard(..., scale: Optional[str] = None) -> Optional[ReferenceMaterial]`
  - `isotools/config.py`:
    - `make_value_filter(column: Optional[str], values: Optional[Sequence[Any]]) -> Callable[[pd.DataFrame], pd.DataFrame]`
    - `SystemConfig` optional fields: `area_column: str = ""`, `peak_filter_column: Optional[str] = None`, `peak_filter_values: Optional[tuple[Any, ...]] = None`
    - `CARBONATE_O: SystemConfig` (`d18o` vs. `VPDB`, `amp_44`, no fixed `sample_peak_nr`)
    - `CFIRMS_TECHNIQUES` (`ea_irms`, `tcea_irms`, `gasbench`, `generic_cfirms`) and `ISOTOPE_SCALES`
  - `isotools/profiles/ingestion.py`:
    - `IngestionSpec` dataclass
    - `VENDOR_PRESETS` (`isodat`, `ionos`, `callisto`, `generic`)
    - `detect_delimiter`, `detect_header_row`, `read_raw_table_bytes`, `guess_column_map`, `summarize_peak_candidates`, `build_config_from_ingestion`
  - `isotools/profiles/profile.py`:
    - Extended `SystemProfileOverride` with `scale`, `technique`, `header_row`, `delimiter`, `decimal`, `column_map`, `peak_filter_mode`, `peak_filter_column`, `peak_filter_values`
    - `LabProfile.to_toml() -> str` and `LabProfile.save_toml(filepath)`
    - `LabProfile.get_standards(target_column=None, scale=None)`
  - `isotools/profiles/recipe.py`:
    - `RunRecipe` extended with `[ingestion]` settings, `system="custom"`, and `build_system_config() -> SystemConfig`
  - `isotools/readers/{base.py,isodat.py,csv_reader.py}` & `isotools/core.py`:
    - `header_row`, `delimiter`, `decimal` parameters forwarded from `Batch` to readers
    - `BaseReader` relaxes `peak_nr` requirement when no peak filter is active, validates custom `peak_filter_column`, and synthesizes sequential `row` IDs whenever `row` is absent
    - `Batch.find_preferred_area_column` honors explicit `config.area_column` first
- **New or Modified Columns:** Canonical column contract downstream of `BaseReader` remains unchanged (`sample_name`, `row`, `working_value`, `excluded`, optional `peak_nr`/`amount`/`area_all`). User-mapped area columns alias cleanly to `area_all`.
- **Interactive Workbench (`isotools/app/streamlit_app.py`, `isotools/app/helpers.py`):**
  - Adds **Tab 0 (`0. Method & Import`)**: CF-IRMS Technique / Isotope System / Scale selectors, raw preview + header row/delimiter/decimal controls, auto-guessed column mapper, visual peak-candidate selector (`summarize_peak_candidates`), editable in-house `ReferenceMaterial` table, and one-click `LabProfile.toml` download.
  - Adds `"carbonate_gasbench"` built-in demo with preamble rows, non-Isodat headers, VPDB scale, and multi-peak GasBench selection.

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Missing `row` column in generic/IonOS/pre-filtered exports: `BaseReader` synthesizes sequential `1..N` `row` integers automatically unless `require_row=True` is explicitly enforced by `IsodatReader` on strict Isodat configurations.
- Missing `peak_nr` column when `peak_filter_mode == "none"`: permitted cleanly; when `peak_filter_mode == "values"`, the selected `peak_filter_column` must exist in the mapped DataFrame or a descriptive `ValueError` is raised.
- Decimal comma (`","`) CSV/TSV files: numeric coercion in `BaseReader` and `CsvReader` converts comma decimals cleanly without turning numbers into `NaN`.
- Scale mismatch in `Batch._resolve_standards`: if a standard name exists in the library for `target_column` but on an incompatible scale (e.g. `VSMOW2` on `d18o` vs `VPDB`), raises a descriptive `ValueError` naming both scales.

---

## 5. Golden Reference Example

A synthetic IonOS-style semicolon CSV with 3 preamble lines, comma decimals (e.g. `"-24,812"`), no `Row` column, no `Peak Nr` column, custom column names (`Sample`, `d13C_raw`, `Peak Area`), and `VPDB` anchors (`USGS40`, `USGS41a`):

- `detect_header_row` identifies `header_row = 3`.
- `detect_delimiter` identifies `";"`.
- `guess_column_map` maps `sample_name -> "Sample"`, `raw_delta -> "d13C_raw"`, `area -> "Peak Area"`.
- `BaseReader` coerces comma decimals to float, synthesizes `row = 1..N`, preserves `area_all`, and produces exact two-point linear calibration matching standard numeric inputs within `1e-12`.

---

## 6. Backward Compatibility & Deprecation Plan

- All existing `SystemConfig` presets (`NITROGEN`, `CARBON_13C`, `WATER_H`, `WATER_O`, `SULFUR_34S`) retain exact attribute values and strict `Row` + `Peak Nr` validation in `IsodatReader`.
- `get_standard(..., scale=None)` defaults to `scale=None` for legacy callers outside `Batch`.
- `RunRecipe` v1.0 TOML files without `[ingestion]` parse identically.
- Existing `LabProfile` TOML files without `[systems.<key>].column_map` parse identically.
- `tests/golden/snapshots.json` must remain bit-for-bit compatible within `1e-12`.

---

## 7. Acceptance Criteria

- [x] Spec reviewed against FIRMS GPG (3rd Ed.) and GUM conventions.
- [x] Implementation added in target module(s) with full type annotations.
- [x] Unit tests + golden reference test pass.
- [x] Existing `tests/golden/` suite passes unchanged (within `1e-12`).
- [x] `make check` (`ruff`, `mypy`, `pytest`) passes with 0 errors.
