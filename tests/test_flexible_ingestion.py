"""
Tests for flexible CF-IRMS ingestion, technique/scale selection, scale-safe standards,
LabProfile serialization, RunRecipe [ingestion] round-trips, and GasBench carbonate demo.
"""

from pathlib import Path

import pandas as pd
import pytest

from isotools import (
    CARBON_13C,
    CARBONATE_O,
    WATER_O,
    Batch,
    IngestionSpec,
    LabProfile,
    ReferenceMaterial,
    RunRecipe,
    SystemProfileOverride,
    TwoPointLinear,
    build_config_from_ingestion,
    scales_compatible,
)
from isotools.app.helpers import (
    apply_rm_editor_edits,
    build_demo_sequence_bytes,
    build_selected_rm_editor_df,
    detect_known_standards,
    evaluate_blank_cue,
    evaluate_linearity_cue,
    export_excel_bytes,
    export_html_bytes,
    list_compatible_standard_names,
    load_batch_from_bytes,
)
from isotools.profiles.ingestion import (
    detect_delimiter,
    detect_header_row,
    guess_column_map,
    summarize_peak_candidates,
)
from isotools.standards import (
    IAEA603_O,
    IAEA_CH6,
    LSVEC_C,
    NBS18_O,
    NBS19_O,
    USGS64_C,
    USGS64_N,
    USGS65_C,
    USGS65_N,
    USGS66_C,
    USGS66_N,
    get_standard,
)


def test_scale_compatibility_carbonate_vs_water_d18o() -> None:
    """VPDB carbonate O18 and VSMOW-SLAP water O18 standards must be isolated cleanly."""
    assert scales_compatible("VPDB", "VPDB")
    assert not scales_compatible("VSMOW-SLAP", "VPDB")
    assert not scales_compatible("VPDB", "VSMOW-SLAP")

    assert get_standard("NBS19", target_column="d18o", scale="VPDB") is NBS19_O
    assert get_standard("IAEA-603", target_column="d18o", scale="VPDB") is IAEA603_O
    assert get_standard("NBS18", target_column="d18o", scale="VPDB") is NBS18_O
    assert get_standard("VSMOW2", target_column="d18o", scale="VPDB") is None
    assert get_standard("NBS19", target_column="d18o", scale="VSMOW-SLAP") is None

    df_vpdb = pd.DataFrame(
        {
            "row": [1, 2, 3],
            "sample_name": ["NBS19", "NBS18", "Calcite_1"],
            "d18o": [-3.1, -24.1, -10.5],
        }
    )
    b_vpdb = Batch.from_dataframe(df_vpdb, config=CARBONATE_O)
    b_vpdb.set_anchors(["NBS19", "NBS18"])
    b_vpdb.process(TwoPointLinear())
    assert pytest.approx(b_vpdb.summary.loc["Calcite_1", "corrected_d18o"], abs=1e-6) == -9.6

    # Attempting to register a VSMOW-SLAP standard on a VPDB batch raises clear scale mismatch error
    with pytest.raises(ValueError, match="incompatible with the active batch scale 'VPDB'"):
        b_vpdb.set_anchors(["VSMOW2", "SLAP2"])

    # Attempting to register NBS19 on a VSMOW-SLAP water batch raises scale mismatch error
    df_water = pd.DataFrame(
        {
            "row": [1, 2, 3],
            "sample_name": ["VSMOW2", "SLAP2", "NBS19"],
            "peak_nr": [4, 4, 4],
            "d18o": [0.0, -55.5, -3.0],
        }
    )
    b_water = Batch.from_dataframe(df_water, config=WATER_O)
    with pytest.raises(ValueError, match="incompatible with the active batch scale 'VSMOW-SLAP'"):
        b_water.set_anchors(["NBS19", "SLAP2"])


def test_carbon_vpdb_vs_legacy_vpdb_lsvec_compatibility() -> None:
    """LSVEC resolves only on VPDB-LSVEC, while VPDB standards work on both."""
    assert scales_compatible("VPDB", "VPDB-LSVEC")
    assert not scales_compatible("VPDB-LSVEC", "VPDB")

    assert get_standard("LSVEC", target_column="d13c", scale="VPDB") is None
    assert get_standard("LSVEC", target_column="d13c", scale="VPDB-LSVEC") is LSVEC_C

    cfg_legacy = build_config_from_ingestion(CARBON_13C, IngestionSpec(scale="VPDB-LSVEC", peak_filter_mode="none"))
    df_legacy = pd.DataFrame(
        {
            "row": [1, 2, 3],
            "sample_name": ["NBS19", "LSVEC", "Carbonate_Unknown"],
            "d13c": [2.05, -46.50, -22.225],
        }
    )
    batch = Batch.from_dataframe(df_legacy, config=cfg_legacy)
    batch.set_anchors(["NBS19", "LSVEC"])
    batch.process(TwoPointLinear())
    assert pytest.approx(batch.summary.loc["Carbonate_Unknown", "corrected_d13c"], abs=1e-6) == -22.325


def test_ionos_semicolon_comma_decimal_preamble_rowless_pipeline(tmp_path: Path) -> None:
    """
    Golden workflow: Elementar ionOS CSV with 3 preamble lines, ';' delimiter, ',' decimal,
    no Row, no Peak Nr, custom Peak Area feeding direct blank + linearity + TwoPointLinear.
    Must match an identical DataFrame loaded natively within 1e-12.
    """
    raw_rows = [
        ("EmptyTin", -3.000, 0.500),
        ("EmptyTin", -3.000, 0.500),
        ("USGS40", -25.800, 10.000),
        ("USGS40", -25.600, 20.000),
        ("USGS40", -25.400, 30.000),
        ("USGS40", -25.200, 40.000),
        ("USGS41a", 37.500, 20.000),
        ("Sample_Leaf", -28.200, 20.000),
    ]
    lines = [
        "# Exported from ionOS",
        "# Operator: Lab User",
        "# Batch: Plants-2026",
        "Sample;d13C_raw;Peak Area",
    ]
    for name, d_val, a_val in raw_rows:
        d_str = f"{d_val:.3f}".replace(".", ",")
        a_str = f"{a_val:.3f}".replace(".", ",")
        lines.append(f"{name};{d_str};{a_str}")
    csv_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    csv_path = tmp_path / "ionos_plants.csv"
    csv_path.write_bytes(csv_bytes)

    assert detect_delimiter(csv_bytes, "ionos_plants.csv") == ";"
    hdr = detect_header_row(csv_bytes, "ionos_plants.csv", delimiter=";")
    assert hdr == 3

    _, guessed = guess_column_map(["Sample", "d13C_raw", "Peak Area"], target_column="d13c")
    assert guessed["sample_name"] == "Sample"
    assert guessed["raw_delta"] == "d13C_raw"
    assert guessed["area"] == "Peak Area"

    spec = IngestionSpec(
        vendor_preset="ionos",
        technique="ea_irms",
        scale="VPDB",
        header_row=hdr,
        delimiter=";",
        decimal=",",
        column_map=guessed,
        peak_filter_mode="none",
    )
    cfg = build_config_from_ingestion(CARBON_13C, spec)
    batch_csv = Batch(str(csv_path), config=cfg, header_row=hdr, delimiter=";", decimal=",")
    batch_csv.set_anchors(["USGS40", "USGS41a"])
    batch_csv.apply_blank_correction("EmptyTin")
    batch_csv.apply_linearity_correction(substance_name="USGS40")
    batch_csv.process(TwoPointLinear())

    # Compare against exact clean numeric DataFrame oracle
    df_oracle = pd.DataFrame(
        {
            "row": list(range(1, len(raw_rows) + 1)),
            "sample_name": [r[0] for r in raw_rows],
            "d13c": [r[1] for r in raw_rows],
            "area_all": [r[2] for r in raw_rows],
        }
    )
    cfg_oracle = build_config_from_ingestion(CARBON_13C, IngestionSpec(peak_filter_mode="none"))
    batch_oracle = Batch.from_dataframe(df_oracle, config=cfg_oracle)
    batch_oracle.set_anchors(["USGS40", "USGS41a"])
    batch_oracle.apply_blank_correction("EmptyTin")
    batch_oracle.apply_linearity_correction(substance_name="USGS40")
    batch_oracle.process(TwoPointLinear())

    assert batch_csv.summary is not None and batch_oracle.summary is not None
    assert (
        abs(
            float(batch_csv.summary.loc["Sample_Leaf", "corrected_d13c"])
            - float(batch_oracle.summary.loc["Sample_Leaf", "corrected_d13c"])
        )
        < 1e-12
    )
    assert (
        abs(
            float(batch_csv.summary.loc["Sample_Leaf", "combined_uncertainty"])
            - float(batch_oracle.summary.loc["Sample_Leaf", "combined_uncertainty"])
        )
        < 1e-12
    )


def test_gasbench_multi_peak_and_custom_peak_selection(tmp_path: Path) -> None:
    """Tests visual peak summary, arbitrary Peak Nr == 7, and multi-peak [4, 5] filtering."""
    records = []
    for row_id, (sname, base_d) in enumerate([("NBS19", -2.2), ("NBS18", -23.2), ("SampleX", -11.0)], start=1):
        for p in (1, 2, 3, 4, 5, 7):
            d_val = 0.0 if p <= 3 else base_d
            amp = 4100.0 if p <= 3 else (2800.0 if p == 7 else 2200.0)
            records.append(
                {
                    "Run #": row_id,
                    "Sample ID": sname,
                    "Peak": p,
                    "18O/16O": d_val,
                    "Peak Height": amp,
                }
            )
    raw_df = pd.DataFrame(records)
    summary = summarize_peak_candidates(raw_df, peak_col="Peak", amp_col="Peak Height", sample_col="Sample ID")
    assert set(summary["value"].tolist()) == {1, 2, 3, 4, 5, 7}
    assert float(summary.loc[summary["value"] == 7, "median_amplitude"].iloc[0]) == 2800.0

    xlsx_path = tmp_path / "gasbench.xlsx"
    raw_df.to_excel(xlsx_path, index=False)

    # Single arbitrary peak = 7
    spec_7 = IngestionSpec(
        technique="gasbench",
        scale="VPDB",
        column_map={
            "row": "Run #",
            "sample_name": "Sample ID",
            "peak_nr": "Peak",
            "raw_delta": "18O/16O",
            "amplitude": "Peak Height",
        },
        peak_filter_mode="values",
        peak_filter_column="Peak",
        peak_filter_values=[7],
    )
    b7 = Batch(str(xlsx_path), build_config_from_ingestion(CARBONATE_O, spec_7))
    assert len(b7.replicates) == 3
    assert set(b7.replicates["peak_nr"].unique()) == {7}

    # Multi-peak [4, 5]
    spec_45 = IngestionSpec(
        technique="gasbench",
        scale="VPDB",
        column_map=spec_7.column_map,
        peak_filter_mode="values",
        peak_filter_column="Peak",
        peak_filter_values=[4, 5],
    )
    b45 = Batch(str(xlsx_path), build_config_from_ingestion(CARBONATE_O, spec_45))
    assert len(b45.replicates) == 6
    assert set(b45.replicates["peak_nr"].unique()) == {4, 5}


def test_custom_analyte_and_scale_recipe_pipeline() -> None:
    """Custom isotope system + custom ReferenceMaterials execute cleanly via RunRecipe."""
    df = pd.DataFrame(
        {
            "Specimen": ["Std_Low", "Std_Low", "Std_High", "Std_High", "Unknown_1", "Unknown_1"],
            "d_Cl_raw": [-4.5, -4.4, 5.5, 5.6, 0.5, 0.6],
        }
    )
    stds = [
        ReferenceMaterial("Std_Low", d_true=-5.0, u_true=0.05, target_column="d37cl", scale="SMOC"),
        ReferenceMaterial("Std_High", d_true=5.0, u_true=0.05, target_column="d37cl", scale="SMOC"),
    ]
    recipe = RunRecipe(
        system="custom",
        technique="generic_cfirms",
        scale="SMOC",
        custom_analyte_name="Chlorine (37Cl)",
        custom_target_column="d37cl",
        custom_element_symbol="Cl",
        column_map={"sample_name": "Specimen", "raw_delta": "d_Cl_raw"},
        peak_filter_mode="none",
        anchors=["Std_Low", "Std_High"],
    )
    toml_txt = recipe.to_toml()
    restored = RunRecipe.from_toml_text(toml_txt)
    assert restored.system == "custom"
    assert restored.custom_target_column == "d37cl"
    assert restored.scale == "SMOC"

    cfg = restored.build_system_config()
    batch = Batch.from_dataframe(df, config=cfg, custom_standards=stds)
    restored.apply_to_batch(batch, process=True)
    assert batch.summary is not None
    assert "corrected_d37cl" in batch.summary.columns
    assert pytest.approx(float(batch.summary.loc["Unknown_1", "corrected_d37cl"]), abs=1e-6) == 0.0


def test_lab_profile_toml_roundtrip_with_ingestion_fields(tmp_path: Path) -> None:
    """LabProfile.to_toml() / from_toml() preserves full ingestion mapping and working standards."""
    prof = LabProfile(
        name="Cordoba Isotope Lab",
        short_name="CIL",
        default_blank_identifier="BlankCap",
        standards=[
            ReferenceMaterial(
                name="CIL_Calc_A",
                d_true=-4.2,
                u_true=0.05,
                aliases=["CalcA"],
                target_column="d18o",
                scale="VPDB",
                category="working",
                matrix="calcite",
            )
        ],
        systems={
            "d18o": SystemProfileOverride(
                method_precision=0.08,
                blank_identifier="AcidBlank",
                scale="VPDB",
                technique="gasbench",
                header_row=2,
                delimiter=";",
                decimal=",",
                column_map={"sample_name": "Sample ID", "raw_delta": "d18O_raw", "peak_nr": "Peak"},
                peak_filter_mode="values",
                peak_filter_column="Peak",
                peak_filter_values=[5],
            )
        },
    )
    toml_path = tmp_path / "cil_profile.toml"
    prof.save_toml(toml_path)
    loaded = LabProfile.from_toml(toml_path)

    assert loaded.name == "Cordoba Isotope Lab"
    assert loaded.default_blank_identifier == "BlankCap"
    assert len(loaded.standards) == 1
    assert loaded.standards[0].scale == "VPDB"
    assert "d18o" in loaded.systems
    ov = loaded.systems["d18o"]
    assert ov.technique == "gasbench"
    assert ov.scale == "VPDB"
    assert ov.header_row == 2
    assert ov.delimiter == ";"
    assert ov.decimal == ","
    assert ov.column_map == {"sample_name": "Sample ID", "raw_delta": "d18O_raw", "peak_nr": "Peak"}
    assert ov.peak_filter_mode == "values"
    assert ov.peak_filter_values == [5]

    cfg = loaded.apply_to_config(CARBONATE_O)
    assert cfg.method_precision == 0.08
    assert cfg.scale == "VPDB"
    assert cfg.sample_peak_nr == 5
    assert cfg.column_mapping["Sample ID"] == "sample_name"


def test_carbonate_gasbench_demo_end_to_end() -> None:
    """Built-in carbonate_gasbench demo loads via flexible ingestion, calibrates on VPDB, and exports cleanly."""
    fname, dbytes, recipe = build_demo_sequence_bytes("carbonate_gasbench")
    assert recipe.technique == "gasbench"
    assert recipe.scale == "VPDB"
    assert recipe.header_row == 2
    assert recipe.peak_filter_values == [5]

    cfg = recipe.build_system_config()
    batch = load_batch_from_bytes(
        dbytes,
        fname,
        config=cfg,
        header_row=recipe.header_row,
        delimiter=recipe.delimiter,
        decimal=recipe.decimal,
    )
    assert len(batch.replicates) == 10
    assert set(batch.replicates["peak_nr"].unique()) == {5}

    detected = detect_known_standards(batch)
    assert set(detected) >= {"NBS19_O", "NBS18_O", "IAEA-603_O"}

    recipe.apply_to_batch(batch, process=True)
    assert batch.summary is not None
    assert "Calcite_Core_A" in batch.summary.index
    assert "Calcite_Core_B" in batch.summary.index
    assert abs(float(batch.summary.loc["Calcite_Core_A", "corrected_d18o"]) - (-6.475)) < 0.05

    qaqc = batch.get_qaqc()
    assert "IAEA-603_O" in qaqc.index

    xlsx = export_excel_bytes(batch)
    html = export_html_bytes(batch, offline=False)
    assert len(xlsx) > 1000
    assert len(html) > 1000


def test_shared_peak_area_and_amplitude_column_mapping(tmp_path: Path) -> None:
    """
    Regression test: mapping the same raw column (e.g. 'Peak area') to both `area` and `amplitude`
    must preserve `area_all` rather than overwriting it with `amp_*`.
    """
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["IonOS Bulk Summary", None, None, None, None])
    ws.append(["Position", "Identity", "Measured isotope delta", "Peak area", "Dilution"])
    ws.append([None, None, None, None, None])
    ws.append([None, None, "‰", "mV.s", "%"])
    ws.append([1, "Blank", -21.3076, 2.4458, 0])
    ws.append([2, "Blank", -21.1000, 2.5000, 0])
    ws.append([3, "USGS40", -27.5974, 209.445, 0])
    ws.append([4, "USGS40", -27.5500, 240.000, 0])
    ws.append([5, "USGS40", -27.5100, 270.000, 0])
    ws.append([6, "USGS41a", 33.8052, 220.414, 0])
    ws.append([7, "QC", -29.5308, 355.189, 0])

    xlsx_path = tmp_path / "ionos_summary.xlsx"
    wb.save(xlsx_path)
    raw_bytes = xlsx_path.read_bytes()

    hdr = detect_header_row(raw_bytes, "ionos_summary.xlsx")
    assert hdr == 1

    _, guessed = guess_column_map(
        ["Position", "Identity", "Measured isotope delta", "Peak area", "Dilution"],
        target_column="d13c",
    )
    assert guessed["row"] == "Position"
    assert guessed["sample_name"] == "Identity"
    assert guessed["raw_delta"] == "Measured isotope delta"
    assert guessed["area"] == "Peak area"

    spec = IngestionSpec(
        technique="ea_irms",
        scale="VPDB",
        header_row=hdr,
        column_map={
            **guessed,
            "amplitude": "Peak area",  # User shares the same column for both area & amplitude
        },
        peak_filter_mode="none",
    )
    cfg = build_config_from_ingestion(CARBON_13C, spec)
    assert cfg.area_column == "area_all"
    assert cfg.amplitude_column == "area_all"
    assert cfg.column_mapping["Peak area"] == "area_all"

    batch = load_batch_from_bytes(raw_bytes, "ionos_summary.xlsx", config=cfg, header_row=hdr)
    assert "area_all" in batch.replicates.columns
    assert batch.find_preferred_area_column(batch.replicates) == "area_all"

    blk_cue = evaluate_blank_cue(batch, "Blank")
    assert blk_cue["status"] != "unavailable"
    lin_cue = evaluate_linearity_cue(batch, "USGS40")
    assert lin_cue["status"] != "unavailable"

    batch.apply_blank_correction("Blank")
    assert batch.blank_correction_applied
    batch.apply_linearity_correction(substance_name="USGS40")
    assert batch.linearity_correction_applied


def test_usgs64_66_glycine_standards_resolution() -> None:
    """USGS64, USGS65, USGS66 glycine RMs resolve cleanly for d13c and d15n."""
    assert get_standard("USGS64", target_column="d13c", scale="VPDB") is USGS64_C
    assert get_standard("USGS65", target_column="d13c", scale="VPDB-LSVEC") is USGS65_C
    assert get_standard("USGS66", target_column="d13c", scale="VPDB") is USGS66_C
    assert get_standard("USGS64", target_column="d15n", scale="AIR-N2") is USGS64_N
    assert get_standard("USGS65", target_column="d15n", scale="AIR-N2") is USGS65_N
    assert get_standard("USGS66", target_column="d15n", scale="AIR-N2") is USGS66_N


def test_tab3_rm_editor_new_alias_and_override() -> None:
    """
    Tests Tab 3 RM editor helpers for:
      1. Defining a brand-new in-house RM ('QC'),
      2. Mapping an unknown alias ('CH6_local' -> 'IAEA-CH-6'), and
      3. Overriding a recognized built-in RM ('USGS40_C') while preserving sequence aliases.
    """
    compat_c = list_compatible_standard_names("d13c", scale="VPDB")
    assert "USGS40_C" in compat_c and "IAEA-CH-6" in compat_c
    assert "LSVEC" not in compat_c

    orig_df, missing = build_selected_rm_editor_df(
        ["USGS40_C", "USGS41a_C", "QC", "CH6_local"],
        target_column="d13c",
        scale="VPDB",
    )
    assert set(missing) == {"QC", "CH6_local"}
    assert orig_df.loc[orig_df["name"] == "USGS40_C", "status"].iloc[0] == "Built-in (USGS40_C)"
    assert orig_df.loc[orig_df["name"] == "QC", "status"].iloc[0] == "Missing"

    edited = orig_df.copy()
    # 1. Fill in brand-new QC RM
    edited.loc[edited["name"] == "QC", "d_true"] = -28.82
    edited.loc[edited["name"] == "QC", "u_true"] = 0.05
    # 2. Alias CH6_local -> IAEA-CH-6
    edited.loc[edited["name"] == "CH6_local", "alias_of"] = "IAEA-CH-6"
    # 3. Override recognized USGS40_C
    edited.loc[edited["name"] == "USGS40_C", "d_true"] = -26.42
    edited.loc[edited["name"] == "USGS40_C", "u_true"] = 0.05

    custom_df = apply_rm_editor_edits(
        edited_df=edited,
        original_df=orig_df,
        existing_custom_df=pd.DataFrame(),
        target_column="d13c",
        default_scale="VPDB",
    )
    assert set(custom_df["name"]) == {"QC", "CH6_local", "USGS40_C"}

    custom_rms = [
        ReferenceMaterial(
            name=str(r["name"]),
            d_true=float(r["d_true"]),
            u_true=float(r["u_true"]),
            aliases=[a.strip() for a in str(r["aliases"]).split(",") if a.strip()],
            target_column="d13c",
            scale=str(r["scale"]) or "VPDB",
            category="working",
        )
        for _, r in custom_df.iterrows()
    ]

    # Verify editor now reports 0 missing and Custom / Edited status for overridden entries
    rebuilt_df, missing_after = build_selected_rm_editor_df(
        ["USGS40_C", "USGS41a_C", "QC", "CH6_local"],
        target_column="d13c",
        scale="VPDB",
        custom_standards=custom_rms,
    )
    assert missing_after == []
    assert rebuilt_df.loc[rebuilt_df["name"] == "USGS40_C", "status"].iloc[0] == "Custom / Edited"
    assert float(rebuilt_df.loc[rebuilt_df["name"] == "CH6_local", "d_true"].iloc[0]) == pytest.approx(IAEA_CH6.d_true)

    # End-to-end Batch with raw names 'USGS40', 'USGS41a', 'QC', 'CH6_local'
    seq = pd.DataFrame(
        {
            "row": [1, 2, 3, 4],
            "sample_name": ["USGS40", "USGS41a", "QC", "CH6_local"],
            "d13c": [-26.42, 36.55, -28.80, -10.44],
        }
    )
    cfg = build_config_from_ingestion(CARBON_13C, IngestionSpec(peak_filter_mode="none"))
    batch = Batch.from_dataframe(seq, config=cfg, custom_standards=custom_rms)
    batch.set_anchors(["USGS40_C", "USGS41a_C"])
    batch.set_controls(["QC", "CH6_local"])
    batch.process(TwoPointLinear())

    assert batch.anchors["USGS40_C"].d_true == pytest.approx(-26.42)
    assert batch.controls["CH6_local"].d_true == pytest.approx(IAEA_CH6.d_true)
    qaqc = batch.get_qaqc()
    assert "QC" in qaqc.index and "CH6_local" in qaqc.index
    assert float(qaqc.loc["QC", "True_Value"]) == pytest.approx(-28.82)

    html_with_logo = export_html_bytes(batch, offline=False, include_default_logo=True)
    assert b"data:image/png;base64," in html_with_logo
