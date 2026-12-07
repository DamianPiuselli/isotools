"""
Unit and integration tests for IndirectBlankStage (varying-mass blank),
BracketingDriftStage, and QuadraticDriftStage.
"""

import numpy as np
import pandas as pd
import pytest

from isotools import (
    CARBON_13C,
    NITROGEN,
    Batch,
    BracketingDriftStage,
    IndirectBlankStage,
    MultiPointLinear,
    QuadraticDriftStage,
    TwoPointLinear,
)


def test_indirect_blank_exact_recovery_and_uncertainty_budget() -> None:
    # True parameters: A_blk = 2.5, delta_blk = -26.0, machine offset c = -1.2
    a_blk_true = 2.5
    d_blk_true = -26.0
    c_offset = -1.2

    def raw_meas(a_raw: float, t_true: float) -> float:
        a_samp = a_raw - a_blk_true
        return (a_samp * (t_true + c_offset) + a_blk_true * d_blk_true) / a_raw

    # Standards: USGS40_C (-26.39) and IAEA-CH-6 (-10.449), plus slight noise on a second test
    rows = [
        {"Row": 1, "Identifier 1": "USGS40", "Peak Nr": 3, "d 13C/12C": raw_meas(10.0, -26.39), "Area 44": 10.0},
        {"Row": 2, "Identifier 1": "USGS40", "Peak Nr": 3, "d 13C/12C": raw_meas(25.0, -26.39), "Area 44": 25.0},
        {"Row": 3, "Identifier 1": "USGS40", "Peak Nr": 3, "d 13C/12C": raw_meas(60.0, -26.39), "Area 44": 60.0},
        {"Row": 4, "Identifier 1": "IAEA-CH-6", "Peak Nr": 3, "d 13C/12C": raw_meas(10.0, -10.449), "Area 44": 10.0},
        {"Row": 5, "Identifier 1": "IAEA-CH-6", "Peak Nr": 3, "d 13C/12C": raw_meas(25.0, -10.449), "Area 44": 25.0},
        {"Row": 6, "Identifier 1": "IAEA-CH-6", "Peak Nr": 3, "d 13C/12C": raw_meas(60.0, -10.449), "Area 44": 60.0},
        {"Row": 7, "Identifier 1": "Sample_Small", "Peak Nr": 3, "d 13C/12C": raw_meas(12.0, -20.0), "Area 44": 12.0},
        {"Row": 8, "Identifier 1": "Sample_Small", "Peak Nr": 3, "d 13C/12C": raw_meas(15.0, -20.0), "Area 44": 15.0},
    ]
    df = pd.DataFrame(rows)
    batch = Batch.from_dataframe(df, CARBON_13C)
    batch.set_anchors(["USGS40_C", "IAEA-CH-6"])
    batch.apply_indirect_blank_correction(["USGS40_C", "IAEA-CH-6"])

    assert batch.blank_correction_applied is True
    assert batch.blank_info is not None
    assert batch.blank_info["method"] == "indirect_varying_mass"
    assert batch.blank_info["mean_area"] == pytest.approx(a_blk_true, abs=1e-9)
    assert batch.blank_info["mean_delta"] == pytest.approx(d_blk_true, abs=1e-9)

    batch.process(TwoPointLinear())
    rep = batch.get_report(round_decimals=None)
    assert rep.loc["Sample_Small", "corrected_d13c"] == pytest.approx(-20.0, abs=1e-8)

    # Add realistic noise so sem_area / sem_delta > 0 and verify joint Kragten blank budget
    rng = np.random.default_rng(7)
    noisy_df = df.copy()
    noisy_df.loc[:5, "d 13C/12C"] = noisy_df.loc[:5, "d 13C/12C"] + rng.normal(0.0, 0.08, size=6)
    noisy_batch = Batch.from_dataframe(noisy_df, CARBON_13C)
    noisy_batch.set_anchors(["USGS40_C", "IAEA-CH-6"])
    noisy_batch.apply_indirect_blank_correction(["USGS40_C", "IAEA-CH-6"])
    noisy_batch.process(TwoPointLinear())
    assert noisy_batch.blank_info is not None
    assert noisy_batch.blank_info["sem_area"] > 0.0
    assert noisy_batch.blank_info["sem_delta"] > 0.0
    assert noisy_batch.uncertainty_budget.loc["Sample_Small", "pct_blank"] > 0.0


def test_indirect_blank_validation_errors() -> None:
    df_few = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "USGS40", "Peak Nr": 3, "d 13C/12C": -26.5, "Area 44": 10.0},
            {"Row": 2, "Identifier 1": "IAEA-CH-6", "Peak Nr": 3, "d 13C/12C": -10.5, "Area 44": 20.0},
        ]
    )
    b1 = Batch.from_dataframe(df_few, CARBON_13C)
    with pytest.raises(ValueError, match="at least 4"):
        b1.apply_indirect_blank_correction(["USGS40_C", "IAEA-CH-6"])

    df_one_std = pd.DataFrame(
        [
            {"Row": r, "Identifier 1": "USGS40", "Peak Nr": 3, "d 13C/12C": -26.5, "Area 44": 10.0 * r}
            for r in range(1, 5)
        ]
    )
    b2 = Batch.from_dataframe(df_one_std, CARBON_13C)
    with pytest.raises(ValueError, match="at least 2 standards"):
        b2.apply_indirect_blank_correction(["USGS40_C"])

    with pytest.raises(ValueError, match="at least one"):
        IndirectBlankStage([])


def test_bracketing_drift_piecewise_recovery_and_uncertainty() -> None:
    # Monitor shifts linearly 0 -> +2.0 between rows 1.5 and 5.5, then stays flat (+2.0) to row 9.5
    rows = [
        {"Row": 1, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8},
        {"Row": 2, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8},
        {"Row": 3, "Identifier 1": "Sample_Ramp", "Peak Nr": 2, "d 15N/14N": 10.0 + 0.75},  # row 3.5 -> +1.0 -> 0.75
        {"Row": 4, "Identifier 1": "Sample_Ramp", "Peak Nr": 2, "d 15N/14N": 10.0 + 1.25},  # mean row 3.5 -> offset 1.0
        {"Row": 5, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": 0.2},
        {"Row": 6, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": 0.2},
        {"Row": 7, "Identifier 1": "Sample_Flat", "Peak Nr": 2, "d 15N/14N": 15.0 + 2.0},
        {"Row": 8, "Identifier 1": "Sample_Flat", "Peak Nr": 2, "d 15N/14N": 15.0 + 2.0},
        {"Row": 9, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": 0.2},
        {"Row": 10, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": 0.2},
        {"Row": 11, "Identifier 1": "USGS32", "Peak Nr": 2, "d 15N/14N": 180.0 + 2.0},
        {"Row": 12, "Identifier 1": "USGS32", "Peak Nr": 2, "d 15N/14N": 180.0 + 2.0},
    ]
    batch = Batch.from_dataframe(pd.DataFrame(rows), NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.set_drift_monitors(["USGS34"])
    batch.apply_drift_correction("USGS34", method="bracketing")

    assert isinstance(batch.stages["drift"], BracketingDriftStage)
    assert batch.drift_info is not None
    assert batch.drift_info["method"] == "bracketing"
    assert batch.drift_info["n_blocks"] == 3

    batch.process(TwoPointLinear())
    rep = batch.get_report(round_decimals=None)
    assert rep.loc["Sample_Ramp", "corrected_d15n"] == pytest.approx(10.0, abs=1e-9)
    assert rep.loc["Sample_Flat", "corrected_d15n"] == pytest.approx(15.0, abs=1e-9)
    assert batch.uncertainty_budget.loc["Sample_Flat", "pct_drift"] > 0.0


def test_quadratic_drift_recovery_and_validation() -> None:
    # Quadratic drift: d_drift(r) = 0.08 * (r - 6) + 0.03 * (r - 6)^2
    def drift(r: float) -> float:
        return 0.08 * (r - 6.0) + 0.03 * ((r - 6.0) ** 2)

    rows = [
        {"Row": 1, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8 + drift(1)},
        {"Row": 2, "Identifier 1": "USGS32", "Peak Nr": 2, "d 15N/14N": 180.0 + drift(2)},
        {"Row": 4, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8 + drift(4)},
        {"Row": 5, "Identifier 1": "Sample_Q", "Peak Nr": 2, "d 15N/14N": 25.0 + drift(5)},
        {"Row": 7, "Identifier 1": "Sample_Q", "Peak Nr": 2, "d 15N/14N": 25.0 + drift(7)},
        {"Row": 8, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8 + drift(8)},
        {"Row": 10, "Identifier 1": "USGS32", "Peak Nr": 2, "d 15N/14N": 180.0 + drift(10)},
        {"Row": 11, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8 + drift(11)},
    ]
    batch = Batch.from_dataframe(pd.DataFrame(rows), NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.set_drift_monitors(["USGS34"])
    batch.apply_drift_correction("USGS34", method="quadratic")

    assert isinstance(batch.stages["drift"], QuadraticDriftStage)
    assert batch.drift_info is not None
    assert batch.drift_info["method"] == "quadratic"
    assert batch.drift_info["c1"] == pytest.approx(0.08, abs=1e-9)
    assert batch.drift_info["c2"] == pytest.approx(0.03, abs=1e-9)

    batch.process(TwoPointLinear())
    rep = batch.get_report(round_decimals=None)
    assert rep.loc["Sample_Q", "corrected_d15n"] == pytest.approx(25.0, abs=1e-9)

    with pytest.raises(ValueError, match="Unknown drift correction method"):
        batch.apply_drift_correction("USGS34", method="cubic")


def test_indirect_blank_scale_stretch_and_correlated_covariance() -> None:
    """Verify 4-parameter IndirectBlankStage recovers exact A_blk and d_blk under non-unit scale slopes."""
    a_blk_true = 0.45
    d_blk_true = -18.0
    for slope in (0.95, 1.06):
        intercept = 1.25

        def raw_meas(a_net: float, t_true: float, m: float = slope, b: float = intercept) -> float:
            a_raw = a_net + a_blk_true
            return (a_net * (m * t_true + b) + a_blk_true * d_blk_true) / a_raw

        rows = [
            {"Row": 1, "Identifier 1": "USGS40", "Peak Nr": 2, "d 15N/14N": raw_meas(6.0, -4.52), "Area 28": 6.45},
            {"Row": 2, "Identifier 1": "USGS40", "Peak Nr": 2, "d 15N/14N": raw_meas(18.0, -4.52), "Area 28": 18.45},
            {"Row": 3, "Identifier 1": "IAEA-N1", "Peak Nr": 2, "d 15N/14N": raw_meas(8.0, 0.4), "Area 28": 8.45},
            {"Row": 4, "Identifier 1": "IAEA-N1", "Peak Nr": 2, "d 15N/14N": raw_meas(22.0, 0.4), "Area 28": 22.45},
            {"Row": 5, "Identifier 1": "USGS41a", "Peak Nr": 2, "d 15N/14N": raw_meas(7.0, 47.55), "Area 28": 7.45},
            {"Row": 6, "Identifier 1": "USGS41a", "Peak Nr": 2, "d 15N/14N": raw_meas(20.0, 47.55), "Area 28": 20.45},
            {"Row": 7, "Identifier 1": "SmallSample", "Peak Nr": 2, "d 15N/14N": raw_meas(2.0, 15.0), "Area 28": 2.45},
        ]
        batch = Batch.from_dataframe(pd.DataFrame(rows), NITROGEN)
        batch.set_anchors(["USGS40", "IAEA-N1", "USGS41a"])
        batch.apply_indirect_blank_correction(["USGS40", "IAEA-N1", "USGS41a"])
        assert batch.blank_info is not None
        assert batch.blank_info["mean_area"] == pytest.approx(a_blk_true, abs=1e-9)
        assert batch.blank_info["mean_delta"] == pytest.approx(d_blk_true, abs=1e-9)
        assert batch.blank_info["machine_scale"] == pytest.approx(slope, abs=1e-9)

        batch.process(MultiPointLinear())
        rep = batch.get_report(round_decimals=None)
        assert rep.loc["SmallSample", "corrected_d15n"] == pytest.approx(15.0, abs=1e-8)


def test_bracketing_drift_excluded_mid_block_non_unit_rows_and_clamping_alert() -> None:
    """Verify BracketingDriftStage keeps blocks intact across excluded/non-unit rows and alerts on clamping."""
    rows = [
        {"Row": 10, "Identifier 1": "Sample_Before", "Peak Nr": 2, "d 15N/14N": 5.0},
        {"Row": 20, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8},
        {"Row": 30, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": 99.0},  # Will be excluded mid-block
        {"Row": 40, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8},
        {"Row": 50, "Identifier 1": "Sample_Mid", "Peak Nr": 2, "d 15N/14N": 11.0},
        {"Row": 60, "Identifier 1": "USGS32", "Peak Nr": 2, "d 15N/14N": 181.0},
        {"Row": 70, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": 0.2},
        {"Row": 80, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": 0.2},
    ]
    batch = Batch.from_dataframe(pd.DataFrame(rows), NITROGEN)
    batch.exclude_rows([30])
    batch.set_anchors(["USGS32", "USGS34"])
    batch.set_drift_monitors(["USGS34"])
    batch.apply_drift_correction("USGS34", method="bracketing")

    assert batch.drift_info is not None
    # Two blocks (rows {20, 40} and {70, 80}), NOT split by excluded row 30 or step=10
    assert batch.drift_info["n_blocks"] == 2

    batch.process(TwoPointLinear())
    clamped = batch.alerts[batch.alerts["reason"].str.contains("Bracketing Drift Clamped", na=False)]
    assert not clamped.empty
    assert "Sample_Before" in set(clamped["sample_name"])

    # Legacy uncertainty method returns finite non-negative value
    stage = batch.stages["drift"]
    assert isinstance(stage, BracketingDriftStage)
    u_leg = stage.compute_legacy_uncertainty(pd.DataFrame({"row": [50.0]}), "pre_drift_working_value", pd.DataFrame())
    assert u_leg >= 0.0
