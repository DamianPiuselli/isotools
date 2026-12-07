"""
Tests for PR 3.3: ISO 13528 proficiency testing scores (z, z', zeta, E_n),
Westgard / Nelson multi-rule evaluation, and tabular CUSUM charts.
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest

from isotools import QualityControlLog, compute_pt_scores, evaluate_pt_table


def _write_qc_log(tmp_path: Path, z_vals: list[float], mean: float = 10.0, sd: float = 0.2) -> QualityControlLog:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "qc_log.csv"
    n = len(z_vals)
    measured = [mean + z * sd for z in z_vals]
    df = pd.DataFrame(
        {
            "timestamp": [f"2026-01-{i + 1:02d}T09:00:00" for i in range(n)],
            "filename": [f"run_{i + 1}.xls" for i in range(n)],
            "acquisition_date": [f"2026-01-{i + 1:02d}" for i in range(n)],
            "system_name": ["Nitrogen"] * n,
            "target_column": ["d15n"] * n,
            "scale": ["AIR"] * n,
            "standard_name": ["IAEA-600"] * n,
            "true_value": [mean] * n,
            "u_true": [0.02] * n,
            "measured_value": measured,
            "combined_uncertainty": [0.05] * n,
            "bias": [m - mean for m in measured],
            "en_score": [abs(m - mean) / (2.0 * np.sqrt(0.05**2 + 0.02**2)) for m in measured],
            "within_unc": [True] * n,
        }
    )
    df.to_csv(path, index=False)
    return QualityControlLog(str(path))


def test_compute_pt_scores_iso13528_and_table():
    res = compute_pt_scores(
        x_lab=10.45,
        x_pt=10.00,
        sigma_pt=0.20,
        u_lab=0.12,
        u_pt=0.08,
        k_lab=2.0,
        k_pt=2.0,
        sample_name="PT-1",
    )
    assert res.bias == pytest.approx(0.45)
    assert res.z_score == pytest.approx(0.45 / 0.20)
    assert res.z_prime_score == pytest.approx(0.45 / np.sqrt(0.20**2 + 0.08**2))
    assert res.zeta_score == pytest.approx(0.45 / np.sqrt(0.12**2 + 0.08**2))
    assert res.en_score == pytest.approx(0.45 / np.sqrt((2 * 0.12) ** 2 + (2 * 0.08) ** 2))
    assert res.z_classification == "questionable"
    assert res.en_classification == "unsatisfactory"

    sat = compute_pt_scores(x_lab=10.10, x_pt=10.00, sigma_pt=0.20, u_lab=0.10, u_pt=0.05)
    assert sat.z_classification == "satisfactory"
    assert sat.en_classification == "satisfactory"

    unsat = compute_pt_scores(x_lab=10.70, x_pt=10.00, sigma_pt=0.20)
    assert unsat.z_classification == "unsatisfactory"

    # Batch.get_qaqc-style table support
    qaqc_like = pd.DataFrame(
        {
            "True_Value": [1.0, 20.0],
            "u_True": [0.02, 0.05],
            "corrected_d15n": [1.05, 20.40],
            "combined_uncertainty": [0.04, 0.08],
        },
        index=pd.Index(["IAEA-600", "USGS41a"], name="group_name"),
    )
    tbl = evaluate_pt_table(qaqc_like, sigma_pt=0.15)
    assert list(tbl["sample_name"]) == ["IAEA-600", "USGS41a"]
    assert tbl.loc[0, "z_classification"] == "satisfactory"
    assert tbl.loc[1, "z_classification"] == "questionable"

    # ISO 13528 §9.2.1 / §9.5: z' supersedes z when u_pt > 0.3 * sigma_pt
    zp_res = compute_pt_scores(x_lab=10.5, x_pt=10.0, sigma_pt=0.20, u_pt=0.15)
    assert zp_res.z_score == pytest.approx(2.5)
    assert zp_res.z_prime_score == pytest.approx(2.0)
    assert zp_res.z_classification == "satisfactory"

    # evaluate_pt_table picks up coverage_factor automatically when present
    qaqc_cov = qaqc_like.copy()
    qaqc_cov["coverage_factor"] = [2.5, 3.0]
    tbl_cov = evaluate_pt_table(qaqc_cov, sigma_pt=0.15)
    expected_en_1 = 0.40 / np.sqrt((3.0 * 0.08) ** 2 + (2.0 * 0.05) ** 2)
    assert tbl_cov.loc[1, "en_score"] == pytest.approx(expected_en_1)

    # NaN x_lab does not yield inf or crash classification
    nan_pt = compute_pt_scores(x_lab=float("nan"), x_pt=10.0, sigma_pt=0.2, u_lab=0.0, u_pt=0.0)
    assert np.isnan(nan_pt.en_score)
    assert nan_pt.z_classification is None
    assert nan_pt.en_classification is None


def test_westgard_rules_individual_triggers_and_clean_sequence(tmp_path):
    # Clean in-control sequence
    log_clean = _write_qc_log(tmp_path / "clean", [0.2, -0.4, 0.8, -0.5, 0.1, -0.3, 0.6, -0.2])
    w_clean = log_clean.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert (w_clean["status"] == "OK").all()
    assert not w_clean["is_out_of_control"].any()

    # Create subdirectories cleanly
    for sub in ("w12", "w13", "w22", "wr4", "w41", "w7x"):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    (tmp_path / "clean").mkdir(exist_ok=True)

    # 1_2s -> WARNING only
    log_12s = _write_qc_log(tmp_path / "w12", [0.1, 2.3, -0.2])
    w12 = log_12s.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert w12.loc[1, "rules_triggered"] == ["1_2s"]
    assert w12.loc[1, "status"] == "WARNING"
    assert bool(w12.loc[1, "is_out_of_control"]) is False

    # 1_3s -> REJECT
    log_13s = _write_qc_log(tmp_path / "w13", [0.0, 3.2])
    w13 = log_13s.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert "1_3s" in w13.loc[1, "rules_triggered"]
    assert w13.loc[1, "status"] == "REJECT"

    # 2_2s -> REJECT
    log_22s = _write_qc_log(tmp_path / "w22", [0.0, 2.2, 2.4])
    w22 = log_22s.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert "2_2s" in w22.loc[2, "rules_triggered"]
    assert w22.loc[2, "status"] == "REJECT"

    # R_4s -> REJECT
    log_r4s = _write_qc_log(tmp_path / "wr4", [2.2, -2.1])
    wr4 = log_r4s.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert "R_4s" in wr4.loc[1, "rules_triggered"]
    assert wr4.loc[1, "status"] == "REJECT"

    # 4_1s -> REJECT
    log_41s = _write_qc_log(tmp_path / "w41", [1.1, 1.3, 1.2, 1.4])
    w41 = log_41s.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert "4_1s" in w41.loc[3, "rules_triggered"]
    assert w41.loc[3, "status"] == "REJECT"

    # 7_x -> REJECT
    log_7x = _write_qc_log(tmp_path / "w7x", [-0.1, -0.3, -0.2, -0.5, -0.4, -0.1, -0.6])
    w7x = log_7x.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert "7_x" in w7x.loc[6, "rules_triggered"]
    assert w7x.loc[6, "status"] == "REJECT"


def test_cusum_detects_persistent_shift_and_charts(tmp_path):
    (tmp_path / "cusum").mkdir(exist_ok=True)
    # 4 baseline runs around 0, then sustained +1.0 sigma shift for 12 runs -> triggers C+ > 5.0
    z_seq = [0.0, 0.0, 0.0, 0.0] + [1.0] * 12
    log = _write_qc_log(tmp_path / "cusum", z_seq)

    cusum_df = log.compute_cusum("IAEA-600", target_value=10.0, target_sd=0.2, k_slack=0.5, h_limit=5.0)
    assert cusum_df["cusum_pos"].iloc[3] == 0.0
    assert bool(cusum_df["out_of_control"].any()) is True
    # Each +1.0 z adds 0.5 to C+; after 11 shifted points (index 14), C+ = 5.5 > 5.0
    assert cusum_df["cusum_pos"].iloc[14] == pytest.approx(5.5)
    assert bool(cusum_df["out_of_control"].iloc[14]) is True

    fig, ax = plt.subplots()
    ret_ax = log.plot_cusum("IAEA-600", target_value=10.0, target_sd=0.2, ax=ax)
    assert ret_ax is ax
    plt.close(fig)

    html_out = tmp_path / "cusum_chart.html"
    log.save_cusum_html("IAEA-600", str(html_out), target_value=10.0, target_sd=0.2, offline=True)
    content = html_out.read_text(encoding="utf-8")
    assert "Tabular CUSUM Control Chart: IAEA-600" in content

    # NaN measurements in QC log must be flagged MISSING in Westgard and preserved as NaN in CUSUM
    log_nan = _write_qc_log(tmp_path / "nan_qc", [0.2, float("nan"), 1.0, 1.0])
    w_nan = log_nan.evaluate_westgard_rules("IAEA-600", target_value=10.0, target_sd=0.2)
    assert w_nan.loc[1, "status"] == "MISSING"
    c_nan = log_nan.compute_cusum("IAEA-600", target_value=10.0, target_sd=0.2, k_slack=0.5)
    assert np.isnan(c_nan.loc[1, "cusum_pos"])
    assert bool(c_nan.loc[1, "out_of_control"]) is False
    assert c_nan.loc[2, "cusum_pos"] == pytest.approx(0.5)
