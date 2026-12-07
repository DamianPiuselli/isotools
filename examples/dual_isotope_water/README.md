# Showcase 01 — Dual-Isotope Water ($\delta^2\text{H}$ & $\delta^{18}\text{O}$) Workflow

End-to-end TC/EA-IRMS water isotope workflow demonstrating external TOML `LabProfile` loading, linear drift correction, automated anomaly triage, multi-point VSMOW-SLAP normalization with Welch-Satterthwaite expanded uncertainty ($U = k \cdot u_c$), $d\text{-excess}$ propagation, and GMWL/LMWL visualization.

## Features Demonstrated
- External [`examples/profiles/lih_profile.toml`](../profiles/lih_profile.toml) working standards and HTML branding
- `IsodatReader` multi-sheet workbook ingestion (`2H.wke`, `18O.wke`)
- Linear drift evaluation and removal (`DriftStage`)
- Triage of low-amplitude drops (`row 22`), double-drop area anomalies (`row 30`), and replicate spikes (`row 16`)
- `MultiPointLinear` calibration with Kragten variance budgets (`batch.uncertainty_budget`) and $\chi^2$ lack-of-fit diagnostics
- Standalone offline HTML single/dual-isotope dashboards (`Synthetic_Water_Dual_Isotope_Report.html`) and multi-sheet ISO 17025 Excel workbooks

## Run

```bash
uv run python examples/dual_isotope_water/process_and_report_water.py
```

*(Note: `synthetic_water_sequence.xlsx` is preserved unmodified because it serves as the input oracle for `tests/golden/test_golden_pipelines.py`.)*
