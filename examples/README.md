# `isotools` Worked Showcases (`examples/`)

Self-contained end-to-end showcases demonstrating every major analytical workflow and FIRMS 3rd Edition metrology module in **isotools**. Run all 5 showcases from the repository root with:

```bash
make examples
```

| Showcase | Workflow & Features Covered | Primary Outputs |
| :--- | :--- | :--- |
| [01 — Dual-Isotope Water](dual_isotope_water/README.md) | `LabProfile` TOML ([`lih_profile.toml`](profiles/lih_profile.toml)), multi-sheet `IsodatReader`, linear drift, anomaly triage, `MultiPointLinear`, Welch-Satterthwaite $U$, $d\text{-excess}$, offline HTML/Excel | `Synthetic_Water_Dual_Isotope_Report.html`, `.xlsx` |
| [02 — Solid EA C/N & Stoichiometry](solid_ea_cn_stoichiometry/README.md) | `CsvReader`, `BlankStage`, `LinearityStage`, `%C`/`%N` elemental calibration, `join_metadata()`, `propagate_monte_carlo()`, atomic $\text{C/N}$ dual HTML report | `Solid_EA_Dual_CN_Report.html`, `Solid_EA_13C_Report.xlsx`, `Solid_EA_15N_Report.xlsx` |
| [03 — Varying-Mass Blank, Quadratic Drift & York](varying_mass_york_and_drift/README.md) | `IndirectBlankStage` (Ohlsson & Wallmark), `QuadraticDriftStage`, errors-in-variables `YorkLinear`, PIT matrix alert | `Indirect_York_15N_Report.html`, `Indirect_York_15N_Report.xlsx` |
| [04 — Bulk Sulfur ($\delta^{34}\text{S}$ vs. VCDT)](sulfur_vcdt_workflow/README.md) | `SULFUR_34S` (`m/z 64/66`), VCDT standards (`IAEA-S-1/2/3`, `IAEA-SO-5`), `MemoryStage`, `%S`, `WeightedLinear` | `Sulfur_34S_Report.html`, `Sulfur_34S_Report.xlsx` |
| [05 — Longitudinal QA/QC & Metrology](longitudinal_qaqc_and_metrology/README.md) | `QualityControlLog`, Westgard multi-rules, tabular CUSUM HTML, Nordtest top-down $U$, homogeneity ANOVA, Cochran/Grubbs/Dixon $Q$, PT scoring (`Homogeneity` & `PT_Scores` Excel sheets) | `QAQC_Shewhart_Dashboard.html`, `QAQC_CUSUM_Dashboard.html`, `Metrology_QAQC_Report.xlsx` |

Laboratory TOML profile templates and branding assets live in [`examples/profiles/`](profiles/example_lab_profile.toml).
