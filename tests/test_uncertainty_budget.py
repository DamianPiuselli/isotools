"""
Tests for Phase 2: Full-Pipeline Kragten Uncertainty & Uncertainty Budget Decomposition.
"""

from unittest.mock import patch

import pandas as pd
import pytest

from isotools.config import CARBON_13C, NITROGEN
from isotools.core import Batch
from isotools.models import ReferenceMaterial
from isotools.strategies.normalization import MultiPointLinear, SinglePointOffset, TwoPointLinear
from isotools.utils.kragten import propagate_kragten, propagate_kragten_budget


def test_propagate_kragten_budget_linear_function():
    """Verify propagate_kragten_budget matches propagate_kragten and variance shares sum to 100%."""

    def model(p):
        return 2.0 * p[0] - 3.0 * p[1]

    x_val = 10.0
    u_x = 0.5
    y_val = 5.0
    u_y = 0.2

    y0, u_comb = propagate_kragten(model, [x_val, y_val], [u_x, u_y])
    y0_b, u_comb_b, contribs = propagate_kragten_budget(model, [x_val, y_val], [u_x, u_y], param_names=["x", "y"])

    assert y0 == pytest.approx(y0_b)
    assert u_comb == pytest.approx(u_comb_b)
    # Variance of (2x - 3y) is 4 * u_x^2 + 9 * u_y^2
    expected_var_x = 4.0 * (u_x**2)
    expected_var_y = 9.0 * (u_y**2)
    assert contribs["x"] == pytest.approx(expected_var_x, rel=1e-5)
    assert contribs["y"] == pytest.approx(expected_var_y, rel=1e-5)
    assert contribs["x"] + contribs["y"] == pytest.approx(u_comb_b**2, rel=1e-5)


def test_multipoint_linear_firms_kragten_and_lack_of_fit_diagnostic():
    """
    Verify MultiPointLinear uses FIRMS-aligned Kragten propagation (without inflating
    combined_uncertainty via s_excess) and flags lack-of-fit via chi-squared in batch.alerts.
    """
    refs = {
        "A1": ReferenceMaterial("A1", -30.0, 0.05),
        "A2": ReferenceMaterial("A2", -15.0, 0.05),
        "A3": ReferenceMaterial("A3", 0.0, 0.05),
    }

    # 1. Collinear points -> s_y/x == 0, reduced chi2 == 0, p == 1.0
    stats_collinear = pd.DataFrame(
        {"mean": [-30.0, -15.0, 0.0], "sem": [0.02, 0.02, 0.02]},
        index=["A1", "A2", "A3"],
    )
    strat_collinear = MultiPointLinear()
    strat_collinear.fit(stats_collinear, refs)
    assert strat_collinear.residual_std_err == pytest.approx(0.0, abs=1e-10)
    assert strat_collinear.reduced_chi_squared == pytest.approx(0.0, abs=1e-10)
    assert strat_collinear.lack_of_fit_pvalue == pytest.approx(1.0)

    summary_collinear = pd.DataFrame({"mean": [-10.0], "sem": [0.05]}, index=["S1"])
    res_collinear = strat_collinear.propagate(summary_collinear, target_col="d13c")
    assert "pct_fit_residual" not in res_collinear.columns

    # 2. Small scatter explained by known anchor uncertainties -> p > 0.05
    stats_within_unc = pd.DataFrame(
        {"mean": [-30.0, -14.97, 0.0], "sem": [0.02, 0.02, 0.02]},
        index=["A1", "A2", "A3"],
    )
    strat_within = MultiPointLinear()
    strat_within.fit(stats_within_unc, refs)
    assert strat_within.residual_std_err > 0.0
    assert strat_within.lack_of_fit_pvalue > 0.05

    # 3. Genuine lack-of-fit scatter exceeding anchor uncertainties -> p < 0.05 + batch.alerts warning,
    #    while keeping FIRMS Kragten combined_uncertainty uninflated.
    rows = [
        {"Row": 1, "Identifier 1": "USGS40", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": -26.39},
        {"Row": 2, "Identifier 1": "USGS40", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": -26.41},
        {"Row": 3, "Identifier 1": "USGS62", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": -13.50},
        {"Row": 4, "Identifier 1": "USGS62", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": -13.52},
        {"Row": 5, "Identifier 1": "USGS41a", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": 36.55},
        {"Row": 6, "Identifier 1": "USGS41a", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": 36.57},
        {"Row": 7, "Identifier 1": "Sample1", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": -10.00},
        {"Row": 8, "Identifier 1": "Sample1", "Peak Nr": 3, "Ampl 44": 2000.0, "d 13C/12C": -10.04},
    ]
    with patch("isotools.utils.readers.pd.read_excel", return_value=pd.DataFrame(rows)):
        batch = Batch("dummy.xls", config=CARBON_13C)
    batch.set_anchors(["USGS40", "USGS62", "USGS41a"])
    batch.process(MultiPointLinear())

    assert batch.strategy.lack_of_fit_pvalue < 0.05
    assert "pct_fit_residual" not in batch.uncertainty_budget.columns
    assert any("Calibration Lack-of-Fit" in r for r in batch.alerts["reason"].tolist())


@patch("isotools.utils.readers.pd.read_excel")
def test_full_pipeline_uncertainty_budget_in_batch(mock_read):
    """Verify blank, linearity, and drift uncertainties propagate into batch.uncertainty_budget."""
    rows = []
    # Blanks
    for i in range(1, 4):
        rows.append(
            {
                "Row": i,
                "Identifier 1": "blank",
                "Peak Nr": 2,
                "Ampl 28": 50.0 + (i - 2) * 5.0,
                "d 15N/14N": -5.0 + (i - 2) * 0.4,
                "Area All": 2.0 + (i - 2) * 0.2,
            }
        )
    # Anchors USGS34 and USGS32
    for i in range(4, 7):
        rows.append(
            {
                "Row": i,
                "Identifier 1": "USGS34",
                "Peak Nr": 2,
                "Ampl 28": 1500.0,
                "d 15N/14N": -1.8 + (i - 5) * 0.1,
                "Area All": 20.0,
            }
        )
    for i in range(7, 10):
        rows.append(
            {
                "Row": i,
                "Identifier 1": "USGS32",
                "Peak Nr": 2,
                "Ampl 28": 1500.0,
                "d 15N/14N": 180.0 + (i - 8) * 0.1,
                "Area All": 20.0,
            }
        )
    # Linearity & Drift monitor USGS35 across rows and amplitudes
    for idx, (row_num, area_val, d_val) in enumerate(
        [
            (10, 10.0, 2.5),
            (11, 20.0, 2.7),
            (12, 30.0, 3.0),
            (13, 20.0, 2.9),
        ]
    ):
        rows.append(
            {
                "Row": row_num,
                "Identifier 1": "USGS35",
                "Peak Nr": 2,
                "Ampl 28": 1000.0 + idx * 200.0,
                "d 15N/14N": d_val,
                "Area All": area_val,
            }
        )
    # Sample S1
    for i in range(14, 17):
        rows.append(
            {
                "Row": i,
                "Identifier 1": "S1",
                "Peak Nr": 2,
                "Ampl 28": 1200.0,
                "d 15N/14N": 10.0 + (i - 15) * 0.15,
                "Area All": 15.0,
            }
        )

    mock_read.return_value = pd.DataFrame(rows)
    batch = Batch("dummy.xls", config=NITROGEN)
    batch.set_anchors(["USGS34", "USGS32"])
    batch.set_controls(["USGS35"])
    batch.set_drift_monitors(["USGS35"])

    batch.apply_blank_correction(blank_identifier="blank")
    batch.apply_linearity_correction(substance_name="USGS35")
    batch.apply_drift_correction(monitor_name="USGS35")
    batch.process(TwoPointLinear())

    budget = batch.uncertainty_budget
    assert not budget.empty
    assert "S1" in budget.index

    pct_cols = (
        "pct_measurement",
        "pct_anchors",
        "pct_blank",
        "pct_linearity",
        "pct_drift",
    )
    for col in pct_cols:
        assert col in budget.columns
    assert "pct_fit_residual" not in budget.columns

    # Verify percentage contributions sum to 100% for S1 (unrounded exact, rounded within 0.05)
    s1_raw_total = sum(batch.summary.loc["S1", col] for col in pct_cols)
    assert s1_raw_total == pytest.approx(100.0, abs=1e-6)
    s1_row = budget.loc["S1"]
    total_pct = sum(s1_row[col] for col in pct_cols)
    assert total_pct == pytest.approx(100.0, abs=0.05)
    assert s1_row["pct_blank"] > 0.0
    assert s1_row["pct_linearity"] > 0.0
    assert s1_row["pct_drift"] > 0.0


@patch("isotools.utils.readers.pd.read_excel")
def test_joint_precalibration_invariance_and_covariance(mock_read):
    """
    Verify that joint end-to-end Kragten propagation across anchors and samples:
    1. Is strictly invariant to arbitrary choices of linearity area_ref.
    2. Cancels shared pre-calibration errors when sample and anchor have matching
       area, row position, or blank exposure.
    """
    rows = [
        # Blanks with nonzero scatter in area and delta
        {"Row": 1, "Identifier 1": "blank", "Peak Nr": 2, "Ampl 28": 50.0, "Area All": 1.8, "d 15N/14N": -6.0},
        {"Row": 2, "Identifier 1": "blank", "Peak Nr": 2, "Ampl 28": 60.0, "Area All": 2.2, "d 15N/14N": -4.0},
        # Linearity monitor USGS35 with slope scatter
        {"Row": 3, "Identifier 1": "USGS35", "Peak Nr": 2, "Ampl 28": 1000.0, "Area All": 10.0, "d 15N/14N": 2.4},
        {"Row": 4, "Identifier 1": "USGS35", "Peak Nr": 2, "Ampl 28": 1500.0, "Area All": 20.0, "d 15N/14N": 2.9},
        {"Row": 5, "Identifier 1": "USGS35", "Peak Nr": 2, "Ampl 28": 2000.0, "Area All": 30.0, "d 15N/14N": 3.0},
        # Anchor & drift monitor USGS34 centered at Row 8, Area 20.0
        {"Row": 6, "Identifier 1": "USGS34", "Peak Nr": 2, "Ampl 28": 1500.0, "Area All": 20.0, "d 15N/14N": -1.8},
        {"Row": 10, "Identifier 1": "USGS34", "Peak Nr": 2, "Ampl 28": 1500.0, "Area All": 20.0, "d 15N/14N": -1.6},
        # Sample Matched: identical Area (20.0), mean Row (8.0), and raw delta (-1.7)
        # -> zero net blank/lin/drift sensitivity
        {"Row": 7, "Identifier 1": "S_Matched", "Peak Nr": 2, "Ampl 28": 1500.0, "Area All": 20.0, "d 15N/14N": -1.7},
        {"Row": 9, "Identifier 1": "S_Matched", "Peak Nr": 2, "Ampl 28": 1500.0, "Area All": 20.0, "d 15N/14N": -1.7},
        # Sample Offset: different Area (40.0) and Row (12.0) -> nonzero sensitivities
        {"Row": 12, "Identifier 1": "S_Offset", "Peak Nr": 2, "Ampl 28": 2500.0, "Area All": 40.0, "d 15N/14N": 5.0},
        {"Row": 12, "Identifier 1": "S_Offset", "Peak Nr": 2, "Ampl 28": 2500.0, "Area All": 40.0, "d 15N/14N": 5.1},
    ]
    raw_df = pd.DataFrame(rows)

    def run_with_area_ref(a_ref: float) -> Batch:
        mock_read.return_value = raw_df.copy()
        b = Batch("dummy.xls", config=NITROGEN)
        b.set_anchors(["USGS34"])
        b.set_drift_monitors(["USGS35"])
        b.apply_blank_correction("blank")
        b.apply_linearity_correction(substance_name="USGS35", area_ref=a_ref)
        b.apply_drift_correction("USGS35")
        b.process(SinglePointOffset())
        return b

    b_ref20 = run_with_area_ref(20.0)
    b_ref200 = run_with_area_ref(200.0)

    # 1. Exact area_ref invariance across calibrated values and uncertainty budget
    pd.testing.assert_frame_equal(b_ref20.report, b_ref200.report)
    pd.testing.assert_frame_equal(b_ref20.uncertainty_budget, b_ref200.uncertainty_budget)

    # 2. Matched sample cancels anchor-sample covariance identically
    matched_budget = b_ref20.uncertainty_budget.loc["S_Matched"]
    assert matched_budget["pct_blank"] == pytest.approx(0.0, abs=1e-8)
    assert matched_budget["pct_linearity"] == pytest.approx(0.0, abs=1e-8)
    assert matched_budget["pct_drift"] == pytest.approx(0.0, abs=1e-8)

    # 3. Offset sample retains nonzero pre-calibration budget shares
    offset_budget = b_ref20.uncertainty_budget.loc["S_Offset"]
    assert offset_budget["pct_blank"] > 0.0
    assert offset_budget["pct_linearity"] > 0.0
    assert offset_budget["pct_drift"] > 0.0
