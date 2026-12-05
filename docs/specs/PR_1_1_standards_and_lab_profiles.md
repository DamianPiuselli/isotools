# Metrological Specification: Standards Taxonomy & External TOML Lab Profiles

- **Slice ID:** `PR 1.1`
- **Target Branch:** `feat/standards-and-lab-profiles`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Calibration and Reference Materials (hierarchy of primary scale-defining materials, secondary international reference materials, and laboratory working standards; Principle of Identical Treatment [Werner & Brand, 2001]; traceability to international measurement scales).
- **GUM (JCGM 100:2008):** Standard uncertainty convention ($1\sigma$, $k = 1$) for reference material values (`u_true`, `u_mass_fraction`).
- **IUPAC / IAEA / USGS / NIST Certificates:** Certified delta values, $1\sigma$ standard uncertainties, elemental mass fractions, and bibliographic citations for all core reference materials.

---

## 2. Mathematical Formulation & Uncertainty Convention

- **Internal Convention:** All uncertainties stored on `ReferenceMaterial` (`u_true`, `u_mass_fraction`) and method repeatability overrides (`method_precision`) are strictly $1\sigma$ ($k = 1$) standard uncertainties.
- **No Change to Calibration Math:** PR 1.1 preserves all numerical values of `d_true`, `u_true`, `mass_fraction`, `u_mass_fraction`, and `method_precision` across international and legacy LIH materials so all existing calibration and Kragten propagation outputs remain identical within `1e-12`.
- **Standard Resolution Precedence:** When resolving a standard name `s` in `Batch` or `get_standard()`:
  1. Explicit `custom_standards` passed to `Batch` or `get_standard()` (including `profile.standards` attached at `Batch` initialization)
  2. `DEFAULT_STANDARDS` (equal to `INTERNATIONAL_STANDARDS`, plus any user calls to `register_standard()`)
  3. Deprecated legacy working standards (`_DEPRECATED_STANDARDS_LIST`), only when `include_deprecated=True` (emits `DeprecationWarning`)

---

## 3. Public API & DataFrame Schema Contract

### `isotools/models.py` — `ReferenceMaterial`
Optional metadata fields added with `None` defaults:
- `category: Optional[str] = None` — normalized `.strip().lower()`, validated against `{"primary", "secondary", "working"}` (raises `ValueError` otherwise).
- `matrix: Optional[str] = None` — chemical/matrix form (e.g. `"water"`, `"potassium nitrate"`, `"caffeine"`, `"calcite"`).
- `scale: Optional[str] = None` — international scale identifier (e.g. `"AIR-N2"`, `"VSMOW-SLAP"`, `"VPDB"`, `"VCDT"`).
- `citation: Optional[str] = None` — certificate or literature citation.
- `lot: Optional[str] = None` — optional lot identifier for working standards.

### `isotools/standards.py` & `isotools/__init__.py`
- `INTERNATIONAL_STANDARDS: List[ReferenceMaterial]` — contains strictly certified international primary/secondary RMs (`category in {"primary", "secondary"}`).
- `DEFAULT_STANDARDS: List[ReferenceMaterial] = list(INTERNATIONAL_STANDARDS)`.
- `get_standard(name: str, target_column: Optional[str] = None, custom_standards: Optional[list] = None, include_deprecated: bool = True) -> Optional[ReferenceMaterial]`.
- PEP 562 `__getattr__` on `isotools.standards` and `isotools` for the 11 legacy working standards (`MAR_H`, `BUENOS_AIRES_H`, `MENDOZA_H`, `ANTARTIDA_H`, `MAR_O`, `BUENOS_AIRES_O`, `MENDOZA_O`, `ANTARTIDA_O`, `ACETANILIDE_N`, `ACETANILIDE_C`, `BENZOIC_ACID_C`), emitting `DeprecationWarning`.

### `isotools/profiles/` (`LabProfile`, `SystemProfileOverride`)
TOML schema:

```toml
[lab]
name = "Laboratory Name"
short_name = "LAB"
logo_path = "assets/logo.jpg" # resolved relative to the TOML file
default_blank_identifier = "blank"

[systems.d18o]
method_precision = 0.24
sample_peak_nr = 4
blank_identifier = "bco cap"
absolute_range = [-60.0, 20.0]
amplitude_column = "amp_28"

[[standards]]
name = "WorkingStd_O"
d_true = -5.442
u_true = 0.22
aliases = ["WS_O"]
target_column = "d18o"
category = "working"
matrix = "water"
scale = "VSMOW-SLAP"
lot = "Lot-2025"
citation = "Internal calibration against VSMOW2/SLAP2"
```

Public API:
- `SystemProfileOverride(method_precision=None, sample_peak_nr=None, blank_identifier=None, absolute_range=None, amplitude_column=None)`
- `LabProfile(name, short_name=None, logo_path=None, default_blank_identifier=None, standards=..., systems=..., source_path=None)`
- `LabProfile.from_toml(filepath: Union[str, Path]) -> LabProfile`
- `LabProfile.apply_to_config(config: SystemConfig) -> SystemConfig` (non-destructive via `dataclasses.replace`)
- `LabProfile.get_blank_identifier(target_column: Optional[str] = None) -> Optional[str]`
- `LabProfile.get_standards(target_column: Optional[str] = None) -> List[ReferenceMaterial]`

### `Batch` & Reporting Integration
- `Batch(..., profile: Optional[LabProfile] = None)` applies `profile.apply_to_config(config)` and prepends `profile.standards` into `self.custom_standards`.
- `Batch.apply_blank_correction(blank_identifier: Optional[str] = None, area_column: Optional[str] = None)` resolves `profile.get_blank_identifier(self.config.target_column)` when `blank_identifier is None`; if still `None`, falls back to `"bco cap"` with `DeprecationWarning`.
- `Batch.save_html_report(...)` defaults `lab_name` and `logo_path` from `self.profile` when omitted.
- Excel `Parameters` sheet includes `"Lab Profile"` when `batch.profile` is set.

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- `ReferenceMaterial(..., category="invalid")` raises `ValueError`.
- `SystemProfileOverride` rejects `method_precision < 0`, `sample_peak_nr < 1`, or `absolute_range[0] >= absolute_range[1]` with `ValueError`.
- `LabProfile.from_toml()` raises `FileNotFoundError` for missing files and `ValueError` for missing/empty `[lab].name` or invalid `[[standards]]` entries.
- `LabProfile.apply_to_config()` never mutates global `WATER_H`, `WATER_O`, `NITROGEN`, or `CARBON_13C` presets.

---

## 5. Golden Reference Example

Loading `examples/profiles/lih_profile.toml` and passing `profile=lih_profile` to the `water_2h` and `water_18o` scenarios on `examples/dual_isotope_water/synthetic_water_sequence.xlsx` must match `tests/golden/snapshots.json` within `1e-12` across all `report`, `budget`, and `params` values while emitting **zero** `DeprecationWarning`s.

---

## 6. Backward Compatibility & Deprecation Plan

- All 11 legacy working standards remain importable from `isotools` and `isotools.standards`, and resolvable via `get_standard(..., include_deprecated=True)` with `DeprecationWarning` throughout `v0.x`.
- Calling `Batch.apply_blank_correction()` with `blank_identifier=None` and no `profile` falls back to `"bco cap"` with `DeprecationWarning` through `v0.x`.
- All deprecated shims and the `"bco cap"` fallback will be removed cleanly in `v1.0`.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `ReferenceMaterial` extended with validated `category` plus `matrix`, `scale`, `citation`, `lot`.
- [x] `DEFAULT_STANDARDS == INTERNATIONAL_STANDARDS` with international-only RMs and PEP 562 deprecated shims.
- [x] `isotools/profiles/` implemented and strictly typed (`mypy`).
- [x] `examples/profiles/lih_profile.toml` and `examples/profiles/example_lab_profile.toml` created; LIH logo moved out of package.
- [x] `Batch`, Excel `Parameters`, and HTML branding wired to `LabProfile`.
- [x] `tests/test_profiles.py` and untouched `tests/golden/` pass; `make check` exits 0.
