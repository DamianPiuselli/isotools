"""
Showcase 04 — Bulk Sulfur (d34S vs. VCDT) EA-IRMS Workflow

Demonstrates:
1. Using the built-in `SULFUR_34S` config (m/z 64/66, `VCDT` scale, `element_symbol="S"`).
2. Certified VCDT anchors (`IAEA-S-1`, `IAEA-S-2`, `IAEA-S-3`) and control (`IAEA-SO-5`).
3. Memory carryover correction (`MemoryStage`), `%S` elemental composition (`weight_pct_S`),
   and inverse-variance `WeightedLinear` calibration.
4. Exporting standalone HTML and ISO 17025 Excel reports.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from isotools import SULFUR_34S, Batch, WeightedLinear

EXAMPLE_DIR = Path(__file__).resolve().parent


def _simulate_sulfur_df(seed: int = 23) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    k_s = 0.0025
    coeffs = (0.04, 0.01)
    blocks = [
        ("IAEA-S-1", -0.30, 1.00, 12.94, 5),
        ("IAEA-S-2", 22.62, 1.00, 12.94, 5),
        ("IAEA-S-3", -32.49, 1.00, 12.94, 5),
        ("IAEA-SO-5", 0.49, 1.00, 13.74, 5),
        ("Pyrite_Ore_A", 8.40, 0.85, 18.50, 5),
        ("Gypsum_Evaporite_B", -14.20, 1.20, 16.20, 5),
    ]

    rows: List[Dict[str, Any]] = []
    row_id = 1
    prev_tail: Optional[float] = None
    for name, d_true, amount, pct_s, count in blocks:
        d_scale = 0.975 * d_true + 1.80
        for j in range(count):
            area_64 = (amount * pct_s / 100.0) / k_s
            d_val = d_scale
            if prev_tail is not None and j < len(coeffs):
                m_j = coeffs[j]
                d_val = (1.0 - m_j) * d_scale + m_j * prev_tail
            d_val += float(rng.normal(0.0, 0.08))
            rows.append(
                {
                    "row": row_id,
                    "sample_name": name,
                    "peak_nr": 2,
                    "d34s": d_val,
                    "area_64": area_64,
                    "amp_64": area_64 * 80.0,
                    "amount": amount,
                }
            )
            row_id += 1
        prev_tail = d_scale
    return pd.DataFrame(rows)


def run(output_dir: Optional[Path] = None) -> Dict[str, Path]:
    """Executes the bulk Sulfur (34S vs VCDT) showcase workflow."""
    out_dir = Path(output_dir) if output_dir is not None else EXAMPLE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    df = _simulate_sulfur_df()
    csv_path = out_dir / "sulfur_vcdt_sequence.csv"
    df.to_csv(csv_path, index=False)

    batch = Batch(str(csv_path), SULFUR_34S)
    batch.apply_memory_correction(coefficients=[0.04, 0.01])
    batch.set_anchors(["IAEA-S-1", "IAEA-S-2", "IAEA-S-3"])
    batch.set_controls(["IAEA-SO-5"])
    batch.calibrate_elemental_composition()
    batch.process(WeightedLinear())

    print("=== Bulk Sulfur (d34S vs VCDT) Results ===")
    print(batch.report)
    print("\n=== QA/QC Control (IAEA-SO-5) ===")
    print(batch.qaqc)

    out_xlsx = out_dir / "Sulfur_34S_Report.xlsx"
    out_html = out_dir / "Sulfur_34S_Report.html"
    batch.save_report(str(out_xlsx))
    batch.save_html_report(str(out_html), offline=True, lab_name="Showcase EA-IRMS Sulfur Lab")
    return {"csv": csv_path, "xlsx": out_xlsx, "html": out_html}


def main() -> None:
    outputs = run()
    print("\nSulfur 34S Showcase outputs:")
    for key, path in outputs.items():
        print(f"  - {key}: {path}")


if __name__ == "__main__":
    main()
