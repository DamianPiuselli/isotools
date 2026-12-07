"""
Showcase 02 — Solid EA-IRMS Carbon/Nitrogen & Elemental Stoichiometry Workflow

Demonstrates:
1. Generating paired weighed 13C and 15N CSV sequences with Tin Blanks, USGS40/USGS41a anchors,
   varying-mass IAEA-600 controls, and soil unknowns.
2. Direct mass-balance BlankStage, intensity LinearityStage, elemental %C/%N calibration,
   TwoPointLinear normalization, and external field metadata joining.
3. Validating Kragten 1-sigma uncertainties against GUM-S1 Monte Carlo (propagate_monte_carlo).
4. Exporting multi-sheet Excel workbooks and a dual-isotope C/N_atomic HTML report.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from isotools import (
    CARBON_13C,
    NITROGEN,
    Batch,
    TwoPointLinear,
    generate_dual_isotope_html_report,
    propagate_monte_carlo,
)

EXAMPLE_DIR = Path(__file__).resolve().parent


def _simulate_solid_ea_tables(seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    b_area_c, b_delta_c = 0.60, -24.0
    b_area_n, b_delta_n = 0.35, -3.0
    k_c, k_n = 0.0020, 0.0018

    entries = [
        ("USGS40", -26.39, -4.52, 40.82, 9.52, 0.110),
        ("USGS40", -26.39, -4.52, 40.82, 9.52, 0.115),
        ("USGS40", -26.39, -4.52, 40.82, 9.52, 0.105),
        ("USGS41a", 36.55, 47.55, 40.82, 9.52, 0.110),
        ("USGS41a", 36.55, 47.55, 40.82, 9.52, 0.112),
        ("USGS41a", 36.55, 47.55, 40.82, 9.52, 0.108),
        ("IAEA-600", -27.771, 1.00, 49.48, 28.85, 0.045),
        ("IAEA-600", -27.771, 1.00, 49.48, 28.85, 0.080),
        ("IAEA-600", -27.771, 1.00, 49.48, 28.85, 0.120),
        ("IAEA-600", -27.771, 1.00, 49.48, 28.85, 0.160),
        ("Soil_Forest_01", -28.40, 3.20, 4.50, 0.35, 1.10),
        ("Soil_Forest_01", -28.40, 3.20, 4.50, 0.35, 1.15),
        ("Soil_Forest_01", -28.40, 3.20, 4.50, 0.35, 1.05),
        ("Soil_Estuary_02", -21.10, 8.60, 2.40, 0.24, 1.60),
        ("Soil_Estuary_02", -21.10, 8.60, 2.40, 0.24, 1.55),
        ("Soil_Estuary_02", -21.10, 8.60, 2.40, 0.24, 1.65),
    ]

    rows_c: List[Dict[str, Any]] = []
    rows_n: List[Dict[str, Any]] = []

    row_id = 1
    for _ in range(3):
        a_bc = b_area_c + float(rng.normal(0.0, 0.02))
        a_bn = b_area_n + float(rng.normal(0.0, 0.015))
        rows_c.append(
            {
                "row": row_id,
                "sample_name": "Tin_Blank",
                "peak_nr": 3,
                "d13c": b_delta_c + float(rng.normal(0.0, 0.30)),
                "area_44": a_bc,
                "amp_44": a_bc * 85.0,
                "amount": np.nan,
            }
        )
        rows_n.append(
            {
                "row": row_id,
                "sample_name": "Tin_Blank",
                "peak_nr": 2,
                "d15n": b_delta_n + float(rng.normal(0.0, 0.20)),
                "area_28": a_bn,
                "amp_28": a_bn * 120.0,
                "amount": np.nan,
            }
        )
        row_id += 1

    for sname, dc, dn, pct_c, pct_n, amt in entries:
        anet_c = (amt * pct_c / 100.0) / k_c
        araw_c = anet_c + b_area_c
        dc_lin = (1.015 * dc - 0.8) + 0.040 * (araw_c - 22.0)
        dc_meas = (anet_c * dc_lin + b_area_c * b_delta_c) / araw_c + float(rng.normal(0.0, 0.06))
        rows_c.append(
            {
                "row": row_id,
                "sample_name": sname,
                "peak_nr": 3,
                "d13c": dc_meas,
                "area_44": araw_c,
                "amp_44": araw_c * 85.0,
                "amount": amt,
            }
        )

        anet_n = (amt * pct_n / 100.0) / k_n
        araw_n = anet_n + b_area_n
        dn_lin = (0.992 * dn + 1.4) + 0.065 * (araw_n - 6.0)
        dn_meas = (anet_n * dn_lin + b_area_n * b_delta_n) / araw_n + float(rng.normal(0.0, 0.08))
        rows_n.append(
            {
                "row": row_id,
                "sample_name": sname,
                "peak_nr": 2,
                "d15n": dn_meas,
                "area_28": araw_n,
                "amp_28": araw_n * 120.0,
                "amount": amt,
            }
        )
        row_id += 1

    metadata_df = pd.DataFrame(
        {
            "sample_name": ["Soil_Forest_01", "Soil_Estuary_02"],
            "Ecosystem": ["Temperate Forest", "Tidal Estuary"],
            "Horizon": ["Mineral A (0-10 cm)", "Surface Sediment (0-5 cm)"],
        }
    )
    return pd.DataFrame(rows_c), pd.DataFrame(rows_n), metadata_df


def run(output_dir: Optional[Path] = None) -> Dict[str, Path]:
    """Executes the Solid EA C/N workflow and writes CSVs, Excel workbooks, and Dual HTML report."""
    out_dir = Path(output_dir) if output_dir is not None else EXAMPLE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    df_c, df_n, meta_df = _simulate_solid_ea_tables()
    csv_c = out_dir / "solid_ea_carbon.csv"
    csv_n = out_dir / "solid_ea_nitrogen.csv"
    df_c.to_csv(csv_c, index=False)
    df_n.to_csv(csv_n, index=False)

    bc = Batch(str(csv_c), CARBON_13C)
    bn = Batch(str(csv_n), NITROGEN)

    for b, area_col in ((bc, "area_44"), (bn, "area_28")):
        b.set_anchors(["USGS40", "USGS41a"])
        b.set_controls(["IAEA-600"])
        b.apply_blank_correction("Tin_Blank")
        b.apply_linearity_correction(substance_name="IAEA-600", area_column=area_col)
        b.calibrate_elemental_composition()
        b.join_metadata(meta_df, on="sample_name")
        b.process(TwoPointLinear())

    mc_c = propagate_monte_carlo(bc, n_trials=5000, seed=42)
    print("=== Kragten vs Monte Carlo (13C Soils) ===")
    print(
        pd.DataFrame(
            {
                "Kragten_d13c": bc.summary.loc[["Soil_Forest_01", "Soil_Estuary_02"], "corrected_d13c"],
                "Kragten_uc": bc.summary.loc[["Soil_Forest_01", "Soil_Estuary_02"], "combined_uncertainty"],
                "MC_mean": mc_c.loc[["Soil_Forest_01", "Soil_Estuary_02"], "mc_mean"],
                "MC_std": mc_c.loc[["Soil_Forest_01", "Soil_Estuary_02"], "mc_std"],
            }
        )
    )

    c_xlsx = out_dir / "Solid_EA_13C_Report.xlsx"
    n_xlsx = out_dir / "Solid_EA_15N_Report.xlsx"
    dual_html = out_dir / "Solid_EA_Dual_CN_Report.html"

    bc.save_report(str(c_xlsx))
    bn.save_report(str(n_xlsx))
    generate_dual_isotope_html_report(
        bc,
        bn,
        str(dual_html),
        title="Solid EA-IRMS C/N & Stoichiometry Audit Report",
        offline=True,
        lab_name="Showcase GeoIsotope Facility",
    )

    return {
        "csv_c": csv_c,
        "csv_n": csv_n,
        "c_xlsx": c_xlsx,
        "n_xlsx": n_xlsx,
        "dual_html": dual_html,
    }


def main() -> None:
    outputs = run()
    print("\nSolid EA C/N Showcase outputs:")
    for key, path in outputs.items():
        print(f"  - {key}: {path}")


if __name__ == "__main__":
    main()
