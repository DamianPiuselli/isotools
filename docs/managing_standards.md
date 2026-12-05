# Managing Standards

One of the most tedious parts of IRMS data processing is matching raw sample identifiers from the mass spectrometer sequence (e.g., `KN032`, `BSAS`, `8541`, `ac benzoico`) to their certified reference values. `isotools` automates this through a built-in standards registry and case-insensitive alias system.

## Built-in Standards Registry

`isotools` comes pre-loaded with certified international IAEA, USGS, and NIST reference materials in `isotools.standards` (`INTERNATIONAL_STANDARDS` / `DEFAULT_STANDARDS`). Lab-specific working standards belong in external TOML `LabProfile` configurations (legacy built-in working standards remain available with a `DeprecationWarning` through `v0.x` and will be removed in `v1.0`):

All built-in `u_true` values follow the strict $1\sigma$ ($k=1$) standard uncertainty convention; primary scale-defining anchors (`VSMOW_H/O`, `SLAP_H/O`, `NBS19_C`, and `USGS32` at +180 ‰) carry $u_{\text{true}} = 0.0\ \text{‰}$ by scale definition.

### 1. Nitrogen ($\delta^{15}\text{N}$ vs. AIR-N2, `target_column="d15n"`)
-   **Nitrates & Ammonium Salts (with %N `mass_fraction`):**
    -   `USGS32` (+180.0 ‰, 13.85 %N)
    -   `USGS34` (-1.8 ‰, 13.85 %N)
    -   `USGS35` (+2.7 ‰, 16.47 %N)
    -   `IAEA_N1` (`IAEA-N-1`, +0.4 ‰, 21.20 %N)
    -   `IAEA_N2` (`IAEA-N-2`, +20.3 ‰, 21.20 %N)
    -   `IAEA_NO3` (`IAEA-NO-3`, +4.7 ‰, 13.85 %N)
-   **Organic & Amino Acid Standards (with %N `mass_fraction`):**
    -   `IAEA600_N` (`IAEA-600_N`, Caffeine, +1.0 ‰, 28.85 %N)
    -   `USGS40_N` (L-glutamic acid, -4.52 ‰, 9.52 %N)
    -   `USGS41A_N` (`USGS41a_N`, L-glutamic acid enriched, +47.55 ‰, 9.52 %N)
    -   `USGS61_N` (-2.87 ‰), `USGS62_N` (+20.17 ‰), `USGS63_N` (+37.83 ‰) (Caffeines, 28.85 %N)
    -   `ACETANILIDE_N` (`Acetanilide_N`, +1.18 ‰, 10.36 %N, lot-specific working standard)

### 2. Water Hydrogen ($\delta^{2}\text{H}$ vs. VSMOW-SLAP, `target_column="d2h"`)
-   **Primary Scale-Defining & International Reference Waters:** `VSMOW_H` (0.0 ‰), `SLAP_H` (-428.0 ‰), `VSMOW2_H` (0.0 ‰), `SLAP2_H` (-427.5 ‰), `GISP_H` (-189.5 ‰), `USGS45_H` (-10.3 ‰), `USGS46_H` (-235.8 ‰), `USGS47_H` (-150.2 ‰), `USGS48_H` (-2.0 ‰)
-   **Laboratory Working Standards (LIH; override via `register_standard()` for external labs):** `MAR_H` (`Mar_H`, -0.49 ‰), `BUENOS_AIRES_H` (`Buenos Aires_H`, -36.92 ‰), `MENDOZA_H` (`Mendoza_H`, -72.07 ‰), `ANTARTIDA_H` (`Antartida_H`, -94.89 ‰)

### 3. Water Oxygen ($\delta^{18}\text{O}$ vs. VSMOW-SLAP, `target_column="d18o"`)
-   **Primary Scale-Defining & International Reference Waters:** `VSMOW_O` (0.0 ‰), `SLAP_O` (-55.5 ‰), `VSMOW2_O` (0.0 ‰), `SLAP2_O` (-55.5 ‰), `GISP_O` (-24.76 ‰), `USGS45_O` (-2.238 ‰), `USGS46_O` (-29.80 ‰), `USGS47_O` (-19.80 ‰), `USGS48_O` (-2.224 ‰)
-   **Laboratory Working Standards (LIH; override via `register_standard()` for external labs):** `MAR_O` (`Mar_O`, -0.027 ‰), `BUENOS_AIRES_O` (`Buenos Aires_O`, -5.442 ‰), `MENDOZA_O` (`Mendoza_O`, -11.362 ‰), `ANTARTIDA_O` (`Antartida_O`, -12.78 ‰)

### 4. Carbon ($\delta^{13}\text{C}$ vs. VPDB, `target_column="d13c"`)
-   **Carbonates, Graphites & Sugars (with %C `mass_fraction`):**
    -   `NBS19_C` (`NBS19`, +1.95 ‰, 12.00 %C)
    -   `NBS18_C` (`NBS18`, -5.014 ‰, 12.00 %C)
    -   `IAEA603_C` (`IAEA-603`, +2.46 ‰, 12.00 %C)
    -   `IAEA_CH6` (`IAEA-CH-6`, Sucrose, -10.449 ‰, 42.10 %C)
    -   `NIST8541` (USGS24 Graphite, -16.05 ‰, 100.0 %C)
    -   `SRM1649A` (`1649a`, Urban Dust, -25.60 ‰ consensus, 17.68 ± 0.19 %C certified)
-   **Organic & Amino Acid Standards (with %C `mass_fraction`):**
    -   `IAEA600_C` (`IAEA-600_C`, Caffeine, -27.771 ‰, 49.48 %C)
    -   `IAEA601_C` (`IAEA-601_C`, Benzoic acid, -28.81 ‰ IAEA information value, 68.85 %C)
    -   `USGS40_C` (L-glutamic acid, -26.39 ‰, 40.82 %C)
    -   `USGS41A_C` (`USGS41a_C`, L-glutamic acid enriched, +36.55 ‰, 40.82 %C)
    -   `USGS61_C` (-35.05 ‰), `USGS62_C` (-14.79 ‰), `USGS63_C` (-1.17 ‰) (Caffeines, 49.48 %C)
    -   `BENZOIC_ACID_C` (`Benzoic Acid` / `ac benzoico`, -28.80 ‰, 68.85 %C, lot-specific working standard)
    -   `ACETANILIDE_C` (`Acetanilide_C`, -29.53 ‰, 71.09 %C, lot-specific working standard)

### 5. Sulfur ($\delta^{34}\text{S}$ vs. VCDT, `target_column="d34s"`)
-   **Primary Scale-Defining & Silver Sulfide Standards (with %S `mass_fraction`):**
    -   `IAEA_S1` (`IAEA-S-1`, $\text{Ag}_2\text{S}$, -0.30 ‰ exact by definition, 12.94 %S)
    -   `IAEA_S2` (`IAEA-S-2`, $\text{Ag}_2\text{S}$, +22.62 ± 0.08 ‰, 12.94 %S)
    -   `IAEA_S3` (`IAEA-S-3`, $\text{Ag}_2\text{S}$, -32.49 ± 0.08 ‰, 12.94 %S)
-   **Barium Sulfate & Organic Keratin Standards:**
    -   `IAEA_SO5` (`IAEA-SO-5`, $\text{BaSO}_4$, +0.49 ± 0.11 ‰, 13.74 %S)
    -   `IAEA_SO6` (`IAEA-SO-6`, $\text{BaSO}_4$, -34.05 ± 0.08 ‰, 13.74 %S)
    -   `NBS127_S` (`NBS-127`, $\text{BaSO}_4$, +21.12 ± 0.22 ‰, 13.74 %S)
    -   `USGS42_S` (Tibetan human hair keratin, +7.84 ± 0.25 ‰)
    -   `USGS43_S` (Indian human hair keratin, +10.46 ± 0.22 ‰)

## The `ReferenceMaterial` Model

Each `ReferenceMaterial` is defined with:
-   `name`: The canonical identifier (e.g., `"USGS40_C"`).
-   `d_true`: Certified delta value ($\text{‰}$).
-   `u_true`: Certified $1\sigma$ standard uncertainty ($\text{‰}$).
-   `aliases`: List of alternative names recognized in raw sequence files.
-   `target_column`: Associated isotope target column (`"d15n"`, `"d2h"`, `"d18o"`, `"d13c"`), allowing `get_standard()` to disambiguate dual-isotope standards that share aliases (such as `"USGS40"`, `"IAEA-600"`, `"VSMOW2"`, or `"Mar"`).
-   `mass_fraction`: Optional elemental weight percentage (e.g., `40.82` for `40.82 %C` in USGS40) used by `batch.calibrate_elemental_composition()`.
-   `u_mass_fraction`: Optional $1\sigma$ uncertainty on `mass_fraction`.
-   `category`: Reference material tier (`"primary"`, `"secondary"`, or `"working"`).
-   `matrix`: Chemical/matrix form (e.g., `"water"`, `"calcite"`, `"caffeine"`, `"L-glutamic acid"`).
-   `scale`: International scale identifier (e.g., `"AIR-N2"`, `"VSMOW-SLAP"`, `"VPDB"`).
-   `citation`: Certificate or literature source.
-   `lot`: Optional lot identifier for laboratory working standards.

## Aliasing and Matching

When you register standards on a `Batch` (e.g., `batch.set_anchors(["USGS40", "USGS41a"])` or passing `ReferenceMaterial` objects directly), `isotools` resolves each name against the registry for the batch's `config.target_column`. During processing, `ReferenceMaterial.matches()` performs a case-insensitive, whitespace-trimmed lookup against the standard's canonical `name` and all of its `aliases`, grouping all matching rows under the canonical name.

## Roles of Standards in a Batch

A reference material can play three distinct roles in a `Batch`:

1.  **Anchors (`batch.set_anchors`):** Used to fit the calibration curve (`SinglePointOffset`, `TwoPointLinear`, or `MultiPointLinear`).
2.  **Controls (`batch.set_controls`):** Treated as unknowns during calibration. Afterward, `batch.qaqc` compares their calibrated mean against `d_true` to evaluate analytical **bias (trueness)** and verify normalized error compliance ($E_n \le 1.0$, `Within_Unc`).
3.  **Drift Monitors (`batch.set_drift_monitors`):** Replicates of a homogeneous standard spaced throughout the sequence used by `batch.check_drift()` and `batch.apply_drift_correction()` to quantify and remove temporal instrument drift. In `batch.summary` and `batch.report`, drift monitors are automatically grouped and reported under their resolved canonical standard name.

Both string identifiers (e.g., `"USGS34"`) and instantiated `ReferenceMaterial` objects can be passed directly to `batch.set_anchors()`, `batch.set_controls()`, and `batch.set_drift_monitors()`.

## Adding Custom Standards

You can register your own internal laboratory standards using `ReferenceMaterial` and `register_standard()`:

```python
from isotools import ReferenceMaterial, register_standard

my_std = ReferenceMaterial(
    name="Lab-Soil-1",
    d_true=-25.40,
    u_true=0.08,
    aliases=["soil1", "inhouse_soil"],
    target_column="d13c",
    mass_fraction=3.45,
    u_mass_fraction=0.05,
)

register_standard(my_std)
```

Once registered, `"Lab-Soil-1"` (and its aliases `"soil1"`, `"inhouse_soil"`) can be passed directly to `batch.set_anchors()`, `batch.set_controls()`, or `batch.set_drift_monitors()`.

### Batch-Local Custom Standards (`custom_standards`)

To keep project-specific or temporary reference materials isolated without modifying the global registry (`DEFAULT_STANDARDS`), pass them directly when initializing a `Batch`:

```python
from isotools import Batch, NITROGEN

batch = Batch("sequence.xls", config=NITROGEN, custom_standards=[my_std])
```

Batch-local `custom_standards` take precedence over global `DEFAULT_STANDARDS` when resolving anchors, controls, drift monitors, or substance names within that `Batch` instance.

## External Laboratory Profiles (TOML `LabProfile`)

To keep laboratory-specific working standards, method repeatability estimates, peak numbers, blank names, and report branding cleanly separated from the library core, define a TOML `LabProfile` (see [`examples/profiles/example_lab_profile.toml`](../examples/profiles/example_lab_profile.toml) and [`examples/profiles/lih_profile.toml`](../examples/profiles/lih_profile.toml)):

```python
from isotools import CARBON_13C, Batch, LabProfile, MultiPointLinear

profile = LabProfile.from_toml("examples/profiles/lih_profile.toml")
batch = Batch("sequence.xlsx", config=CARBON_13C, profile=profile)
batch.apply_blank_correction()  # resolves blank_identifier from profile
batch.set_anchors(["NIST8541", "Benzoic Acid"])
batch.process(MultiPointLinear())
batch.save_html_report("report.html")  # applies lab_name and logo_path from profile
```
