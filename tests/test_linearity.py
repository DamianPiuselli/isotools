"""
Unit tests for mass/intensity linearity evaluation and correction in isotools.
"""

import numpy as np
import pandas as pd
import pytest

from isotools import CARBON_13C, Batch, SinglePointOffset

# pylint: disable=redefined-outer-name


@pytest.fixture
def dummy_linearity_file(tmp_path):
    """Creates a temporary Excel file with synthetic mass/area linearity dependence."""
    file_path = tmp_path / "dummy_linearity.xls"

    rows = []
    areas = [35.0, 50.0, 85.0, 95.0, 145.0, 150.0, 175.0, 185.0]
    base_delta = -3.0
    slope = -0.0041
    area_ref = 100.0

    rng = np.random.default_rng(42)
    for idx, area in enumerate(areas, start=1):
        raw_d13c = base_delta + slope * (area - area_ref) + rng.normal(0, 0.02)
        rows.append(
            {
                "Row": idx,
                "Identifier 1": "ac benzoico",
                "Amount": 0.05,
                "Peak Nr": 3,
                "d 13C/12C": round(raw_d13c, 3),
                "Ampl 44": int(area * 55),
                "Area 44": round(area, 3),
            }
        )

    for idx in range(9, 14):
        rows.append(
            {
                "Row": idx,
                "Identifier 1": "8541",
                "Amount": 0.05,
                "Peak Nr": 3,
                "d 13C/12C": -16.0,
                "Ampl 44": 2500,
                "Area 44": 45.0,
            }
        )

    df = pd.DataFrame(rows)
    with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Sheet1", index=False)

    return str(file_path)


def test_check_linearity(dummy_linearity_file):
    batch = Batch(dummy_linearity_file, CARBON_13C)
    stats = batch.check_linearity(substance_name="ac benzoico")

    assert not stats.empty
    assert "ac benzoico" in stats.index
    assert "Slope" in stats.columns
    assert "CI_95" in stats.columns
    assert "R_squared" in stats.columns
    assert stats.loc["ac benzoico", "n"] == 8

    slope = stats.loc["ac benzoico", "Slope"]
    assert slope < 0.0


def test_apply_linearity_correction_inferred(dummy_linearity_file):
    batch = Batch(dummy_linearity_file, CARBON_13C)
    initial_working = batch.replicates["working_value"].copy()

    batch.apply_linearity_correction(substance_name="ac benzoico")

    assert batch.linearity_correction_applied is True
    assert batch.linearity_slope is not None
    assert batch.linearity_area_ref is not None

    corrected_working = batch.replicates["working_value"]
    assert not np.allclose(initial_working, corrected_working)


def test_apply_linearity_correction_manual_slope(dummy_linearity_file):
    batch = Batch(dummy_linearity_file, CARBON_13C)
    initial_working = batch.replicates["working_value"].copy()
    area_col = batch.detect_area_column()

    manual_slope = -0.0041
    batch.apply_linearity_correction(slope=manual_slope, substance_name="ac benzoico", area_ref=100.0)

    assert batch.linearity_correction_applied is True
    assert batch.linearity_slope == manual_slope
    assert batch.linearity_area_ref == 100.0

    expected_row0 = initial_working.iloc[0] - manual_slope * (batch.replicates[area_col].iloc[0] - 100.0)
    assert pytest.approx(batch.replicates["working_value"].iloc[0], abs=1e-3) == expected_row0


def test_linearity_parameters_export(dummy_linearity_file, tmp_path):
    batch = Batch(dummy_linearity_file, CARBON_13C)
    batch.apply_linearity_correction(slope=-0.0041, substance_name="ac benzoico")
    batch.set_anchors(["8541"])
    batch.process(SinglePointOffset())

    export_path = tmp_path / "linearity_report.xlsx"
    batch.save_report(str(export_path))

    params_df = pd.read_excel(export_path, sheet_name="Parameters", index_col=0)
    assert bool(params_df.loc["Linearity Correction Applied", "Value"]) is True
    assert float(params_df.loc["Linearity Slope", "Value"]) == pytest.approx(-0.0041)


def test_linearity_canonical_grouping_and_manual_slope_uncertainty(tmp_path):
    """
    Verify check_linearity unifies standard aliases under canonical names and
    transferred manual slopes do not borrow current-run regression CI/p-value.
    """
    file_path = tmp_path / "alias_linearity.xlsx"
    df = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "Acetanilide", "Peak Nr": 3, "d 13C/12C": -29.0, "Area 44": 20.0},
            {"Row": 2, "Identifier 1": "Acetanilida", "Peak Nr": 3, "d 13C/12C": -29.4, "Area 44": 60.0},
            {"Row": 3, "Identifier 1": "Acetanilide", "Peak Nr": 3, "d 13C/12C": -29.8, "Area 44": 100.0},
            {"Row": 4, "Identifier 1": "USGS40", "Peak Nr": 3, "d 13C/12C": -26.39, "Area 44": 50.0},
        ]
    )
    df.to_excel(file_path, index=False)

    batch = Batch(str(file_path), CARBON_13C)
    batch.set_controls(["Acetanilide_C"])
    stats = batch.check_linearity("Acetanilide")
    assert list(stats.index) == ["Acetanilide_C"]
    assert stats.loc["Acetanilide_C", "n"] == 3

    batch.apply_linearity_correction(
        slope=-0.005,
        substance_name="Acetanilide_C",
        area_ref=50.0,
        slope_std_err=0.001,
    )
    assert batch.linearity_std_err == pytest.approx(0.001)
    assert batch.linearity_ci95 is None
    assert batch.linearity_p_value is None
    assert batch.linearity_r2 is None
