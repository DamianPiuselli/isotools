"""
Showcase 05 — Longitudinal QA/QC (Shewhart, Westgard, CUSUM, Nordtest) & Metrology Suite

Demonstrates:
1. Building a 22-run longitudinal QualityControlLog CSV with a 10-run stable baseline
   followed by a +1.5 sigma step shift.
2. Evaluating Westgard rules (`evaluate_westgard_rules`), tabular CUSUM (`compute_cusum`),
   Nordtest TR 537 top-down uncertainty (`compute_top_down_uncertainty`), and exporting
   interactive standalone Shewhart & CUSUM HTML dashboards.
3. Evaluating ISO 13528 Homogeneity ANOVA (`test_homogeneity_anova`), Cochran/Grubbs/Dixon Q
   classical outlier tests, and ISO 13528 Proficiency Testing scores (`evaluate_pt_table`),
   and exporting an Excel workbook with `Homogeneity` and `PT_Scores` audit worksheets.
"""

from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd

from isotools import (
    NITROGEN,
    Batch,
    QualityControlLog,
    TwoPointLinear,
    cochran_test,
    combine_sampling_uncertainty,
    compute_top_down_uncertainty,
    dixon_q_test,
    evaluate_pt_table,
    grubbs_test,
    test_homogeneity_anova,
)

EXAMPLE_DIR = Path(__file__).resolve().parent


def _build_qc_csv(csv_path: Path, seed: int = 42) -> QualityControlLog:
    rng = np.random.default_rng(seed)
    true_val = 1.00
    base_sd = 0.08
    base_noise = rng.normal(0.0, base_sd * 0.35, size=10)
    base_noise -= np.mean(base_noise)
    vals = np.concatenate(
        [
            true_val + base_noise,
            true_val + 1.5 * base_sd + rng.normal(0.0, base_sd * 0.25, size=12),
        ]
    )
    n = len(vals)
    u_c = 0.05
    u_true = 0.04
    df = pd.DataFrame(
        {
            "timestamp": [f"2026-03-{i + 1:02d}T10:00:00" for i in range(n)],
            "filename": [f"seq_{i + 1:02d}.xls" for i in range(n)],
            "acquisition_date": [f"2026-03-{i + 1:02d}" for i in range(n)],
            "system_name": ["Nitrogen (N2)"] * n,
            "target_column": ["d15n"] * n,
            "scale": ["AIR-N2"] * n,
            "standard_name": ["IAEA-600"] * n,
            "true_value": [true_val] * n,
            "u_true": [u_true] * n,
            "measured_value": vals,
            "combined_uncertainty": [u_c] * n,
            "bias": vals - true_val,
            "en_score": np.abs(vals - true_val) / (2.0 * np.sqrt(u_c**2 + u_true**2)),
            "within_unc": np.abs(vals - true_val) <= (2.0 * np.sqrt(u_c**2 + u_true**2)),
        }
    )
    df.to_csv(csv_path, index=False)
    return QualityControlLog(str(csv_path))


def run(output_dir: Optional[Path] = None) -> Dict[str, Path]:
    """Executes the longitudinal QA/QC, homogeneity ANOVA, outlier, and PT scoring showcase."""
    out_dir = Path(output_dir) if output_dir is not None else EXAMPLE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    qc_csv = out_dir / "qc_campaign_log.csv"
    qc_log = _build_qc_csv(qc_csv)

    westgard_df = qc_log.evaluate_westgard_rules("IAEA-600", target_value=1.00, target_sd=0.08)
    cusum_df = qc_log.compute_cusum("IAEA-600", target_value=1.00, target_sd=0.08, k_slack=0.5, h_limit=5.0)
    top_down = compute_top_down_uncertainty(qc_log, "IAEA-600", target_column="d15n", k=2.0)

    print("=== Westgard First Shift Alerts ===")
    print(westgard_df[westgard_df["status"] != "OK"][["filename", "z_score", "rules_triggered", "status"]])
    print("\n=== CUSUM Out-of-Control Points ===")
    print(cusum_df[cusum_df["out_of_control"]][["filename", "cusum_pos", "cusum_neg"]])
    print(
        f"\nNordtest Top-Down u_c = {top_down.u_combined:.4f} ‰, "
        f"Expanded U (k={top_down.coverage_factor}) = {top_down.expanded_uncertainty:.4f} ‰"
    )

    shewhart_html = out_dir / "QAQC_Shewhart_Dashboard.html"
    cusum_html = out_dir / "QAQC_CUSUM_Dashboard.html"
    qc_log.save_shewhart_html("IAEA-600", str(shewhart_html), target_column="d15n", offline=True)
    qc_log.save_cusum_html("IAEA-600", str(cusum_html), target_value=1.00, target_sd=0.08, offline=True)

    # Homogeneity ANOVA + outlier screening + PT scoring
    rng = np.random.default_rng(7)
    bottle_data = -15.0 + rng.normal(0.0, 0.08, size=(10, 1)) + rng.normal(0.0, 0.04, size=(10, 2))
    hom_res = test_homogeneity_anova(bottle_data, sigma_pt=0.30, criterion="iso13528")
    u_total = combine_sampling_uncertainty(0.06, u_sampling=0.05, u_homogeneity=hom_res.u_bb)
    print(f"\nHomogeneity u_bb = {hom_res.u_bb:.4f} ‰ (sufficient: {hom_res.is_sufficiently_homogeneous})")
    print(f"Combined total uncertainty (analytical + sampling + u_bb) = {u_total:.4f} ‰")

    cochran_res = cochran_test(
        [
            [10.0, 10.1, 9.9, 10.0],
            [10.1, 10.2, 10.0, 10.1],
            [10.0, 13.8, 6.2, 10.1],
            [9.9, 10.0, 9.8, 9.9],
        ]
    )
    grubbs_res = grubbs_test([10.0, 10.1, 9.9, 10.05, 14.5])
    dixon_res = dixon_q_test([10.0, 10.1, 10.05, 10.15, 12.6])
    print(f"Cochran outlier group index: {cochran_res.flagged_index} (C={cochran_res.statistic:.3f})")
    print(f"Grubbs outlier index: {grubbs_res.flagged_index} (G={grubbs_res.statistic:.3f})")
    print(f"Dixon Q outlier index: {dixon_res.flagged_index} (Q={dixon_res.statistic:.3f})")

    pt_input = pd.DataFrame(
        {
            "sample_name": ["PT-Soil-1", "PT-Water-2", "PT-Sediment-3"],
            "x_lab": [10.12, 10.48, 10.72],
            "x_pt": [10.00, 10.00, 10.00],
            "sigma_pt": [0.20, 0.20, 0.20],
            "u_lab": [0.09, 0.12, 0.14],
            "u_pt": [0.05, 0.06, 0.05],
        }
    )
    pt_scores = evaluate_pt_table(pt_input)
    print("\n=== ISO 13528 PT Scores ===\n", pt_scores[["sample_name", "z_score", "en_score", "z_classification"]])

    # Pair with a sample run workbook holding Homogeneity & PT_Scores audit worksheets
    sample_df = pd.DataFrame(
        [
            {"row": 1, "sample_name": "USGS40", "peak_nr": 2, "d15n": -4.52, "amp_28": 1500.0},
            {"row": 2, "sample_name": "USGS40", "peak_nr": 2, "d15n": -4.48, "amp_28": 1500.0},
            {"row": 3, "sample_name": "USGS41a", "peak_nr": 2, "d15n": 47.50, "amp_28": 1500.0},
            {"row": 4, "sample_name": "USGS41a", "peak_nr": 2, "d15n": 47.60, "amp_28": 1500.0},
            {"row": 5, "sample_name": "IAEA-600", "peak_nr": 2, "d15n": 1.05, "amp_28": 1500.0},
            {"row": 6, "sample_name": "Reference_Batch_Sample", "peak_nr": 2, "d15n": 8.40, "amp_28": 1500.0},
            {"row": 7, "sample_name": "Reference_Batch_Sample", "peak_nr": 2, "d15n": 8.50, "amp_28": 1500.0},
        ]
    )
    batch = Batch.from_dataframe(sample_df, NITROGEN)
    batch.set_anchors(["USGS40", "USGS41a"])
    batch.set_controls(["IAEA-600"])
    batch.process(TwoPointLinear())

    metrology_xlsx = out_dir / "Metrology_QAQC_Report.xlsx"
    batch.save_report(str(metrology_xlsx), homogeneity_result=hom_res, pt_scores=pt_scores)

    return {
        "qc_csv": qc_csv,
        "shewhart_html": shewhart_html,
        "cusum_html": cusum_html,
        "metrology_xlsx": metrology_xlsx,
    }


def main() -> None:
    outputs = run()
    print("\nLongitudinal QA/QC & Metrology Showcase outputs:")
    for key, path in outputs.items():
        print(f"  - {key}: {path}")


if __name__ == "__main__":
    main()
