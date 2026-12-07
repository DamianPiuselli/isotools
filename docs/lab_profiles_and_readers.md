# Laboratory Profiles & Pluggable Data Ingestion

**isotools** cleanly separates **certified international reference materials** and **instrument processing math** from laboratory-specific working standards, method repeatabilities, peak-selection rules, and report branding.

This separation allows multiple laboratories—or multiple instruments within the same laboratory—to share one codebase while maintaining explicit, version-controlled TOML configuration files.

---

## 1. TOML Laboratory Profiles (`LabProfile`)

A laboratory profile is a standard `.toml` file loaded with `LabProfile.from_toml(path)` (using Python's standard-library `tomllib` on Python 3.11+ or `tomli` on Python 3.10). Complete working examples live in [`examples/profiles/example_lab_profile.toml`](../examples/profiles/example_lab_profile.toml) and [`examples/profiles/lih_profile.toml`](../examples/profiles/lih_profile.toml).

### TOML Schema Overview

```toml
[lab]
name = "Example Stable Isotope Laboratory"
short_name = "ESIL"
logo_path = "assets/lab_logo.png"          # Resolved relative to this .toml file
default_blank_identifier = "Tin_Blank"     # Fallback capsule/system blank label

[systems.d15n]                             # Key matches target_column, system name, or element symbol
method_precision = 0.12                    # 1-sigma repeatability floor
sample_peak_nr = 2                         # Peak Nr kept by peak filter
blank_identifier = "Tin_Blank"             # Optional system-specific blank label
absolute_range = [-20.0, 50.0]             # Optional plausibility alert bounds
amplitude_column = "amp_28"                # Optional intensity column override

[systems.d34s]
method_precision = 0.25
sample_peak_nr = 2
blank_identifier = "V2O5_Blank"

[[standards]]
name = "Lab_Water_1_H"
d_true = -12.50
u_true = 0.80                              # Strict 1-sigma (k = 1) uncertainty
aliases = ["LW1", "LabWater1"]
target_column = "d2h"
category = "working"                       # "primary", "secondary", or "working"
matrix = "water"
scale = "VSMOW-SLAP"
lot = "Batch-2025-01"
citation = "Internal calibration vs. VSMOW2 and SLAP2"
```

### Applying Profiles to a `Batch`

```python
from isotools import NITROGEN, Batch, LabProfile, TwoPointLinear

profile = LabProfile.from_toml("examples/profiles/example_lab_profile.toml")

batch = Batch("run.xlsx", config=NITROGEN, profile=profile)
batch.apply_blank_correction()  # Uses [systems.d15n].blank_identifier -> "Tin_Blank"
batch.set_anchors(["USGS40", "USGS41a"])
batch.process(TwoPointLinear())
batch.save_html_report("report.html")  # Uses profile.name and profile.logo_path
```

Key guarantees of `LabProfile`:

1. **Non-destructive config overrides:** `profile.apply_to_config(config)` returns a modified copy (`dataclasses.replace`) of `NITROGEN`, `WATER_H`, `WATER_O`, `CARBON_13C`, or `SULFUR_34S` without mutating global presets. When `sample_peak_nr` is overridden, `filter_func` is rebuilt automatically via `make_peak_filter(sample_peak_nr)`.
2. **Scoped working standards:** `profile.standards` are attached directly to `batch.custom_standards` without modifying process-global `DEFAULT_STANDARDS`.
3. **Validation on load:** `SystemProfileOverride` rejects negative `method_precision`, `sample_peak_nr < 1`, or malformed `absolute_range` bounds at load time.

### Resolution Priority Order

- **Standards (`get_standard`):**
  1. Batch-local `custom_standards=[...]` passed to `Batch(...)`
  2. `profile.standards` from the active `LabProfile`
  3. Global `DEFAULT_STANDARDS` (international IAEA / USGS / NIST materials + `register_standard()`)
  4. Deprecated legacy `v0.x` working defaults (emitting a `DeprecationWarning` during `v0.x`)
- **Blank identifiers (`apply_blank_correction`):**
  1. Explicit `blank_identifier="..."` argument
  2. `[systems.<target_column>].blank_identifier`
  3. `[lab].default_blank_identifier`
  4. Deprecated `"bco cap"` fallback (`DeprecationWarning` during `v0.x`)
- **HTML Branding (`save_html_report` / `generate_dual_isotope_html_report`):**
  1. Explicit `lab_name=...` / `logo_path=...` arguments
  2. `profile.name` / `profile.logo_path`
  3. Omitted cleanly when unconfigured

---

## 2. Pluggable Sequence Readers (`isotools.readers`)

`Batch` decouples file parsing from isotope math using pluggable subclasses of `BaseReader`:

| Reader | Default Trigger | Purpose |
| :--- | :--- | :--- |
| `IsodatReader` | `.xls`, `.xlsx` (default) | Reads Thermo Isodat Excel sheets, strips whitespace headers, filters ref peaks via `config.filter_func`, and tracks missing sample peak rows prior to filtering. |
| `CsvReader` | `.csv`, `.tsv`, `.txt` | Auto-detects comma vs. tab delimiters (or explicit `sep=`), supports both vendor headers (`d 15N/14N`) and canonical internal names (`d15n`), and synthesizes sequential `row` IDs when absent. |
| `DataFrameReader` | `Batch.from_dataframe(df, ...)` | Validates and normalizes an in-memory `pandas.DataFrame` non-destructively without writing temporary files. |

### Examples

```python
from isotools import CARBON_13C, NITROGEN, Batch, CsvReader

# Auto-detected from extension (.csv / .tsv)
batch_csv = Batch("ea_nitrogen.csv", config=NITROGEN)

# Explicit reader override (e.g., semicolon-delimited text export)
batch_semi = Batch("ea_carbon.txt", config=CARBON_13C, reader=CsvReader(CARBON_13C, sep=";"))

# Directly from an in-memory DataFrame
batch_df = Batch.from_dataframe(my_df, config=NITROGEN)
```

### Writing a Custom Vendor Reader (`BaseReader`)

Subclasses parse an external format into a `pandas.DataFrame` and call `self._normalize_dataframe(...)` to inherit header cleanup, column mapping, missing-peak detection, numeric coercion, and row exclusions:

```python
import pandas as pd
from isotools import Batch, NITROGEN
from isotools.readers import BaseReader


class CustomInstrumentReader(BaseReader):
    def read(self, source, **kwargs) -> pd.DataFrame:
        raw_df = pd.read_csv(source, comment="#")
        return self._normalize_dataframe(
            raw_df,
            source_label=str(source),
            exclude_rows=kwargs.get("exclude_rows"),
            require_row=True,
            require_peak_nr=False,
        )


batch = Batch("custom_export.dat", config=NITROGEN, reader=CustomInstrumentReader)
```

### Customizing Peak Filtering (`sample_peak_nr` & `make_peak_filter`)

Each `SystemConfig` binds `make_peak_filter(sample_peak_nr)` by default (`2` for N/S, `3` for 2H/13C, `4` for 18O). If an instrument method emits sample peaks at a different `Peak Nr`, either set `sample_peak_nr` in your `LabProfile` TOML or instantiate a custom `SystemConfig`:

```python
from dataclasses import replace
from isotools import CARBON_13C, make_peak_filter

custom_carbon = replace(CARBON_13C, sample_peak_nr=4, filter_func=make_peak_filter(4))
```
