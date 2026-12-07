# Showcase 05 — Longitudinal QA/QC, Homogeneity ANOVA, Outliers & Proficiency Testing

Demonstrates the full FIRMS 3rd Edition / ISO 13528 / Nordtest TR 537 metrology & longitudinal QA/QC suite:
- 22-run `QualityControlLog` step-shift campaign evaluated with Shewhart, Westgard multi-rules (`1_2s`, `1_3s`, `2_2s`, `R_4s`, `4_1s`, `7_x`), and tabular CUSUM charts (`QAQC_Shewhart_Dashboard.html`, `QAQC_CUSUM_Dashboard.html`)
- Nordtest TR 537 top-down reproducibility + bias uncertainty estimation (`compute_top_down_uncertainty`)
- ISO 13528 one-way homogeneity ANOVA (`test_homogeneity_anova`) and sampling quadrature (`combine_sampling_uncertainty`)
- Classical small-sample outlier tests (`cochran_test`, `grubbs_test`, `dixon_q_test`)
- ISO 13528 PT scoring (`evaluate_pt_table`) exported directly into an Excel audit workbook (`Homogeneity` & `PT_Scores` tabs in `Metrology_QAQC_Report.xlsx`)

## Run

```bash
uv run python examples/longitudinal_qaqc_and_metrology/run_showcase.py
```
