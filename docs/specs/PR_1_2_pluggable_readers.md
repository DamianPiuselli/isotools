# Metrological Specification: Pluggable Readers & Configurable Peak Filtering

- **Slice ID:** `PR 1.2`
- **Target Branch:** `feat/pluggable-readers`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Data Handling and Initial Data Processing (non-destructive import, peak identification, instrument-agnostic canonical sequence representation).
- **GUM (JCGM 100:2008):** Preservation of raw measurements and full audit traceability from input source through calibrated output.

---

## 2. Mathematical Formulation & Uncertainty Convention

- **No Change to Calibration or Uncertainty Math:** All readers (`IsodatReader`, `CsvReader`, `DataFrameReader`) map raw source tables into the exact same canonical replicate DataFrame schema and `attrs` metadata (`missing_sample_rows_info`, `all_raw_rows`), preserving raw delta values, peak areas, amplitudes, and weights non-destructively.
- **Row Synthesis for Pre-Filtered Sources:** When `require_row=False` (`CsvReader`, `DataFrameReader`) and no `row` column exists in the input, a 1-based sequential integer `row` column (`1 .. N`) is synthesized so downstream drift regression and row-exclusion diagnostics remain deterministic.

---

## 3. Public API & DataFrame Schema Contract

### `isotools/config.py`
- `make_peak_filter(peak_nr: Optional[int]) -> Callable[[pd.DataFrame], pd.DataFrame]`
- `SystemConfig.sample_peak_nr: Optional[int] = None` — when set and `filter_func` is left at default, `__post_init__` binds `filter_func = make_peak_filter(sample_peak_nr)`.
- Presets `NITROGEN` (`2`), `WATER_H` (`3`), `WATER_O` (`4`), and `CARBON_13C` (`3`) expose `sample_peak_nr`.

### `isotools/readers/`
- `BaseReader(ABC)` (`isotools/readers/base.py`):
  - `read(self, source: Any, **kwargs: Any) -> pd.DataFrame`
  - `_normalize_dataframe(self, df: pd.DataFrame, source_label: str, exclude_rows: Optional[List[int]] = None, require_row: bool = True, require_peak_nr: bool = True) -> pd.DataFrame`
- `IsodatReader(BaseReader)` (`isotools/readers/isodat.py`): `.xls`/`.xlsx` reader (`require_row=True`, `require_peak_nr=True`).
- `CsvReader(BaseReader)` (`isotools/readers/csv_reader.py`): `.csv`/`.tsv`/`.txt` reader (`require_row=False`, `require_peak_nr=False`; defaults `sep="\t"` for `.tsv` when `sep is None`).
- `DataFrameReader(BaseReader)` (`isotools/readers/dataframe.py`): in-memory `pd.DataFrame` reader (`require_row=False`, `require_peak_nr=False`).

### `isotools/core.py` — `Batch`
- `Batch(filepath, config, sheet_name=0, custom_standards=None, profile=None, reader=None)` — auto-selects `CsvReader` for `.csv`/`.tsv`/`.txt` or `IsodatReader` otherwise when `reader is None`, or accepts a custom `BaseReader` instance/subclass.
- `Batch.from_dataframe(cls, df, config, custom_standards=None, profile=None, source_name="<DataFrame>") -> Batch`.

### Canonical Mapping Rules
- Header whitespace collapsed (`r"\s+" -> " "`, stripped) and matched case- and space-insensitively against `config.column_mapping` (first match per internal name wins).
- Already-canonical internal names (`sample_name`, `row`, `peak_nr`, `amount`, `comment`, `config.target_column`, `config.amplitude_column`, `area_*`, `amp_*`, `r1*`, `r3*`) are also preserved when not already mapped by `column_mapping`.

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Missing `sample_name` or `config.target_column` always raises `ValueError("Missing ESSENTIAL columns ...")`.
- `IsodatReader` still requires `row` and `peak_nr` (when declared in `column_mapping`) and records `missing_sample_rows_info` before `filter_func`.
- `DataFrameReader` raises `TypeError` if passed a non-`DataFrame` input.
- Numeric coercion runs before and after `filter_func` across `row`, `peak_nr`, `target_column`, `amplitude_column`, `amount`, `area_*`, `amp_*`, `r1*`, and `r3*`.

---

## 5. Golden Reference Example

Reading the same carbon or nitrogen sequence from `.xlsx` (`IsodatReader`), `.csv` (`CsvReader`), and an in-memory `pd.DataFrame` (`Batch.from_dataframe()`) must yield identical `get_report(round_decimals=None)` and `uncertainty_budget` outputs within `1e-12`, and all `tests/golden/` snapshots must pass unchanged.

---

## 6. Backward Compatibility & Deprecation Plan

- `isotools/utils/readers.py` keeps `import pandas as pd` (preserving existing `@patch("isotools.utils.readers.pd.read_excel")` tests) and provides `IsodatReader` via PEP 562 `__getattr__` with `DeprecationWarning` through `v0.x` (removed in `v1.0`).
- `isotools/core.py` keeps `IsodatReader` imported at module scope so `@patch("isotools.core.IsodatReader")` continues working through `v0.x`.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `SystemConfig.sample_peak_nr` and `make_peak_filter` implemented and wired into `LabProfile`.
- [x] Strictly typed `isotools/readers/` (`BaseReader`, `IsodatReader`, `CsvReader`, `DataFrameReader`) implemented.
- [x] `isotools/utils/readers.py` deprecated shim preserves all existing `@patch` tests.
- [x] `Batch(..., reader=...)` and `Batch.from_dataframe(...)` implemented and exported.
- [x] `tests/test_pluggable_readers.py` and untouched `tests/golden/` pass; `make check` exits 0.
