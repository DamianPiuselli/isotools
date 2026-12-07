"""
Showcase 03 — Varying-Mass Indirect Blank, Quadratic Drift & York (2004) Calibration

Demonstrates FIRMS 3rd Edition expanded regression workflows:
1. Varying-mass NITROGEN sequence calibrated without empty-capsule blanks (`IndirectBlankStage`).
2. Spaced non-linear quadratic instrumental drift (`QuadraticDriftStage`) modeled on IAEA-600.
3. Errors-in-variables `YorkLinear` regression propagating both anchor measurement SEM and
   certified RM uncertainties alongside PIT matrix-mismatch alerts.
4. Exporting standalone HTML and ISO 17025 Excel reports.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from isotools import NITROGEN, Batch, MultiPointLinear, ReferenceMaterial, YorkLinear

EXAMPLE_DIR = Path(__file__).resolve().parent


def _simulate_varying_mass_york_df(seed: int = 17) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    a_blk, d_blk = 0.45, -18.0
    c1, c2, r_ref = 0.08, 0.012, 7.5
    c_offset = 1.25  # Machine zero-offset (slope = 1.0)

    # Spaced monitor IAEA-600 across rows 1, 5, 9, 14 and varying-mass anchors + unknowns
    entries = [
        ("IAEA-600", 1.00, 20.0),
        ("USGS40", -4.52, 6.5),
        ("USGS40", -4.52, 22.0),
        ("Peat_Core_A", 4.10, 12.0),
        ("IAEA-600", 1.00, 20.0),
        ("IAEA-N1", 0.40, 8.0),
        ("IAEA-N1", 0.40, 24.0),
        ("Marine_Sponge_B", 11.40, 14.0),
        ("IAEA-600", 1.00, 20.0),
        ("Peat_Core_A", 4.10, 16.0),
        ("USGS41a", 47.55, 7.0),
        ("USGS41a", 47.55, 21.0),
        ("Marine_Sponge_B", 11.40, 18.0),
        ("IAEA-600", 1.00, 20.0),
    ]

    rows: List[Dict[str, Any]] = []
    for row_idx, (sname, d_true, a_net) in enumerate(entries, start=1):
        a_raw = a_net + a_blk
        d_blank_mixed = (a_net * (d_true + c_offset) + a_blk * d_blk) / a_raw
        dr = float(row_idx) - r_ref
        d_meas = d_blank_mixed + (c1 * dr + c2 * (dr**2)) + float(rng.normal(0.0, 0.03))
        rows.append(
            {
                "row": row_idx,
                "sample_name": sname,
                "peak_nr": 2,
                "d15n": d_meas,
                "area_28": a_raw,
                "amp_28": a_raw * 100.0,
            }
        )
    return pd.DataFrame(rows)


def run(output_dir: Optional[Path] = None) -> Dict[str, Path]:
    """Executes the varying-mass indirect blank + quadratic drift + YorkLinear showcase."""
    out_dir = Path(output_dir) if output_dir is not None else EXAMPLE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    df = _simulate_varying_mass_york_df()

    # Add a contrasting inorganic nitrate anchor to demonstrate PIT matrix alert alongside organic glutamate
    custom_pit_check = [
        ReferenceMaterial(
            name="Synthetic_KNO3_Check",
            d_true=25.0,
            u_true=0.25,
            aliases=["KNO3_Check"],
            target_column="d15n",
            category="secondary",
            matrix="potassium nitrate",
            scale="AIR-N2",
        )
    ]

    batch = Batch.from_dataframe(df, NITROGEN, custom_standards=custom_pit_check)
    batch.set_drift_monitors(["IAEA-600"])
    batch.apply_drift_correction("IAEA-600", method="quadratic")
    batch.set_anchors(["USGS40", "IAEA-N1", "USGS41a"])
    batch.set_controls(["IAEA-600"])
    batch.apply_indirect_blank_correction(["USGS40", "USGS41a"])

    # Compare MultiPointLinear (OLS) vs YorkLinear (errors-in-variables)
    batch_ols = Batch.from_dataframe(df, NITROGEN)
    batch_ols.set_drift_monitors(["IAEA-600"])
    batch_ols.apply_drift_correction("IAEA-600", method="quadratic")
    batch_ols.set_anchors(["USGS40", "IAEA-N1", "USGS41a"])
    batch_ols.apply_indirect_blank_correction(["USGS40", "USGS41a"])
    batch_ols.process(MultiPointLinear())

    batch.process(YorkLinear())
    print("=== Indirect Blank & Quadratic Drift Parameters ===")
    print(
        f"Estimated Blank: A_blk = {batch.blank_info['mean_area']:.3f}, d_blk = {batch.blank_info['mean_delta']:.2f} ‰"
    )
    print(f"Quadratic Drift: c1 = {batch.drift_info['c1']:.4f}, c2 = {batch.drift_info['c2']:.5f}")
    print(f"YorkLinear slope = {batch.strategy.slope:.5f} vs MultiPointLinear slope = {batch_ols.strategy.slope:.5f}")
    print("Diagnostic Alerts (incl. PIT matrix mix):\n", batch.alerts)

    out_xlsx = out_dir / "Indirect_York_15N_Report.xlsx"
    out_html = out_dir / "Indirect_York_15N_Report.html"
    batch.save_report(str(out_xlsx))
    batch.save_html_report(str(out_html), offline=True, lab_name="Showcase Metrology Lab")
    return {"xlsx": out_xlsx, "html": out_html}


def main() -> None:
    outputs = run()
    print("\nVarying-Mass & York Showcase outputs:")
    for key, path in outputs.items():
        print(f"  - {key}: {path}")


if __name__ == "__main__":
    main()
