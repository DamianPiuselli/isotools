"""
Unit tests for Excel report Parameters sheet export.
"""

from unittest.mock import patch

import pandas as pd

from isotools.config import WATER_H
from isotools.core import Batch
from isotools.models import ReferenceMaterial
from isotools.strategies import TwoPointLinear


@patch("isotools.core.get_standard")
def test_parameters_sheet_drift_info(mock_get_std, tmp_path):
    data = {
        "Identifier 1": ["Mar_H", "Mar_H", "Mar_H", "Antartida_H", "Sample1"],
        "Peak Nr": [3, 3, 3, 3, 3],
        "d 3H2/2H2": [-0.5, -0.6, -0.7, -95.0, -50.0],
        "Row": [1, 2, 3, 4, 5],
    }

    mock_get_std.side_effect = lambda name, *args, **kwargs: {
        "mar_h": ReferenceMaterial(name="Mar_H", d_true=0.0, u_true=0.1),
        "antartida_h": ReferenceMaterial(name="Antartida_H", d_true=-94.4, u_true=0.5),
    }.get(name.lower())

    with patch("isotools.utils.readers.pd.read_excel") as mock_read:
        mock_read.return_value = pd.DataFrame(data)
        batch = Batch("dummy.xls", config=WATER_H)

    batch.set_anchors(["Mar_H", "Antartida_H"])
    batch.set_drift_monitors(["Mar_H"])

    # CASE 1: No drift correction applied
    batch.process(TwoPointLinear())
    report_path_no_drift = tmp_path / "report_no_drift.xlsx"
    batch.save_report(str(report_path_no_drift))

    params_no_drift = pd.read_excel(report_path_no_drift, sheet_name="Parameters", index_col=0)
    assert not bool(params_no_drift.loc["Drift Correction Applied", "Value"])
    drift_mon_val = params_no_drift.loc["Drift Monitor Used", "Value"]
    assert pd.isna(drift_mon_val) or drift_mon_val == "None"

    # CASE 2: Apply drift correction
    batch.apply_drift_correction("Mar_H")
    batch.process(TwoPointLinear())
    report_path_with_drift = tmp_path / "report_with_drift.xlsx"
    batch.save_report(str(report_path_with_drift))

    params_with_drift = pd.read_excel(report_path_with_drift, sheet_name="Parameters", index_col=0)
    assert bool(params_with_drift.loc["Drift Correction Applied", "Value"]) is True
    assert params_with_drift.loc["Drift Monitor Used", "Value"] == "Mar_H"


@patch("isotools.core.get_standard")
def test_excel_iso17025_sheets_and_precision(mock_get_std, tmp_path):
    """Verify full Excel sheet set, default unrounded precision, and ISO 17025 Parameters keys."""
    from isotools.strategies import MultiPointLinear  # pylint: disable=import-outside-toplevel

    data = {
        "Identifier 1": [
            "Mar_H",
            "Mar_H",
            "Baires_H",
            "Baires_H",
            "Antartida_H",
            "Antartida_H",
            "Mendoza_H",
            "Mendoza_H",
            "Unknown_1",
            "Unknown_1",
        ],
        "Peak Nr": [3] * 10,
        "Ampl 2H": [3000.0] * 10,
        "d 3H2/2H2": [
            -0.5123,
            -0.4911,
            -37.1045,
            -36.8955,
            -95.1234,
            -94.8766,
            -72.10,
            -72.04,
            -50.1234,
            -49.8766,
        ],
        "Row": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
    }

    mock_get_std.side_effect = lambda name, *args, **kwargs: {
        "mar_h": ReferenceMaterial(name="Mar_H", d_true=-0.49, u_true=0.1),
        "baires_h": ReferenceMaterial(name="Baires_H", d_true=-36.92, u_true=0.2),
        "antartida_h": ReferenceMaterial(name="Antartida_H", d_true=-94.89, u_true=0.5),
        "mendoza_h": ReferenceMaterial(name="Mendoza_H", d_true=-72.07, u_true=0.2),
    }.get(name.lower())

    with patch("isotools.utils.readers.pd.read_excel") as mock_read:
        mock_read.return_value = pd.DataFrame(data)
        batch = Batch("dummy.xls", config=WATER_H)

    batch.acquisition_date = "2026-05-01"
    batch.set_anchors(["Mar_H", "Baires_H", "Antartida_H"])
    batch.set_controls(["Mendoza_H"])
    batch.exclude_rows([10])
    batch.process(MultiPointLinear())

    unrounded_path = tmp_path / "full_precision.xlsx"
    rounded_path = tmp_path / "rounded.xlsx"
    batch.save_report(str(unrounded_path))
    batch.save_report(str(rounded_path), round_decimals=2)

    xl = pd.ExcelFile(unrounded_path)
    assert set(xl.sheet_names) == {"Results", "QAQC", "Uncertainty_Budget", "Alerts", "Replicates", "Parameters"}

    res_unrounded = pd.read_excel(unrounded_path, sheet_name="Results")
    res_rounded = pd.read_excel(rounded_path, sheet_name="Results")
    val_unrounded = float(res_unrounded.loc[res_unrounded["group_name"] == "Unknown_1", "corrected_d2h"].iloc[0])
    val_rounded = float(res_rounded.loc[res_rounded["group_name"] == "Unknown_1", "corrected_d2h"].iloc[0])
    assert val_unrounded == batch.get_report(round_decimals=None).loc["Unknown_1", "corrected_d2h"]
    assert round(val_unrounded, 2) == val_rounded
    assert abs(val_unrounded - val_rounded) > 1e-6

    params = pd.read_excel(unrounded_path, sheet_name="Parameters", index_col=0)
    for expected_key in [
        "Acquisition Date",
        "Excluded Rows",
        "Use Method Precision",
        "Method Precision (1-sigma)",
        "R_squared",
        "Residual Std Err (s_y/x)",
        "Lack-of-Fit Reduced Chi2",
        "Lack-of-Fit p-value",
    ]:
        assert expected_key in params.index
    assert params.loc["Acquisition Date", "Value"] == "2026-05-01"
    assert "10" in str(params.loc["Excluded Rows", "Value"])
