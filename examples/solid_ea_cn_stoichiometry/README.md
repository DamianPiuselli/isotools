# Showcase 02 — Solid EA-IRMS ($\delta^{13}\text{C}$ & $\delta^{15}\text{N}$) & Elemental $\text{C/N}_{\text{atomic}}$

Demonstrates CSV ingestion (`CsvReader`), direct empty-capsule blank subtraction (`BlankStage`), intensity linearity (`LinearityStage`), elemental `%C` and `%N` calibration, external sample metadata joining (`join_metadata()`), GUM-S1 Monte Carlo validation (`propagate_monte_carlo()`), and paired C/N stoichiometry HTML reporting.

## Features Demonstrated
- Auto-detected CSV ingestion (`solid_ea_carbon.csv`, `solid_ea_nitrogen.csv`)
- Direct empty-capsule blank + varying-mass linearity correction (`IAEA-600`)
- `%C` and `%N` weight-percent calibration (`weight_pct_C`, `weight_pct_N`) and propagated atomic `C/N` ratio
- Side-by-side comparison of Kragten vs. 5,000-trial Monte Carlo uncertainties
- Dual-isotope HTML dashboard (`Solid_EA_Dual_CN_Report.html`) and Excel audit workbooks

## Run

```bash
uv run python examples/solid_ea_cn_stoichiometry/run_showcase.py
```
