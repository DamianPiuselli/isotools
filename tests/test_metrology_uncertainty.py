"""
Tests for PR 3.1: Welch-Satterthwaite expanded uncertainty, GUM-S1 Monte Carlo
propagation, and Nordtest TR 537 top-down uncertainty estimation.
"""

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sp_stats

from isotools import (
    CARBON_13C,
    NITROGEN,
    Batch,
    MultiPointLinear,
    QualityControlLog,
    ReferenceMaterial,
    TwoPointLinear,
    compute_top_down_uncertainty,
    coverage_factor,
    propagate_monte_carlo,
    welch_satterthwaite,
)


def _make_nitrogen_df(include_blank: bool = False) -> pd.DataFrame:
    rows = [
        {"sample_name": "USGS40", "d15n": -4.60, "area_28": 20.0, "amp_28": 1500.0},
        {"sample_name": "USGS40", "d15n": -4.50, "area_28": 20.1, "amp_28": 1510.0},
        {"sample_name": "USGS40", "d15n": -4.55, "area_28": 19.9, "amp_28": 1495.0},
        {"sample_name": "USGS41a", "d15n": 47.45, "area_28": 20.0, "amp_28": 1500.0},
        {"sample_name": "USGS41a", "d15n": 47.65, "area_28": 20.2, "amp_28": 1520.0},
        {"sample_name": "USGS41a", "d15n": 47.55, "area_28": 19.8, "amp_28": 1490.0},
        {"sample_name": "IAEA-600", "d15n": 1.05, "area_28": 19.5, "amp_28": 1470.0},
        {"sample_name": "IAEA-600", "d15n": 1.15, "area_28": 19.6, "amp_28": 1480.0},
        {"sample_name": "IAEA-600", "d15n": 1.10, "area_28": 19.4, "amp_28": 1465.0},
        {"sample_name": "Sample_A", "d15n": 12.10, "area_28": 18.0, "amp_28": 1400.0},
        {"sample_name": "Sample_A", "d15n": 12.25, "area_28": 18.2, "amp_28": 1410.0},
        {"sample_name": "Sample_A", "d15n": 12.15, "area_28": 17.9, "amp_28": 1390.0},
    ]
    if include_blank:
        rows.extend(
            [
                {"sample_name": "Blank", "d15n": -2.0, "area_28": 0.48, "amp_28": 40.0},
                {"sample_name": "Blank", "d15n": -2.4, "area_28": 0.52, "amp_28": 42.0},
                {"sample_name": "Blank", "d15n": -2.2, "area_28": 0.50, "amp_28": 41.0},
            ]
        )
    return pd.DataFrame(rows)


def test_welch_satterthwaite_and_coverage_factor_analytical():
    u_c, nu_eff = welch_satterthwaite([0.3, 0.4], [4.0, float("inf")])
    assert u_c == pytest.approx(0.5, rel=1e-12)
    expected_nu = (0.5**4) / ((0.3**4) / 4.0)
    assert nu_eff == pytest.approx(expected_nu, rel=1e-12)
    assert coverage_factor(nu_eff, confidence=0.95) == pytest.approx(float(sp_stats.t.ppf(0.975, df=nu_eff)), rel=1e-12)

    u_c_b, nu_eff_b = welch_satterthwaite([0.3, 0.4], [float("inf"), float("inf")])
    assert u_c_b == pytest.approx(0.5, rel=1e-12)
    assert np.isinf(nu_eff_b)
    assert coverage_factor(nu_eff_b, confidence=0.95) == pytest.approx(float(sp_stats.norm.ppf(0.975)), rel=1e-12)
    assert coverage_factor(nu_eff, fixed_k=2.0) == pytest.approx(2.0)


def test_batch_report_expanded_uncertainty_columns_and_opt_out():
    batch = Batch.from_dataframe(_make_nitrogen_df(), NITROGEN)
    batch.set_anchors(["USGS40", "USGS41a"])
    batch.set_controls(["IAEA-600"])
    batch.process(TwoPointLinear())

    rep_default = batch.report
    for col in (
        "corrected_d15n",
        "combined_uncertainty",
        "expanded_uncertainty",
        "coverage_factor",
        "eff_dof",
        "count",
    ):
        assert col in rep_default.columns

    rep_full = batch.get_report(round_decimals=None)
    assert np.allclose(
        rep_full["expanded_uncertainty"],
        rep_full["coverage_factor"] * rep_full["combined_uncertainty"],
        rtol=1e-12,
    )
    assert (rep_full["coverage_factor"] > 1.9).all()

    rep_legacy = batch.get_report(round_decimals=None, include_expanded=False)
    assert list(rep_legacy.columns) == ["corrected_d15n", "combined_uncertainty", "count"]


def test_monte_carlo_agrees_with_kragten_linear_and_with_blank():
    anchors = [
        ReferenceMaterial(name="A1", d_true=-20.0, u_true=0.05),
        ReferenceMaterial(name="A2", d_true=0.0, u_true=0.04),
        ReferenceMaterial(name="A3", d_true=20.0, u_true=0.05),
    ]
    df = pd.DataFrame(
        [
            {"sample_name": "A1", "d13c": -19.8, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A1", "d13c": -20.0, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A1", "d13c": -20.2, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A2", "d13c": 0.1, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A2", "d13c": -0.1, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A2", "d13c": 0.0, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A3", "d13c": 19.9, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A3", "d13c": 20.1, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "A3", "d13c": 20.0, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "Smp", "d13c": 5.0, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "Smp", "d13c": 5.2, "area_44": 10.0, "amp_44": 1000.0},
            {"sample_name": "Smp", "d13c": 5.1, "area_44": 10.0, "amp_44": 1000.0},
        ]
    )
    batch = Batch.from_dataframe(df, CARBON_13C, custom_standards=anchors)
    batch.set_anchors(["A1", "A2", "A3"])
    batch.process(MultiPointLinear())

    mc = propagate_monte_carlo(batch, n_trials=20_000, seed=42)
    summary = batch.summary
    assert mc.loc["Smp", "mc_mean"] == pytest.approx(float(summary.loc["Smp", "corrected_d13c"]), abs=0.02)
    assert mc.loc["Smp", "mc_std"] == pytest.approx(float(summary.loc["Smp", "combined_uncertainty"]), rel=0.05)

    # Also test non-linear BlankStage pipeline
    batch_blk = Batch.from_dataframe(_make_nitrogen_df(include_blank=True), NITROGEN)
    batch_blk.apply_blank_correction("Blank")
    batch_blk.set_anchors(["USGS40", "USGS41a"])
    batch_blk.process(TwoPointLinear())

    mc_blk = propagate_monte_carlo(batch_blk, n_trials=10_000, seed=123)
    assert not mc_blk.isna().any().any()
    assert (mc_blk["mc_ci_low"] < mc_blk["mc_mean"]).all()
    assert (mc_blk["mc_mean"] < mc_blk["mc_ci_high"]).all()
    assert (mc_blk["mc_half_width"] > 0.0).all()
    assert mc_blk.loc["Sample_A", "mc_mean"] == pytest.approx(
        float(batch_blk.summary.loc["Sample_A", "corrected_d15n"]), abs=0.03
    )


def test_top_down_nordtest_uncertainty_from_log_and_dataframe(tmp_path):
    log_path = tmp_path / "qc_log.csv"
    qc_log = QualityControlLog(str(log_path))

    measured_vals = np.array([1.05, 0.98, 1.12, 1.02, 1.08, 1.01])
    true_val = 1.00
    u_true = 0.02
    rows = pd.DataFrame(
        {
            "timestamp": [f"2026-01-0{i + 1}T10:00:00" for i in range(len(measured_vals))],
            "filename": [f"run_{i}.xls" for i in range(len(measured_vals))],
            "acquisition_date": [f"2026-01-0{i + 1}" for i in range(len(measured_vals))],
            "system_name": ["Nitrogen"] * len(measured_vals),
            "target_column": ["d15n"] * len(measured_vals),
            "scale": ["AIR"] * len(measured_vals),
            "standard_name": ["IAEA-600"] * len(measured_vals),
            "true_value": [true_val] * len(measured_vals),
            "u_true": [u_true] * len(measured_vals),
            "measured_value": measured_vals,
            "combined_uncertainty": [0.05] * len(measured_vals),
            "bias": measured_vals - true_val,
            "en_score": np.abs(measured_vals - true_val) / (2.0 * np.sqrt(0.05**2 + u_true**2)),
            "within_unc": [True] * len(measured_vals),
        }
    )
    rows.to_csv(log_path, index=False)

    res_log = compute_top_down_uncertainty(qc_log, "IAEA-600", target_column="d15n", k=2.0)
    res_df = compute_top_down_uncertainty(rows, "IAEA-600", target_column="d15n", k=2.0)

    expected_u_rw = float(np.std(measured_vals, ddof=1))
    bias = measured_vals - true_val
    expected_mean_bias = float(np.mean(bias))
    expected_sd_bias = float(np.std(bias, ddof=1))
    expected_u_bias = float(np.sqrt(expected_mean_bias**2 + (expected_sd_bias**2) / len(measured_vals) + u_true**2))
    expected_uc = float(np.sqrt(expected_u_rw**2 + expected_u_bias**2))

    assert res_log.n_runs == res_df.n_runs
    assert res_log.u_rw == pytest.approx(res_df.u_rw, rel=1e-12)
    assert res_log.u_bias == pytest.approx(res_df.u_bias, rel=1e-12)
    assert res_log.u_combined == pytest.approx(res_df.u_combined, rel=1e-12)
    assert res_log.expanded_uncertainty == pytest.approx(res_df.expanded_uncertainty, rel=1e-12)
    assert res_log.n_runs == len(measured_vals)
    assert res_log.u_rw == pytest.approx(expected_u_rw)
    assert res_log.u_bias == pytest.approx(expected_u_bias)
    assert res_log.u_combined == pytest.approx(expected_uc)
    assert res_log.expanded_uncertainty == pytest.approx(2.0 * expected_uc)

    with pytest.raises(ValueError, match="at least 2"):
        compute_top_down_uncertainty(rows.iloc[:1], "IAEA-600")

    # NaN entries in log must be filtered out rather than poisoning Nordtest estimate
    rows_nan = pd.concat(
        [rows, pd.DataFrame([{**rows.iloc[0].to_dict(), "measured_value": float("nan"), "bias": float("nan")}])],
        ignore_index=True,
    )
    res_nan = compute_top_down_uncertainty(rows_nan, "IAEA-600", target_column="d15n", k=2.0)
    assert res_nan.n_runs == len(measured_vals)
    assert res_nan.u_combined == pytest.approx(expected_uc, rel=1e-12)


def test_type_b_anchors_and_bracketing_dof_and_student_t_mc():
    from isotools import WATER_H

    # Pure Type B anchors (identical replicates floored by method_precision + Type B u_true)
    # must yield eff_dof = inf and k = 1.95996...
    df_ws = pd.DataFrame(
        {
            "row": [1, 2, 3, 4, 5, 6],
            "sample_name": ["VSMOW2", "VSMOW2", "GISP", "GISP", "SampleA", "SampleA"],
            "d2h": [0.0, 0.0, -189.5, -189.5, -95.0, -95.0],
            "amp_2": [2000.0] * 6,
        }
    )
    b_ws = Batch.from_dataframe(df_ws, WATER_H)
    b_ws.set_anchors(["VSMOW2", "GISP"])
    b_ws.process(TwoPointLinear())
    assert np.isinf(b_ws.summary["eff_dof"]).all()
    assert np.allclose(b_ws.summary["coverage_factor"], float(sp_stats.norm.ppf(0.975)), rtol=1e-12)

    # 2-block BracketingDriftStage with 5 replicates/block (dof=4 each), NOT n_blocks - 1 = 1
    df_br = pd.DataFrame(
        {
            "row": list(range(1, 16)),
            "sample_name": ["IAEA-600"] * 5
            + ["USGS40", "USGS40", "SampleA", "SampleA", "USGS41a", "USGS41a"]
            + ["IAEA-600"] * 4,
            "d15n": [1.0, 1.4, 0.6, 1.3, 0.7, -4.52, -4.50, 10.0, 10.05, 47.55, 47.50, 1.8, 2.2, 1.4, 1.9],
            "amp_28": [2000.0] * 15,
        }
    )
    b_br = Batch.from_dataframe(df_br, NITROGEN)
    b_br.set_anchors(["USGS40", "USGS41a"])
    b_br.set_drift_monitors(["IAEA-600"])
    b_br.apply_drift_correction("IAEA-600", method="bracketing")
    b_br.process(TwoPointLinear())
    assert float(b_br.summary.loc["SampleA", "eff_dof"]) > 10.0

    # coverage_factor invalid DoF check
    with pytest.raises(ValueError, match="eff_dof"):
        coverage_factor(0.0)

    # Monte Carlo student_t distribution uses t-draws for empirical Type A (SD > method_precision)
    df_emp = pd.DataFrame(
        [
            {"sample_name": "USGS40", "d15n": -4.90, "amp_28": 1500.0},
            {"sample_name": "USGS40", "d15n": -4.50, "amp_28": 1500.0},
            {"sample_name": "USGS40", "d15n": -4.10, "amp_28": 1500.0},
            {"sample_name": "USGS41a", "d15n": 47.10, "amp_28": 1500.0},
            {"sample_name": "USGS41a", "d15n": 47.55, "amp_28": 1500.0},
            {"sample_name": "USGS41a", "d15n": 48.00, "amp_28": 1500.0},
            {"sample_name": "Sample_A", "d15n": 11.70, "amp_28": 1500.0},
            {"sample_name": "Sample_A", "d15n": 12.15, "amp_28": 1500.0},
            {"sample_name": "Sample_A", "d15n": 12.60, "amp_28": 1500.0},
        ]
    )
    batch = Batch.from_dataframe(df_emp, NITROGEN)
    batch.set_anchors(["USGS40", "USGS41a"])
    batch.process(TwoPointLinear())
    mc_norm = propagate_monte_carlo(batch, n_trials=10_000, seed=7, distribution="normal")
    mc_t = propagate_monte_carlo(batch, n_trials=10_000, seed=7, distribution="student_t")
    assert mc_t.loc["Sample_A", "mc_half_width"] > mc_norm.loc["Sample_A", "mc_half_width"]
