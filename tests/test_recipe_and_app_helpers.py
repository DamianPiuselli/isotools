"""
Tests for RunRecipe TOML serialization/application, LabProfile.from_toml_text,
pure-Python workbench helpers (action cues, Plotly figures, demos, byte exports),
and stlite WASM site bundling.
"""

import ast
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from isotools import CARBON_13C, NITROGEN, LabProfile, RunRecipe, TwoPointLinear
from isotools.app import (
    build_amplitude_triage_figure,
    build_calibration_figure,
    build_demo_sequence_bytes,
    build_drift_figure,
    build_linearity_figure,
    build_uncertainty_budget_figure,
    detect_known_standards,
    evaluate_blank_cue,
    evaluate_drift_cue,
    evaluate_linearity_cue,
    evaluate_memory_cue,
    export_excel_bytes,
    export_html_bytes,
    list_excel_sheets,
    load_batch_from_bytes,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LIH_PROFILE_PATH = REPO_ROOT / "examples" / "profiles" / "lih_profile.toml"
STREAMLIT_APP_PATH = REPO_ROOT / "isotools" / "app" / "streamlit_app.py"


def test_lab_profile_from_toml_text_matches_file() -> None:
    prof_file = LabProfile.from_toml(LIH_PROFILE_PATH)
    prof_text = LabProfile.from_toml_text(LIH_PROFILE_PATH.read_text(encoding="utf-8"), source_name="lih.toml")
    assert prof_text.name == prof_file.name
    assert prof_text.short_name == prof_file.short_name
    assert prof_text.default_blank_identifier == prof_file.default_blank_identifier
    assert [s.name for s in prof_text.standards] == [s.name for s in prof_file.standards]
    assert prof_text.get_blank_identifier(CARBON_13C) == "bco cap"


def test_run_recipe_toml_roundtrip_and_validation() -> None:
    recipe = RunRecipe(
        system="d15n",
        acquisition_date="2026-12-01",
        excluded_rows=[9, 2],
        exclude_first_k=1,
        anchors=["USGS40_N", "USGS41a_N"],
        controls=["IAEA-600_N"],
        drift_monitors=["IAEA-600_N"],
        memory_enabled=True,
        memory_coefficients=[0.05, 0.01],
        blank_mode="direct",
        blank_identifier="Tin_Blank",
        linearity_enabled=True,
        linearity_mode="manual",
        linearity_slope=0.025,
        linearity_slope_std_err=0.002,
        linearity_area_ref=20.0,
        drift_enabled=True,
        drift_method="quadratic",
        drift_monitor="IAEA-600_N",
        strategy="YorkLinear",
        use_method_precision=True,
        elemental_enabled=True,
        notes='Line with "quotes" and audit details.',
    )
    toml_text = recipe.to_toml()
    restored = RunRecipe.from_toml_text(toml_text)
    assert restored == recipe

    with pytest.raises(ValueError, match="Unknown isotope system"):
        RunRecipe(system="d99x")
    with pytest.raises(ValueError, match="Unknown strategy"):
        RunRecipe(strategy="InvalidStrategy")  # type: ignore[arg-type]


def test_run_recipe_apply_matches_imperative_batch_and_from_batch() -> None:
    fname, csv_bytes, demo_recipe = build_demo_sequence_bytes("nitrogen_ea")
    b_imp = load_batch_from_bytes(csv_bytes, fname, NITROGEN)
    b_imp.exclude_rows([13])
    b_imp.set_anchors(["USGS40_N", "USGS41a_N"])
    b_imp.set_controls(["IAEA-600_N"])
    b_imp.set_drift_monitors(["USGS40_N"])
    b_imp.apply_blank_correction("Tin_Blank")
    b_imp.apply_linearity_correction(substance_name="IAEA-600_N")
    b_imp.apply_drift_correction("USGS40_N", method="linear")
    b_imp.calibrate_elemental_composition()
    b_imp.process(TwoPointLinear())

    b_rec = load_batch_from_bytes(csv_bytes, fname, demo_recipe.get_system_config())
    demo_recipe.apply_to_batch(b_rec, process=True)

    rep_imp = b_imp.get_report(round_decimals=None)
    rep_rec = b_rec.get_report(round_decimals=None)
    assert list(rep_imp.index) == list(rep_rec.index)
    assert list(rep_imp.columns) == list(rep_rec.columns)
    assert np.allclose(rep_imp.to_numpy(float), rep_rec.to_numpy(float), atol=1e-12, rtol=1e-12)

    captured = RunRecipe.from_batch(b_rec, notes="re-captured")
    assert captured.excluded_rows == [13]
    assert captured.blank_mode == "direct"
    assert captured.linearity_enabled is True
    assert captured.drift_enabled is True
    assert captured.elemental_enabled is True
    assert captured.strategy == "TwoPointLinear"


def test_demos_excel_byte_loading_and_standard_detection() -> None:
    # 1. Nitrogen EA demo
    fname_n, bytes_n, rec_n = build_demo_sequence_bytes("nitrogen_ea")
    assert list_excel_sheets(bytes_n, fname_n) == []
    batch_n = load_batch_from_bytes(bytes_n, fname_n, rec_n.get_system_config())
    assert batch_n.filepath == fname_n
    detected_n = detect_known_standards(batch_n)
    assert {"USGS40_N", "USGS41a_N", "IAEA-600_N"}.issubset(set(detected_n))

    # 2. Water 18O demo + Excel sheet listing round-trip
    fname_o, bytes_o, rec_o = build_demo_sequence_bytes("water_o18")
    batch_o = load_batch_from_bytes(bytes_o, fname_o, rec_o.get_system_config())
    assert "VSMOW2_O" in detect_known_standards(batch_o)

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.read_csv(io.BytesIO(bytes_n)).to_excel(writer, sheet_name="15N_Run", index=False)
        pd.DataFrame({"note": ["meta"]}).to_excel(writer, sheet_name="Notes", index=False)
    xlsx_bytes = buf.getvalue()
    assert list_excel_sheets(xlsx_bytes, "seq.xlsx") == ["15N_Run", "Notes"]
    batch_xl = load_batch_from_bytes(xlsx_bytes, "seq.xlsx", NITROGEN, sheet_name="15N_Run")
    assert len(batch_xl.replicates) == len(batch_n.replicates)


def test_action_cues_plotly_figures_and_byte_exports() -> None:
    fname_n, bytes_n, rec_n = build_demo_sequence_bytes("nitrogen_ea")
    batch = load_batch_from_bytes(bytes_n, fname_n, NITROGEN)
    batch.exclude_rows([13])

    # Blank, linearity, and drift cues should all recommend applying on the EA demo
    cue_blk = evaluate_blank_cue(batch, "Tin_Blank")
    assert cue_blk["status"] == "recommended"
    batch.apply_blank_correction("Tin_Blank")

    cue_lin = evaluate_linearity_cue(batch, "IAEA-600_N")
    assert cue_lin["status"] == "recommended"
    batch.apply_linearity_correction(substance_name="IAEA-600_N")

    cue_drf = evaluate_drift_cue(batch, "USGS40_N")
    assert cue_drf["status"] == "recommended"

    # Memory cue should recommend on water_o18 demo and stay optional on nitrogen_ea
    assert evaluate_memory_cue(batch)["status"] == "optional"
    # Native Python ints in attrs (PyArrow/WASM JSON serialization safety)
    json.dumps(batch.replicates.attrs)
    assert all(type(x) is int for x in batch.replicates.attrs.get("all_raw_rows", []))

    fname_o, bytes_o, rec_o = build_demo_sequence_bytes("water_o18")
    batch_o = load_batch_from_bytes(bytes_o, fname_o, rec_o.get_system_config())
    assert evaluate_memory_cue(batch_o)["status"] == "recommended"

    # Full processing + all 5 Plotly figure builders + Excel/HTML byte exports
    rec_n.apply_to_batch(batch, process=True)
    assert isinstance(build_amplitude_triage_figure(batch), go.Figure)
    assert isinstance(build_linearity_figure(batch, "IAEA-600_N"), go.Figure)
    for d_method in ("linear", "bracketing", "quadratic"):
        assert isinstance(build_drift_figure(batch, "USGS40_N", method=d_method), go.Figure)
    assert isinstance(build_calibration_figure(batch), go.Figure)
    assert isinstance(build_uncertainty_budget_figure(batch), go.Figure)

    xl_bytes = export_excel_bytes(batch)
    xl = pd.ExcelFile(io.BytesIO(xl_bytes))
    assert "Results" in xl.sheet_names
    assert "Parameters" in xl.sheet_names

    from isotools.metrology import propagate_monte_carlo

    mc_df = propagate_monte_carlo(batch, n_trials=300, seed=42)
    html_bytes = export_html_bytes(
        batch,
        offline=False,
        lab_name="Workbench Test Lab",
        notes="Row 13 flyer excluded",
        mc_result=mc_df,
    )
    html_text = html_bytes.decode("utf-8")
    assert "Workbench Test Lab" in html_text
    assert "Soil_Forest_01" in html_text
    assert "Row 13 flyer excluded" in html_text
    assert "GUM-S1 Monte Carlo Verification" in html_text


def test_streamlit_app_syntax_and_wasm_site_builder(tmp_path: Path) -> None:
    ast.parse(STREAMLIT_APP_PATH.read_text(encoding="utf-8"), filename=str(STREAMLIT_APP_PATH))

    from scripts.build_wasm_site import build_site

    wheel_dir = tmp_path / "dist"
    wheel_dir.mkdir()
    dummy_wheel = wheel_dir / "isotools-0.1.0-py3-none-any.whl"
    dummy_wheel.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    out_site = build_site(output_dir=tmp_path / "_site", wheel_dir=wheel_dir, skip_build=True)
    assert (out_site / ".nojekyll").exists()
    assert (out_site / "streamlit_app.py").exists()
    assert (out_site / ".streamlit" / "config.toml").exists()
    assert (out_site / "wheels" / dummy_wheel.name).exists()
    index_html = (out_site / "index.html").read_text(encoding="utf-8")
    assert dummy_wheel.name in index_html
    assert "__ISOTOOLS_WHEEL__" not in index_html
    assert "__BUILD_ID__" not in index_html
    assert "@stlite/browser@1.13.0/build/stlite.css" in index_html
    assert "@stlite/browser@1.13.0/build/stlite.js" in index_html
