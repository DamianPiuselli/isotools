"""
Unit tests for pure-Python workbench guidance, template generation, standards catalog,
workflow guardrails, Monte Carlo agreement summary, and pre-export readiness helpers.
"""

from isotools.app.guidance import (
    BLANK_MODE_DESCRIPTIONS,
    DEMO_CARDS_META,
    DRIFT_MODEL_DESCRIPTIONS,
    FIELD_HELP,
    GLOSSARY_ENTRIES,
    STRATEGY_DESCRIPTIONS,
    WORKFLOW_STEPS,
    build_builtin_standards_catalog_df,
    build_export_readiness_summary,
    build_template_csv_bytes,
    check_workflow_guardrails,
    summarize_mc_vs_kragten,
)
from isotools.app.helpers import build_demo_sequence_bytes, detect_known_standards, load_batch_from_bytes
from isotools.config import NITROGEN
from isotools.metrology import propagate_monte_carlo


def test_guidance_catalog_constants_are_non_empty() -> None:
    assert len(FIELD_HELP) >= 50
    for key, val in FIELD_HELP.items():
        assert isinstance(val, str) and val.strip() == val and len(val) > 10, f"Bad FIELD_HELP[{key}]"

    assert len(WORKFLOW_STEPS) == 6
    assert set(DEMO_CARDS_META.keys()) == {"nitrogen_ea", "water_o18", "carbonate_gasbench"}
    assert set(BLANK_MODE_DESCRIPTIONS.keys()) == {"none", "direct", "indirect"}
    assert set(DRIFT_MODEL_DESCRIPTIONS.keys()) == {"linear", "bracketing", "quadratic"}
    assert set(STRATEGY_DESCRIPTIONS.keys()) == {
        "TwoPointLinear",
        "MultiPointLinear",
        "WeightedLinear",
        "YorkLinear",
        "SinglePointOffset",
    }
    assert len(GLOSSARY_ENTRIES) >= 6


def test_template_csv_parses_cleanly_and_detects_standards() -> None:
    csv_bytes = build_template_csv_bytes()
    assert b"Identifier 1" in csv_bytes
    assert b"d 15N/14N" in csv_bytes

    batch = load_batch_from_bytes(csv_bytes, "isotools_starter_template.csv", config=NITROGEN)
    assert not batch.replicates.empty
    detected = detect_known_standards(batch)
    assert {"USGS40_N", "USGS41a_N", "IAEA-600_N"} <= set(detected)


def test_builtin_standards_catalog_scale_filtering() -> None:
    full_df = build_builtin_standards_catalog_df()
    assert not full_df.empty
    assert {"Material", "Isotope", "Scale", "d_true (‰)", "u_true (1σ, ‰)"} <= set(full_df.columns)

    vpdb_o = build_builtin_standards_catalog_df(target_column="d18o", scale="VPDB")
    assert "NBS19_O" in set(vpdb_o["Material"])
    assert "VSMOW2_O" not in set(vpdb_o["Material"])

    vsmow_o = build_builtin_standards_catalog_df(target_column="d18o", scale="VSMOW-SLAP")
    assert "VSMOW2_O" in set(vsmow_o["Material"])
    assert "NBS19_O" not in set(vsmow_o["Material"])


def test_workflow_guardrails() -> None:
    clean = check_workflow_guardrails(
        strategy="TwoPointLinear",
        anchors=["USGS40_N", "USGS41a_N"],
        controls=["IAEA-600_N"],
        exclude_first_k=None,
        memory_enabled=False,
    )
    assert clean == {"precal": [], "calibration": []}

    mem_conflict = check_workflow_guardrails(
        strategy="TwoPointLinear",
        anchors=["USGS40_N", "USGS41a_N"],
        controls=["USGS40_N"],
        exclude_first_k=1,
        memory_enabled=True,
    )
    assert len(mem_conflict["precal"]) == 1
    assert any("both Calibration Anchors and QC Controls" in w for w in mem_conflict["calibration"])

    mismatch_two = check_workflow_guardrails(
        strategy="TwoPointLinear",
        anchors=["USGS40_N", "USGS41a_N", "IAEA-600_N"],
        controls=[],
        exclude_first_k=None,
        memory_enabled=False,
    )
    assert any("exactly 2" in w for w in mismatch_two["calibration"])

    mismatch_single = check_workflow_guardrails(
        strategy="SinglePointOffset",
        anchors=["USGS40_N", "USGS41a_N"],
        controls=[],
        exclude_first_k=None,
        memory_enabled=False,
    )
    assert any("1 Calibration Anchor" in w for w in mismatch_single["calibration"])


def test_mc_agreement_and_export_readiness_summary() -> None:
    fname, dbytes, recipe = build_demo_sequence_bytes("nitrogen_ea")
    cfg = recipe.build_system_config()
    batch = load_batch_from_bytes(dbytes, fname, config=cfg)

    uncal_summary = build_export_readiness_summary(batch, recipe, processed_ok=False, active_profile=None)
    assert any(row["Audit Item"] == "Scale Calibration" and row["Status"] == "Pending" for row in uncal_summary)

    recipe.apply_to_batch(batch, process=True)
    cal_summary = build_export_readiness_summary(batch, recipe, processed_ok=True, active_profile=None)
    assert any(row["Audit Item"] == "Scale Calibration" and row["Status"] == "Ready" for row in cal_summary)

    mc_df = propagate_monte_carlo(batch, n_trials=500, seed=42)
    mc_cmp = summarize_mc_vs_kragten(batch, mc_df)
    assert mc_cmp is not None
    assert mc_cmp["n_groups"] > 0
    assert mc_cmp["max_abs_diff_uc"] >= 0.0
    assert mc_cmp["median_abs_diff_uc"] <= mc_cmp["max_abs_diff_uc"]
