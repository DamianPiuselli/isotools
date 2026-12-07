"""
Comprehensive ground-truth workflow verification suite backed by the physics-based
forward CF-IRMS synthetic simulator (`tests/synthetic/`).
"""

from pathlib import Path

import numpy as np
import pytest

from isotools import (
    NITROGEN,
    WATER_H,
    WATER_O,
    Batch,
    LabProfile,
    MultiPointLinear,
    TwoPointLinear,
    WeightedLinear,
    YorkLinear,
    cochran_test,
    compute_top_down_uncertainty,
    dixon_q_test,
    evaluate_pt_table,
    generate_dual_isotope_html_report,
    grubbs_test,
    propagate_monte_carlo,
    test_homogeneity_anova,
)
from tests.synthetic import (
    InjectionSpec,
    ScaleDistortion,
    SyntheticRunSpec,
    build_dual_water_scenario,
    build_homogeneity_and_pt_scenario,
    build_indirect_blank_york_scenario,
    build_longitudinal_qc_campaign,
    build_solid_ea_cn_scenario,
    build_sulfur_workflow_scenario,
    simulate_sequence,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LIH_PROFILE_PATH = REPO_ROOT / "examples" / "profiles" / "lih_profile.toml"


def _process_water_pair(seq_h, seq_o, profile: LabProfile, auto_memory: bool = True):
    b_h = Batch.from_dataframe(seq_h.to_dataframe(), WATER_H, profile=profile)
    b_o = Batch.from_dataframe(seq_o.to_dataframe(), WATER_O, profile=profile)

    for b, monitor in ((b_h, "Buenos Aires_H"), (b_o, "Buenos Aires_O")):
        b.set_drift_monitors([monitor])
        b.apply_drift_correction(monitor, method="linear")
        if auto_memory:
            b.apply_memory_correction()
        else:
            coeffs = list(
                seq_h.ground_truth["memory"].coefficients if b is b_h else seq_o.ground_truth["memory"].coefficients
            )
            b.apply_memory_correction(coefficients=coeffs)
        ancs = (
            ["Mar_H", "Buenos Aires_H", "Mendoza_H", "Antartida_H"]
            if b is b_h
            else ["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"]
        )
        b.set_anchors(ancs)
        b.process(MultiPointLinear())
    return b_h, b_o


def test_exact_recovery_dual_water_memory_drift_and_dexcess(tmp_path):
    profile = LabProfile.from_toml(LIH_PROFILE_PATH)
    seq_h, seq_o, true_dex = build_dual_water_scenario(noise=False, with_anomalies=False)

    # 1. Explicit memory coefficients recover true values to machine precision
    b_h, b_o = _process_water_pair(seq_h, seq_o, profile, auto_memory=False)
    rep_h = b_h.get_report(round_decimals=None)
    rep_o = b_o.get_report(round_decimals=None)

    assert b_h.drift_slope == pytest.approx(0.045, abs=1e-9)
    assert b_o.drift_slope == pytest.approx(0.008, abs=1e-9)
    for sample_name, d_ex_true in true_dex.items():
        h_rec = float(rep_h.loc[sample_name, "corrected_d2h"])
        o_rec = float(rep_o.loc[sample_name, "corrected_d18o"])
        assert h_rec == pytest.approx(seq_h.ground_truth["samples"][sample_name]["d_true"], abs=1e-6)
        assert o_rec == pytest.approx(seq_o.ground_truth["samples"][sample_name]["d_true"], abs=1e-6)
        assert (h_rec - 8.0 * o_rec) == pytest.approx(d_ex_true, abs=1e-6)

    # 2. Auto-estimated Gröning memory coefficients (subject to sub-permille uncorrected drift bias)
    b_h_auto, b_o_auto = _process_water_pair(seq_h, seq_o, profile, auto_memory=True)
    assert np.allclose(b_h_auto.memory_coefficients[:2], [0.06, 0.02], atol=1e-3)
    assert np.allclose(b_o_auto.memory_coefficients[:2], [0.05, 0.015], atol=1e-3)
    for sample_name in true_dex:
        assert float(b_h_auto.get_report(round_decimals=None).loc[sample_name, "corrected_d2h"]) == pytest.approx(
            seq_h.ground_truth["samples"][sample_name]["d_true"], abs=0.05
        )
        assert float(b_o_auto.get_report(round_decimals=None).loc[sample_name, "corrected_d18o"]) == pytest.approx(
            seq_o.ground_truth["samples"][sample_name]["d_true"], abs=0.01
        )

    # Smoke test dual-isotope HTML generation with LIH profile branding
    out_html = tmp_path / "synthetic_dual_water.html"
    generate_dual_isotope_html_report(b_h, b_o, str(out_html), profile=profile)
    assert profile.name in out_html.read_text(encoding="utf-8")


def test_exact_recovery_solid_ea_blank_linearity_elemental_and_cn():
    seq_c, seq_n, metadata_df, true_cn = build_solid_ea_cn_scenario(noise=False)

    bc = Batch.from_dataframe(seq_c.to_dataframe(), seq_c.config)
    bn = Batch.from_dataframe(seq_n.to_dataframe(), seq_n.config)

    for b, seq, lin_col in (
        (bc, seq_c, "area_44"),
        (bn, seq_n, "area_28"),
    ):
        b.set_anchors(["USGS40", "USGS41a"])
        b.set_controls(["IAEA-600"])
        b.apply_blank_correction("Tin_Blank")
        # Pass true linearity area_ref so slope + blank + elemental % match exact ground truth
        b.apply_linearity_correction(
            substance_name="IAEA-600",
            area_ref=seq.ground_truth["linearity"].area_ref,
            area_column=lin_col,
        )
        b.calibrate_elemental_composition()
        b.join_metadata(metadata_df, on="sample_name")
        b.process(TwoPointLinear())

    rep_c = bc.get_report(round_decimals=None)
    rep_n = bn.get_report(round_decimals=None)

    assert bc.blank_info["mean_area"] == pytest.approx(seq_c.ground_truth["blank"].area, abs=1e-9)
    assert bc.blank_info["mean_delta"] == pytest.approx(seq_c.ground_truth["blank"].delta, abs=1e-9)
    assert bc.linearity_slope == pytest.approx(seq_c.ground_truth["linearity"].slope, abs=1e-9)
    assert bn.blank_info["mean_area"] == pytest.approx(seq_n.ground_truth["blank"].area, abs=1e-9)
    assert bn.blank_info["mean_delta"] == pytest.approx(seq_n.ground_truth["blank"].delta, abs=1e-9)
    assert bn.linearity_slope == pytest.approx(seq_n.ground_truth["linearity"].slope, abs=1e-9)

    for sname, expected_cn in true_cn.items():
        c_row = rep_c.loc[sname]
        n_row = rep_n.loc[sname]
        assert c_row["corrected_d13c"] == pytest.approx(seq_c.ground_truth["samples"][sname]["d_true"], abs=1e-7)
        assert n_row["corrected_d15n"] == pytest.approx(seq_n.ground_truth["samples"][sname]["d_true"], abs=1e-7)
        assert c_row["weight_pct_C"] == pytest.approx(seq_c.ground_truth["samples"][sname]["true_mass_pct"], abs=1e-7)
        assert n_row["weight_pct_N"] == pytest.approx(seq_n.ground_truth["samples"][sname]["true_mass_pct"], abs=1e-7)
        cn_atomic = (c_row["weight_pct_C"] / n_row["weight_pct_N"]) * (14.0067 / 12.011)
        assert cn_atomic == pytest.approx(expected_cn, abs=1e-7)


def test_exact_recovery_indirect_blank_and_york():
    seq = build_indirect_blank_york_scenario(mode="indirect_only", noise=False)
    batch = Batch.from_dataframe(seq.to_dataframe(), seq.config)
    batch.set_anchors(["USGS40", "IAEA-N1", "USGS41a"])
    batch.apply_indirect_blank_correction(["USGS40", "IAEA-N1", "USGS41a"])
    batch.process(YorkLinear())

    assert batch.blank_info["mean_area"] == pytest.approx(seq.ground_truth["blank"].area, abs=1e-9)
    assert batch.blank_info["mean_delta"] == pytest.approx(seq.ground_truth["blank"].delta, abs=1e-9)
    rep = batch.get_report(round_decimals=None)
    for sname in ("Unknown_IB_1", "Unknown_IB_2"):
        assert rep.loc[sname, "corrected_d15n"] == pytest.approx(
            seq.ground_truth["samples"][sname]["d_true"],
            abs=1e-7,
        )


@pytest.mark.parametrize("drift_method", ["quadratic", "bracketing"])
def test_exact_recovery_quadratic_and_bracketing_drift_york(drift_method):
    seq = build_indirect_blank_york_scenario(mode=drift_method, noise=False)
    batch = Batch.from_dataframe(seq.to_dataframe(), seq.config)
    batch.set_drift_monitors(["IAEA-600"])
    batch.apply_drift_correction("IAEA-600", method=drift_method)
    batch.set_anchors(["USGS40", "IAEA-N1", "USGS41a"])
    batch.set_controls(["IAEA-600"])
    batch.process(YorkLinear())

    if drift_method == "quadratic":
        assert batch.drift_info["c1"] == pytest.approx(seq.ground_truth["drift"].slope, abs=1e-9)
        assert batch.drift_info["c2"] == pytest.approx(seq.ground_truth["drift"].c2, abs=1e-9)
    else:
        assert len(batch.drift_info["block_rows"]) == 3

    rep = batch.get_report(round_decimals=None)
    for sname, s_truth in seq.ground_truth["samples"].items():
        if sname.startswith("Unknown_"):
            assert rep.loc[sname, "corrected_d15n"] == pytest.approx(s_truth["d_true"], abs=1e-7)
    qaqc = batch.get_qaqc(round_decimals=None)
    assert qaqc.loc["IAEA-600_N", "corrected_d15n"] == pytest.approx(1.0, abs=1e-7)


def test_exact_recovery_sulfur_memory_elemental_weighted():
    seq = build_sulfur_workflow_scenario(noise=False)
    batch = Batch.from_dataframe(seq.to_dataframe(), seq.config)
    batch.apply_memory_correction(coefficients=list(seq.ground_truth["memory"].coefficients))
    batch.set_anchors(["IAEA-S-1", "IAEA-S-2", "IAEA-S-3"])
    batch.set_controls(["IAEA-SO-5"])
    batch.calibrate_elemental_composition()
    batch.process(WeightedLinear())

    rep = batch.get_report(round_decimals=None)
    for sname, s_truth in seq.ground_truth["samples"].items():
        assert rep.loc[sname, "corrected_d34s"] == pytest.approx(s_truth["d_true"], abs=1e-7)
        assert rep.loc[sname, "weight_pct_S"] == pytest.approx(s_truth["true_mass_pct"], abs=1e-7)


def test_stage_call_order_invariance():
    seq_c, _, _, _ = build_solid_ea_cn_scenario(noise=False)
    df = seq_c.to_dataframe()

    b_canon = Batch.from_dataframe(df, seq_c.config)
    b_canon.apply_blank_correction("Tin_Blank")
    b_canon.apply_linearity_correction(substance_name="IAEA-600", area_column="area_44")
    b_canon.set_anchors(["USGS40", "USGS41a"])
    b_canon.set_drift_monitors(["IAEA-600"])
    b_canon.apply_drift_correction("IAEA-600", method="linear")
    b_canon.process(TwoPointLinear())

    # Register stages in reverse order
    b_rev = Batch.from_dataframe(df, seq_c.config)
    b_rev.set_drift_monitors(["IAEA-600"])
    b_rev.apply_drift_correction("IAEA-600", method="linear")
    b_rev.apply_linearity_correction(substance_name="IAEA-600", area_column="area_44")
    b_rev.apply_blank_correction("Tin_Blank")
    b_rev.set_anchors(["USGS40", "USGS41a"])
    b_rev.process(TwoPointLinear())

    rep_a = b_canon.get_report(round_decimals=None)
    rep_b = b_rev.get_report(round_decimals=None)
    assert list(rep_a.index) == list(rep_b.index)
    assert list(rep_a.columns) == list(rep_b.columns)
    assert np.allclose(rep_a.to_numpy(dtype=float), rep_b.to_numpy(dtype=float), atol=1e-12, rtol=1e-12)


def test_format_invariance_isodat_csv_dataframe(tmp_path):
    seq_c, _, _, _ = build_solid_ea_cn_scenario(noise=False)
    xlsx_path = seq_c.to_isodat_excel(tmp_path / "ea_seq.xlsx", include_ref_peaks=True)
    csv_path = seq_c.to_csv(tmp_path / "ea_seq.csv", use_isodat_headers=False)

    batches = [
        Batch(str(xlsx_path), seq_c.config),
        Batch(str(csv_path), seq_c.config),
        Batch.from_dataframe(seq_c.to_dataframe(), seq_c.config),
    ]
    reports = []
    for b in batches:
        b.set_anchors(["USGS40", "USGS41a"])
        b.apply_blank_correction("Tin_Blank")
        b.apply_linearity_correction(substance_name="IAEA-600", area_column="area_44")
        b.calibrate_elemental_composition()
        b.process(TwoPointLinear())
        reports.append(b.get_report(round_decimals=None))

    base = reports[0]
    for other in reports[1:]:
        assert list(base.index) == list(other.index)
        assert list(base.columns) == list(other.columns)
        assert np.allclose(base.to_numpy(dtype=float), other.to_numpy(dtype=float), atol=1e-12, rtol=1e-12)


def test_anomaly_detection_and_post_exclusion_recovery(tmp_path):
    profile = LabProfile.from_toml(LIH_PROFILE_PATH)
    seq_h, seq_o, _ = build_dual_water_scenario(noise=True, with_anomalies=True, seed=7)

    h_xlsx = seq_h.to_isodat_excel(tmp_path / "h_anom.xlsx", include_ref_peaks=True)
    o_xlsx = seq_o.to_isodat_excel(tmp_path / "o_anom.xlsx", include_ref_peaks=True)

    bh = Batch(str(h_xlsx), WATER_H, profile=profile)
    bo = Batch(str(o_xlsx), WATER_O, profile=profile)

    # All injected anomaly rows must surface in initial alerts
    h_alert_rows = {int(r) for r in bh.alerts["row"].dropna().tolist()}
    o_alert_rows = {int(r) for r in bo.alerts["row"].dropna().tolist()}
    assert set(seq_h.ground_truth["anomaly_rows"]).issubset(h_alert_rows)
    assert set(seq_o.ground_truth["anomaly_rows"]).issubset(o_alert_rows)

    for b, seq, monitor, ancs in (
        (bh, seq_h, "Buenos Aires_H", ["Mar_H", "Buenos Aires_H", "Mendoza_H", "Antartida_H"]),
        (bo, seq_o, "Buenos Aires_O", ["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"]),
    ):
        b.exclude_rows(seq.ground_truth["anomaly_rows"])
        b.set_drift_monitors([monitor])
        b.apply_drift_correction(monitor, method="linear")
        b.apply_memory_correction(coefficients=list(seq.ground_truth["memory"].coefficients))
        b.set_anchors(ancs)
        b.process(MultiPointLinear())

        rep = b.get_report(round_decimals=None)
        col = f"corrected_{b.config.target_column}"
        for sample_name in ("River_Water_01", "Rain_Water_01"):
            est = float(rep.loc[sample_name, col])
            exp_u = float(rep.loc[sample_name, "expanded_uncertainty"])
            d_true = seq.ground_truth["samples"][sample_name]["d_true"]
            assert abs(est - d_true) <= max(exp_u, 2.0 * b.config.method_precision)


def test_noisy_kragten_vs_monte_carlo_agreement():
    seq_c, _, _, _ = build_solid_ea_cn_scenario(noise=True, seed=99)
    batch = Batch.from_dataframe(seq_c.to_dataframe(), seq_c.config)
    batch.set_anchors(["USGS40", "USGS41a"])
    batch.set_controls(["IAEA-600"])
    batch.apply_blank_correction("Tin_Blank")
    batch.apply_linearity_correction(substance_name="IAEA-600", area_column="area_44")
    batch.process(TwoPointLinear())

    mc = propagate_monte_carlo(batch, n_trials=10_000, seed=42)
    rep = batch.get_report(round_decimals=None)
    for sname in ("Soil_Forest_01", "Soil_Estuary_02"):
        assert mc.loc[sname, "mc_mean"] == pytest.approx(float(rep.loc[sname, "corrected_d13c"]), abs=0.05)
        assert mc.loc[sname, "mc_std"] == pytest.approx(float(rep.loc[sname, "combined_uncertainty"]), rel=0.12)


def test_longitudinal_qc_homogeneity_outliers_and_pt_ground_truth(tmp_path):
    qc_log, truth = build_longitudinal_qc_campaign(tmp_path / "qc_campaign.csv")
    n_base = truth["n_baseline"]
    mean_ref = truth["true_value"]
    sd_ref = truth["baseline_sd"]

    westgard = qc_log.evaluate_westgard_rules("IAEA-600", target_value=mean_ref, target_sd=sd_ref)
    cusum = qc_log.compute_cusum("IAEA-600", target_value=mean_ref, target_sd=sd_ref, k_slack=0.5, h_limit=5.0)
    assert (westgard.iloc[:n_base]["status"] == "OK").all()
    assert not cusum.iloc[:n_base]["out_of_control"].any()
    assert westgard.iloc[n_base:]["is_out_of_control"].any()
    assert cusum.iloc[n_base:]["out_of_control"].any()

    top_down = compute_top_down_uncertainty(qc_log, "IAEA-600", target_column="d15n")
    vals = truth["measured_values"]
    bias = vals - mean_ref
    expected_uc = float(
        np.sqrt(np.var(vals, ddof=1) + np.mean(bias) ** 2 + np.var(bias, ddof=1) / len(vals) + truth["u_true"] ** 2)
    )
    assert top_down.u_combined == pytest.approx(expected_uc, rel=1e-12)

    metro = build_homogeneity_and_pt_scenario(seed=42)
    hom = test_homogeneity_anova(metro["homogeneity_matrix"], sigma_pt=0.20)
    assert hom.s_within == pytest.approx(metro["true_s_w"], abs=0.04)
    assert hom.s_between == pytest.approx(metro["true_s_bb"], abs=0.10)
    assert hom.is_sufficiently_homogeneous is False

    assert cochran_test(metro["cochran_groups"]).flagged_index == metro["cochran_outlier_idx"]
    assert grubbs_test(metro["grubbs_values"]).flagged_index == metro["grubbs_outlier_idx"]
    assert dixon_q_test(metro["dixon_values"]).flagged_index == metro["dixon_outlier_idx"]

    pt_res = evaluate_pt_table(metro["pt_table"])
    assert list(pt_res["z_classification"]) == metro["pt_expected_classes"]


@pytest.mark.slow
def test_empirical_expanded_uncertainty_coverage():
    n_runs = 80
    covered = 0
    for seed in range(n_runs):
        injs = [
            *(InjectionSpec("USGS34", -1.8, net_area=20.0) for _ in range(3)),
            *(InjectionSpec("USGS32", 180.0, net_area=20.0) for _ in range(3)),
            *(InjectionSpec("Target_Sample", 12.5, net_area=20.0) for _ in range(3)),
        ]
        seq = simulate_sequence(
            SyntheticRunSpec(
                config=NITROGEN,
                injections=injs,
                scale=ScaleDistortion(slope=1.01, intercept=1.2),
                noise_sd=0.15,
                seed=1000 + seed,
            )
        )
        batch = Batch.from_dataframe(seq.to_dataframe(), NITROGEN)
        batch.set_anchors(["USGS34", "USGS32"])
        batch.process(TwoPointLinear())
        rep = batch.get_report(round_decimals=None)
        est = float(rep.loc["Target_Sample", "corrected_d15n"])
        exp_u = float(rep.loc["Target_Sample", "expanded_uncertainty"])
        if abs(est - 12.5) <= exp_u:
            covered += 1

    coverage = covered / n_runs
    assert 0.85 <= coverage <= 1.00
