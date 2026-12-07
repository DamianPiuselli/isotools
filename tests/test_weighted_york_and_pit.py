"""
Unit and integration tests for WeightedLinear, YorkLinear (fit_york),
and Principle of Identical Treatment (PIT) matrix-mismatch alerts.
"""

import numpy as np
import pandas as pd
import pytest

from isotools import (
    CARBON_13C,
    NITROGEN,
    SULFUR_34S,
    Batch,
    ReferenceMaterial,
    WeightedLinear,
    YorkLinear,
    fit_york,
)


def test_fit_york_pearson_york_benchmark() -> None:
    """Verify fit_york matches York et al. (2004) / Pearson (1901) 10-point benchmark."""
    x = np.array([0.0, 0.9, 1.8, 2.6, 3.3, 4.4, 5.2, 6.1, 6.5, 7.4])
    y = np.array([5.9, 5.4, 4.4, 4.6, 3.5, 3.7, 2.8, 2.8, 2.4, 1.5])
    wx = np.array([1000.0, 1000.0, 500.0, 800.0, 200.0, 80.0, 60.0, 20.0, 1.8, 1.0])
    wy = np.array([1.0, 1.8, 4.0, 8.0, 20.0, 20.0, 70.0, 70.0, 100.0, 500.0])

    res = fit_york(x, y, sx=1.0 / np.sqrt(wx), sy=1.0 / np.sqrt(wy))
    assert res.slope == pytest.approx(-0.480533407, abs=1e-8)
    assert res.intercept == pytest.approx(5.47991022, abs=1e-7)
    assert res.slope_std_err == pytest.approx(0.057985009, abs=1e-6)
    assert res.intercept_std_err == pytest.approx(0.294970735, abs=1e-6)
    assert res.chi_squared == pytest.approx(11.866353, abs=1e-5)


def test_york_linear_primary_anchor_zero_utrue_and_joint_budget() -> None:
    """Verify YorkLinear handles primary anchor u_true=0 (IAEA-S-1) and joint Kragten drift."""
    df = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "IAEA-S-1", "Peak Nr": 2, "d 34S/32S": -0.32 + 0.05 * 1},
            {"Row": 2, "Identifier 1": "IAEA-S-1", "Peak Nr": 2, "d 34S/32S": -0.28 + 0.05 * 2},
            {"Row": 3, "Identifier 1": "IAEA-S-2", "Peak Nr": 2, "d 34S/32S": 22.58 + 0.05 * 3},
            {"Row": 4, "Identifier 1": "IAEA-S-2", "Peak Nr": 2, "d 34S/32S": 22.66 + 0.05 * 4},
            {"Row": 5, "Identifier 1": "IAEA-S-3", "Peak Nr": 2, "d 34S/32S": -32.51 + 0.05 * 5},
            {"Row": 6, "Identifier 1": "IAEA-S-3", "Peak Nr": 2, "d 34S/32S": -32.47 + 0.05 * 6},
            {"Row": 7, "Identifier 1": "Sample_S", "Peak Nr": 2, "d 34S/32S": 5.00 + 0.05 * 7},
            {"Row": 8, "Identifier 1": "Sample_S", "Peak Nr": 2, "d 34S/32S": 5.10 + 0.05 * 8},
            {"Row": 9, "Identifier 1": "IAEA-S-1", "Peak Nr": 2, "d 34S/32S": -0.30 + 0.05 * 9},
            {"Row": 10, "Identifier 1": "IAEA-S-1", "Peak Nr": 2, "d 34S/32S": -0.29 + 0.05 * 10},
        ]
    )
    batch = Batch.from_dataframe(df, SULFUR_34S)
    batch.set_anchors(["IAEA-S-1", "IAEA-S-2", "IAEA-S-3"])
    batch.set_drift_monitors(["IAEA-S-1"])
    batch.apply_drift_correction("IAEA-S-1")

    strat = YorkLinear()
    batch.process(strat)

    assert np.isfinite(strat.slope) and np.isfinite(strat.intercept)
    rep = batch.get_report(round_decimals=None)
    assert rep.loc["Sample_S", "corrected_d34s"] == pytest.approx(5.00, abs=0.20)
    assert batch.uncertainty_budget.loc["Sample_S", "pct_anchors"] > 0.0
    assert batch.uncertainty_budget.loc["Sample_S", "pct_drift"] > 0.0


def test_weighted_linear_gives_greater_weight_to_precise_anchor() -> None:
    """Anchor with tighter SEM pulls WeightedLinear fit closer than noisy anchor."""
    a1 = ReferenceMaterial("A1", d_true=0.0, u_true=0.05, target_column="d15n")
    a2 = ReferenceMaterial("A2", d_true=10.0, u_true=0.05, target_column="d15n")
    a3 = ReferenceMaterial("A3", d_true=20.0, u_true=0.05, target_column="d15n")

    df = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "A1", "Peak Nr": 2, "d 15N/14N": 0.00},
            {"Row": 2, "Identifier 1": "A1", "Peak Nr": 2, "d 15N/14N": 0.02},
            {"Row": 3, "Identifier 1": "A2", "Peak Nr": 2, "d 15N/14N": 9.00},
            {"Row": 4, "Identifier 1": "A2", "Peak Nr": 2, "d 15N/14N": 13.00},  # very noisy (mean 11.0, sem 2.0)
            {"Row": 5, "Identifier 1": "A3", "Peak Nr": 2, "d 15N/14N": 19.99},
            {"Row": 6, "Identifier 1": "A3", "Peak Nr": 2, "d 15N/14N": 20.01},
            {"Row": 7, "Identifier 1": "Sample_W", "Peak Nr": 2, "d 15N/14N": 10.00},
            {"Row": 8, "Identifier 1": "Sample_W", "Peak Nr": 2, "d 15N/14N": 10.05},
        ]
    )
    batch = Batch.from_dataframe(df, NITROGEN, custom_standards=[a1, a2, a3])
    batch.set_anchors([a1, a2, a3])
    strat = WeightedLinear()
    batch.process(strat)

    # Precise endpoints A1 (0.01) and A3 (20.00) dominate noisy midpoint A2 (11.0)
    assert strat.intercept == pytest.approx(0.01, abs=0.02)
    assert strat.slope == pytest.approx(0.9995, abs=0.01)
    assert batch.get_report(round_decimals=None).loc["Sample_W", "corrected_d15n"] == pytest.approx(10.02, abs=0.05)


def test_pit_matrix_mismatch_alerts() -> None:
    # 1. Mixed anchor matrices: calcite (IAEA-603) + caffeine (IAEA-600)
    df_mixed = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "IAEA-603", "Peak Nr": 3, "d 13C/12C": 2.46},
            {"Row": 2, "Identifier 1": "IAEA-603", "Peak Nr": 3, "d 13C/12C": 2.46},
            {"Row": 3, "Identifier 1": "IAEA-600", "Peak Nr": 3, "d 13C/12C": -27.771},
            {"Row": 4, "Identifier 1": "IAEA-600", "Peak Nr": 3, "d 13C/12C": -27.771},
        ]
    )
    b_mixed = Batch.from_dataframe(df_mixed, CARBON_13C)
    b_mixed.set_anchors(["IAEA-603", "IAEA-600_C"])
    b_mixed.detect_outliers()
    assert any(
        "PIT Advisory: Calibration anchors mix distinct chemical matrices" in r for r in b_mixed.alerts["reason"]
    )

    # 2. Homogeneous anchors (caffeine) vs sample metadata with different matrix ("soil") and matching ("caffeine")
    df_meta_test = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "USGS61", "Peak Nr": 3, "d 13C/12C": -35.05},
            {"Row": 2, "Identifier 1": "USGS61", "Peak Nr": 3, "d 13C/12C": -35.05},
            {"Row": 3, "Identifier 1": "USGS63", "Peak Nr": 3, "d 13C/12C": -1.17},
            {"Row": 4, "Identifier 1": "USGS63", "Peak Nr": 3, "d 13C/12C": -1.17},
            {"Row": 5, "Identifier 1": "Samp_Soil", "Peak Nr": 3, "d 13C/12C": -22.0},
            {"Row": 6, "Identifier 1": "Samp_Caff", "Peak Nr": 3, "d 13C/12C": -20.0},
        ]
    )
    b_pit = Batch.from_dataframe(df_meta_test, CARBON_13C)
    b_pit.set_anchors(["USGS61_C", "USGS63_C"])
    b_pit.join_metadata(
        pd.DataFrame(
            {
                "sample_name": ["Samp_Soil", "Samp_Caff"],
                "matrix": ["soil", "caffeine"],
            }
        )
    )
    b_pit.detect_outliers()
    reasons = b_pit.alerts["reason"].tolist()
    assert any(
        "Samp_Soil" in str(n) and "PIT Advisory" in r for n, r in zip(b_pit.alerts["sample_name"], reasons, strict=True)
    )
    assert not any(
        "Samp_Caff" in str(n) and "PIT Advisory" in r for n, r in zip(b_pit.alerts["sample_name"], reasons, strict=True)
    )


def test_fit_york_rejects_invalid_correlation_coefficients() -> None:
    from isotools import fit_york

    with pytest.raises(ValueError, match="\\|r\\| < 1"):
        fit_york([0.0, 10.0], [0.0, 10.0], [0.1, 0.1], [0.1, 0.1], r=[1.0, 0.0])
