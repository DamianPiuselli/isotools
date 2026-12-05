# Metrological Specification: Bulk Sulfur ($\delta^{34}\text{S}$ vs. VCDT)

- **Slice ID:** `PR 1.3`
- **Target Branch:** `feat/sulfur-d34s`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Bulk sulfur ($\delta^{34}\text{S}$) measurements by EA-IRMS ($\text{SO}_2$ at m/z 64 and 66), scale normalization to VCDT, and $\text{SO}_2$ memory/carryover considerations.
- **VCDT Scale Definition:** Coplen & Krouse (1998) — VCDT is anchored by `IAEA-S-1` ($\text{Ag}_2\text{S}$) assigned $\delta^{34}\text{S}_{\text{VCDT}} \equiv -0.30\ \text{‰}$ exactly ($u = 0.0\ \text{‰}$).
- **IUPAC / IAEA / NIST / USGS Values:** Brand et al. (2014), *Pure Appl. Chem.* 86(3):425–467; Coplen & Qi (2012) for USGS42/USGS43; IAEA Reference Sheets & NIST RM 8557.

---

## 2. Mathematical Formulation & Uncertainty Convention

- **Internal Convention:** All reference material `u_true` values are $1\sigma$ ($k = 1$) standard uncertainties.
- **Scale Normalization & Propagation:** `SULFUR_34S` uses the canonical CF-IRMS pipeline (`Memory` $\rightarrow$ `Blank` $\rightarrow$ `Linearity` $\rightarrow$ `Drift` $\rightarrow$ `CalibrationStrategy` + `elemental` `%S`), with Kragten variance propagation across anchors and pre-calibration terms.
- **Stoichiometric Sulfur Mass Fractions (`mass_fraction`):**
  - $\text{Ag}_2\text{S}$ (`IAEA-S-1`, `IAEA-S-2`, `IAEA-S-3`): $32.065 / (2 \times 107.8682 + 32.065) \times 100 = 12.94\ \%\text{S}$.
  - $\text{BaSO}_4$ (`IAEA-SO-5`, `IAEA-SO-6`, `NBS-127`): $32.065 / (137.327 + 32.065 + 4 \times 15.999) \times 100 = 13.74\ \%\text{S}$.

---

## 3. Public API & DataFrame Schema Contract

### `isotools/config.py`
- `SULFUR_34S_MAPPING`: maps `"Row"`, `"Identifier 1"`, `"Identifier 2"`, `"Peak Nr"`, `"Amount"`, `"Area All"`, `"Comment"`, `"d 34S/32S" -> "d34s"`, `"R 34S/32S" -> "r34s"`, `"Ampl 64" -> "amp_64"`, `"Ampl 66" -> "amp_66"`, `"Area 64" -> "area_64"`, `"Area 66" -> "area_66"`.
- `SULFUR_34S = SystemConfig(name="Sulfur (34S)", target_column="d34s", column_mapping=SULFUR_34S_MAPPING, sample_peak_nr=2, method_precision=0.30, amplitude_column="amp_64", absolute_range=(-60.0, 60.0), scale="VCDT", element_symbol="S")`.

### `isotools/standards.py` (added to `INTERNATIONAL_STANDARDS` / `DEFAULT_STANDARDS`)

| Symbol | Canonical `name` | `d_true` (‰) | `u_true` ($1\sigma$, ‰) | `%S` | `category` | `matrix` |
|---|---|---|---|---|---|---|
| `IAEA_S1` | `IAEA-S-1` | `-0.30` | `0.0` | `12.94` | `primary` | `silver sulfide` |
| `IAEA_S2` | `IAEA-S-2` | `22.62` | `0.08` | `12.94` | `secondary` | `silver sulfide` |
| `IAEA_S3` | `IAEA-S-3` | `-32.49` | `0.08` | `12.94` | `secondary` | `silver sulfide` |
| `IAEA_SO5` | `IAEA-SO-5` | `0.49` | `0.11` | `13.74` | `secondary` | `barium sulfate` |
| `IAEA_SO6` | `IAEA-SO-6` | `-34.05` | `0.08` | `13.74` | `secondary` | `barium sulfate` |
| `NBS127_S` | `NBS-127` | `21.12` | `0.22` | `13.74` | `secondary` | `barium sulfate` |
| `USGS42_S` | `USGS42_S` | `7.84` | `0.25` | — | `secondary` | `human hair keratin` |
| `USGS43_S` | `USGS43_S` | `10.46` | `0.22` | — | `secondary` | `human hair keratin` |

### `isotools/core.py`
- `find_preferred_area_column` includes `"area_64"` in its candidate fallback list.

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Missing `area_64` raises descriptive `KeyError` / `ValueError` only when an area-dependent stage (`blank`, `linearity`, `elemental`) is explicitly invoked without `area_column` or `area_all`.
- `SULFUR_34S` supports `apply_memory_correction()` ($\text{SO}_2$ carryover) and `calibrate_elemental_composition()` (`weight_pct_S`, `u_weight_pct_S`) without special-casing.

---

## 5. Golden Reference Example

Two-point calibration with `IAEA-S-1` ($t_1 = -0.30\text{ ‰}, u_{t1} = 0.0$) measured at $r_1 = -0.50\text{ ‰}$ ($n = 2$, identical replicates $\rightarrow$ floored by `method_precision / sqrt(2) = 0.30 / sqrt(2)`) and `IAEA-S-2` ($t_2 = 22.62\text{ ‰}, u_{t2} = 0.08$) measured at $r_2 = 21.40\text{ ‰}$ ($n = 2$, identical replicates):

- Slope: $m = (21.40 - (-0.50)) / (22.62 - (-0.30)) = 21.90 / 22.92$
- Intercept: $b = -0.50 - m \times (-0.30)$
- Unknown sample measured at $r_s = 10.45\text{ ‰}$ ($n = 2$, `[-, -]` with SD $= 0.0$, floored at $u_{\text{meas}} = 0.30 / \sqrt{2}$):
  - $\delta^{34}\text{S}_{\text{corr}} = (10.45 - b) / m = 11.16\text{ ‰}$ (exact: $-0.30 + 22.92 \times 10.95 / 21.90 = 11.16\text{ ‰}$)
  - Exact analytical Kragten variance: sample repeatability + anchor SEM + `IAEA-S-2` certificate $u_{t2} = 0.08\text{ ‰}$ scaled by $(11.16 - (-0.30)) / 22.92 = 0.50$.

---

## 6. Backward Compatibility & Deprecation Plan

- Purely additive feature slice; zero breaking changes to existing isotope systems or `tests/golden/`.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `SULFUR_34S` config and `"area_64"` fallback implemented.
- [x] All 8 certified VCDT standards added to `INTERNATIONAL_STANDARDS` / `DEFAULT_STANDARDS` and exported.
- [x] `tests/test_sulfur.py` covers worked 2-point Kragten check, $\text{SO}_2$ memory, `%S`, multi-point calibration, QC trueness, and Excel/HTML reports.
- [x] `docs/managing_standards.md`, `BACKLOG.md`, and `file_structure.md` synced; `make check` exits 0.
