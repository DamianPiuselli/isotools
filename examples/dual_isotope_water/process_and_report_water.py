"""
Dual Isotope Water Analysis Example & ISO 17025 Report Generator

Demonstrates how to process EA-IRMS water isotope data (2H and 18O) using isotools v1.0:
1. Loads the existing frozen synthetic sequence (`synthetic_water_sequence.xlsx`) without modifying it.
2. Applies an external TOML LabProfile (`examples/profiles/lih_profile.toml`) for working standards and branding.
3. Registers drift monitors, evaluates linear drift, and applies DriftStage correction.
4. Inspects automated diagnostic alerts and documents row exclusions (Rows 16, 22, 30).
5. Calibrates to VSMOW-SLAP via MultiPointLinear regression (with Welch-Satterthwaite expanded U).
6. Exports single-isotope and dual-isotope ISO 17025 audit reports (HTML & Excel).
"""

from pathlib import Path
from typing import Dict, Optional

from isotools import WATER_H, WATER_O, Batch, LabProfile, MultiPointLinear, generate_dual_isotope_html_report

EXAMPLE_DIR = Path(__file__).resolve().parent
LIH_PROFILE_PATH = EXAMPLE_DIR.parent / "profiles" / "lih_profile.toml"
SEQUENCE_XLSX = EXAMPLE_DIR / "synthetic_water_sequence.xlsx"


def run(output_dir: Optional[Path] = None) -> Dict[str, Path]:
    """Executes the dual-isotope water workflow and writes all HTML/Excel reports to `output_dir`."""
    out_dir = Path(output_dir) if output_dir is not None else EXAMPLE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    profile = LabProfile.from_toml(LIH_PROFILE_PATH)

    print("\n" + "=" * 60)
    print("EXECUTING DUAL ISOTOPE WATER PROCESSING WORKFLOW")
    print("=" * 60)

    batch_h = Batch(str(SEQUENCE_XLSX), WATER_H, sheet_name="2H.wke", profile=profile)
    batch_o = Batch(str(SEQUENCE_XLSX), WATER_O, sheet_name="18O.wke", profile=profile)

    batch_h.set_drift_monitors(["Buenos Aires_H"])
    batch_o.set_drift_monitors(["Buenos Aires_O"])

    drift_h = batch_h.check_drift()
    drift_o = batch_o.check_drift()
    print("\n2H Raw Drift Rate:\n", drift_h)
    print("\n18O Raw Drift Rate:\n", drift_o)

    batch_h.apply_drift_correction("Buenos Aires_H", method="linear")
    batch_o.apply_drift_correction("Buenos Aires_O", method="linear")

    print("\n[2H Diagnostic Warnings]:")
    print(batch_h.alerts.to_string(index=False) if not batch_h.alerts.empty else "No alerts.")
    print("\n[18O Diagnostic Warnings]:")
    print(batch_o.alerts.to_string(index=False) if not batch_o.alerts.empty else "No alerts.")

    batch_h.exclude_rows([22, 30])
    batch_o.exclude_rows([16])

    batch_h.set_anchors(["Mar_H", "Buenos Aires_H", "Mendoza_H", "Antartida_H"])
    batch_o.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])

    batch_h.process(MultiPointLinear())
    batch_o.process(MultiPointLinear())

    print("\n=== 2H PROCESSED RESULTS ===\n", batch_h.report.head(10))
    print("\n=== 18O PROCESSED RESULTS ===\n", batch_o.report.head(10))

    h_html = out_dir / "Synthetic_Water_2H_Report.html"
    o_html = out_dir / "Synthetic_Water_18O_Report.html"
    h_xlsx = out_dir / "Synthetic_Water_2H_Report.xlsx"
    o_xlsx = out_dir / "Synthetic_Water_18O_Report.xlsx"
    dual_html = out_dir / "Synthetic_Water_Dual_Isotope_Report.html"

    batch_h.save_html_report(str(h_html), offline=True)
    batch_o.save_html_report(str(o_html), offline=True)
    batch_h.save_report(str(h_xlsx))
    batch_o.save_report(str(o_xlsx))

    generate_dual_isotope_html_report(
        batch_h,
        batch_o,
        str(dual_html),
        title="Synthetic Water Dual Isotope (2H & 18O) Audit Report",
        offline=True,
        profile=profile,
    )

    return {
        "h_html": h_html,
        "o_html": o_html,
        "h_xlsx": h_xlsx,
        "o_xlsx": o_xlsx,
        "dual_html": dual_html,
    }


def main() -> None:
    outputs = run()
    print("\nReports generated:")
    for key, path in outputs.items():
        print(f"  - {key}: {path}")


if __name__ == "__main__":
    main()
