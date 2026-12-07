# Migrating from `v0.1.0` to `v1.0` Patterns

All existing `v0.1.0` imports, defaults, and working-standard lookups continue to operate with `DeprecationWarning` notices throughout `v0.x` before removal on the final `v1.0` release tag. Follow this guide to eliminate deprecation warnings and adopt multi-lab `v1.0` workflows cleanly.

---

## Summary of Changes

| Pattern in `v0.1.0` | Recommended `v1.0` Replacement | Notes |
| :--- | :--- | :--- |
| Built-in LIH standards (`Mar_H`, `Buenos Aires_O`, `Benzoic Acid`, `Acetanilide_C`, ...) | Load a TOML `LabProfile` via `LabProfile.from_toml(...)` or pass `custom_standards=[...]` to `Batch(...)` | Core `DEFAULT_STANDARDS` now contains international IAEA/USGS/NIST RMs only. See [`examples/profiles/lih_profile.toml`](../examples/profiles/lih_profile.toml). |
| `from isotools.utils.readers import IsodatReader` | `from isotools import IsodatReader` or `from isotools.readers import IsodatReader` | `isotools/utils/readers.py` forwards with `DeprecationWarning` during `v0.x`. |
| `batch.apply_blank_correction()` (no argument) | `batch.apply_blank_correction("Tin_Blank")` or configure `blank_identifier` in a `LabProfile` | Implicit `'bco cap'` fallback emits a `DeprecationWarning` during `v0.x`. |
| `batch.get_report()` columns (`corrected_*`, `combined_uncertainty`, `count`) | Now also includes `expanded_uncertainty`, `coverage_factor`, `eff_dof` by default | Pass `batch.get_report(include_expanded=False)` if downstream code expects the exact `v0.1.0` column list. |
| Reading `.csv`/`.tsv` via manual `pandas.read_csv` | `Batch("file.csv", config=...)` or `Batch.from_dataframe(df, config=...)` | Auto-selects `CsvReader` or `DataFrameReader`. |

---

## Side-by-Side Example

### Legacy `v0.1.0` Style (emits `DeprecationWarning`)

```python
from isotools import Batch, WATER_O, MultiPointLinear
from isotools.utils.readers import IsodatReader

batch = Batch("water_run.xlsx", config=WATER_O, sheet_name="18O.wke")
batch.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])
batch.set_drift_monitors(["Buenos Aires_O"])
batch.apply_drift_correction("Buenos Aires_O")
batch.process(MultiPointLinear())
```

### Updated `v1.0` Multi-Lab Style (zero warnings)

```python
from isotools import WATER_O, Batch, LabProfile, MultiPointLinear

profile = LabProfile.from_toml("examples/profiles/lih_profile.toml")

batch = Batch("water_run.xlsx", config=WATER_O, sheet_name="18O.wke", profile=profile)
batch.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])
batch.set_drift_monitors(["Buenos Aires_O"])
batch.apply_drift_correction("Buenos Aires_O", method="linear")
batch.process(MultiPointLinear())

# Default report now includes Welch-Satterthwaite expanded uncertainty U = k * u_c:
print(batch.report)

# Opt out of expanded columns when comparing against legacy scripts:
legacy_cols_df = batch.get_report(round_decimals=None, include_expanded=False)
```
