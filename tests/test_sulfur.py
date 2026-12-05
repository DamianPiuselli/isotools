"""
Unit and integration tests for bulk Sulfur (d34S vs. VCDT), SO2 memory correction,
%S elemental calibration, and Excel/HTML reporting.
"""

import math
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from isotools import (
    IAEA_S1,
    IAEA_S2,
    IAEA_S3,
    IAEA_SO5,
    IAEA_SO6,
    NBS127_S,
    SULFUR_34S,
    USGS42_S,
    USGS43_S,
    Batch,
    MultiPointLinear,
    TwoPointLinear,
    get_standard,
)


def test_sulfur_config_and_vcdt_standards() -> None:
    assert SULFUR_34S.name == "Sulfur (34S)"
    assert SULFUR_34S.target_column == "d34s"
    assert SULFUR_34S.scale == "VCDT"
    assert SULFUR_34S.element_symbol == "S"
    assert SULFUR_34S.amplitude_column == "amp_64"
    assert SULFUR_34S.sample_peak_nr == 2

    assert IAEA_S1.category == "primary"
    assert IAEA_S1.d_true == pytest.approx(-0.30)
    assert IAEA_S1.u_true == 0.0
    assert IAEA_S1.mass_fraction == pytest.approx(12.94)

    expected = [
        ("IAEA-S1", IAEA_S1, -0.30, 0.0),
        ("IAEA-S-2", IAEA_S2, 22.62, 0.08),
        ("IAEA-S-3", IAEA_S3, -32.49, 0.08),
        ("IAEA-SO5", IAEA_SO5, 0.49, 0.11),
        ("IAEA-SO-6", IAEA_SO6, -34.05, 0.08),
        ("NIST8557", NBS127_S, 21.12, 0.22),
        ("USGS42", USGS42_S, 7.84, 0.25),
        ("USGS-43", USGS43_S, 10.46, 0.22),
    ]
    for alias, obj, d_true, u_true in expected:
        resolved = get_standard(alias, target_column="d34s", include_deprecated=False)
        assert resolved is obj
        assert resolved.d_true == pytest.approx(d_true)
        assert resolved.u_true == pytest.approx(u_true)
        assert resolved.scale == "VCDT"


def test_sulfur_worked_twopoint_kragten_reference() -> None:
    df = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "IAEA-S-1", "Peak Nr": 2, "d 34S/32S": -0.50, "Ampl 64": 2500},
            {"Row": 2, "Identifier 1": "IAEA-S-1", "Peak Nr": 2, "d 34S/32S": -0.50, "Ampl 64": 2500},
            {"Row": 3, "Identifier 1": "IAEA-S-2", "Peak Nr": 2, "d 34S/32S": 21.40, "Ampl 64": 2500},
            {"Row": 4, "Identifier 1": "IAEA-S-2", "Peak Nr": 2, "d 34S/32S": 21.40, "Ampl 64": 2500},
            {"Row": 5, "Identifier 1": "Sulf_Mid", "Peak Nr": 2, "d 34S/32S": 10.45, "Ampl 64": 2500},
            {"Row": 6, "Identifier 1": "Sulf_Mid", "Peak Nr": 2, "d 34S/32S": 10.45, "Ampl 64": 2500},
        ]
    )

    batch = Batch.from_dataframe(df, SULFUR_34S)
    batch.set_anchors(["IAEA-S-1", "IAEA-S-2"])
    batch.process(TwoPointLinear())

    rep = batch.get_report(round_decimals=None)
    assert rep.loc["Sulf_Mid", "corrected_d34s"] == pytest.approx(11.16, abs=1e-12)

    slope = 21.90 / 22.92
    u_rep = 0.30 / math.sqrt(2.0)
    # Exact Kragten finite-difference contributions (matching TwoPointLinear.propagate)
    dy_rs = u_rep / slope
    dy_r1 = (-0.30 + (10.45 - (-0.50 + u_rep)) * 22.92 / (21.40 - (-0.50 + u_rep))) - 11.16
    dy_r2 = (-0.30 + (10.45 - (-0.50)) * 22.92 / ((21.40 + u_rep) - (-0.50))) - 11.16
    dy_t2 = 0.5 * 0.08
    expected_kragten_uc = math.sqrt(dy_rs**2 + dy_r1**2 + dy_r2**2 + dy_t2**2)
    assert rep.loc["Sulf_Mid", "combined_uncertainty"] == pytest.approx(expected_kragten_uc, rel=1e-12, abs=1e-12)
    # Also agrees closely with the first-order analytical Taylor approximation
    approx_taylor_uc = math.sqrt((u_rep / slope) ** 2 + 2.0 * (0.5 * u_rep / slope) ** 2 + (0.5 * 0.08) ** 2)
    assert rep.loc["Sulf_Mid", "combined_uncertainty"] == pytest.approx(approx_taylor_uc, abs=1e-4)


def test_sulfur_end_to_end_memory_elemental_multipoint_and_reports(tmp_path: Path) -> None:
    # Calibration truth: r = 0.96 * d_true + 0.40, response k = 0.002 mg S / (V s)
    slope = 0.96
    intercept = 0.40
    m1_mem = 0.08

    def raw_val(d_true: float) -> float:
        return slope * d_true + intercept

    def with_memory(d_true: float, prev_d_true: float) -> float:
        r_curr = raw_val(d_true)
        r_prev = raw_val(prev_d_true)
        return (1.0 - m1_mem) * r_curr + m1_mem * r_prev

    rows = [
        {
            "Row": 1,
            "Identifier 1": "IAEA-S-1",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": raw_val(-0.30),
            "Ampl 64": 2500,
            "Area 64": 32.35,
        },
        {
            "Row": 2,
            "Identifier 1": "IAEA-S-1",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": raw_val(-0.30),
            "Ampl 64": 2500,
            "Area 64": 32.35,
        },
        {
            "Row": 3,
            "Identifier 1": "IAEA-S-2",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": with_memory(22.62, -0.30),
            "Ampl 64": 2500,
            "Area 64": 32.35,
        },
        {
            "Row": 4,
            "Identifier 1": "IAEA-S-2",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": raw_val(22.62),
            "Ampl 64": 2500,
            "Area 64": 32.35,
        },
        {
            "Row": 5,
            "Identifier 1": "IAEA-S-3",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": with_memory(-32.49, 22.62),
            "Ampl 64": 2500,
            "Area 64": 32.35,
        },
        {
            "Row": 6,
            "Identifier 1": "IAEA-S-3",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": raw_val(-32.49),
            "Ampl 64": 2500,
            "Area 64": 32.35,
        },
        {
            "Row": 7,
            "Identifier 1": "NBS127",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": with_memory(21.12, -32.49),
            "Ampl 64": 2650,
            "Area 64": 34.35,
        },
        {
            "Row": 8,
            "Identifier 1": "NBS127",
            "Peak Nr": 2,
            "Amount": 0.50,
            "d 34S/32S": raw_val(21.12),
            "Ampl 64": 2650,
            "Area 64": 34.35,
        },
        {
            "Row": 9,
            "Identifier 1": "USGS42",
            "Peak Nr": 2,
            "Amount": 1.20,
            "d 34S/32S": with_memory(7.84, 21.12),
            "Ampl 64": 2400,
            "Area 64": 30.00,
        },
        {
            "Row": 10,
            "Identifier 1": "USGS42",
            "Peak Nr": 2,
            "Amount": 1.20,
            "d 34S/32S": raw_val(7.84),
            "Ampl 64": 2400,
            "Area 64": 30.00,
        },
        {
            "Row": 11,
            "Identifier 1": "Marine_Sediment",
            "Peak Nr": 2,
            "Amount": 2.00,
            "d 34S/32S": with_memory(5.20, 7.84),
            "Ampl 64": 2300,
            "Area 64": 25.00,
        },
        {
            "Row": 12,
            "Identifier 1": "Marine_Sediment",
            "Peak Nr": 2,
            "Amount": 2.00,
            "d 34S/32S": raw_val(5.20),
            "Ampl 64": 2300,
            "Area 64": 25.00,
        },
    ]
    raw_df = pd.DataFrame(rows)
    xlsx_path = tmp_path / "sulfur_seq.xlsx"
    raw_df.to_excel(xlsx_path, index=False)

    b_xlsx = Batch(str(xlsx_path), SULFUR_34S)
    b_df = Batch.from_dataframe(raw_df, SULFUR_34S)

    for b in (b_xlsx, b_df):
        b.set_anchors(["IAEA-S-1", "IAEA-S-2", "IAEA-S-3"])
        b.set_controls(["NBS-127", "USGS42"])
        b.apply_memory_correction(coefficients=[m1_mem])
        b.calibrate_elemental_composition()
        b.process(MultiPointLinear())

    rep = b_xlsx.get_report(round_decimals=None)
    assert rep.loc["Marine_Sediment", "corrected_d34s"] == pytest.approx(5.20, abs=1e-6)
    assert "weight_pct_S" in rep.columns
    assert "u_weight_pct_S" in rep.columns
    assert rep.loc["NBS-127", "weight_pct_S"] == pytest.approx(13.74, abs=0.05)

    qaqc = b_xlsx.get_qaqc(round_decimals=None)
    assert set(qaqc.index) == {"NBS-127", "USGS42_S"}
    assert bool(qaqc.loc["NBS-127", "Within_Unc"]) is True
    assert bool(qaqc.loc["USGS42_S", "Within_Unc"]) is True

    pd.testing.assert_frame_equal(rep, b_df.get_report(round_decimals=None), atol=1e-12, rtol=1e-12)

    xlsx_out = tmp_path / "sulfur_report.xlsx"
    html_out = tmp_path / "sulfur_report.html"
    b_xlsx.save_report(str(xlsx_out))
    b_xlsx.save_html_report(str(html_out), offline=True)

    wb = openpyxl.load_workbook(xlsx_out)
    assert "Results" in wb.sheetnames
    assert "QAQC" in wb.sheetnames
    html_text = html_out.read_text(encoding="utf-8")
    assert "Sulfur (34S)" in html_text
    assert "VCDT" in html_text
