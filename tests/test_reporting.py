"""
Unit tests for single-isotope and dual-isotope HTML report generation.
"""

from unittest.mock import patch

import pandas as pd

from isotools import (
    CARBON_13C,
    NITROGEN,
    WATER_H,
    WATER_O,
    Batch,
    LabProfile,
    SinglePointOffset,
    TwoPointLinear,
    YorkLinear,
    evaluate_pt_table,
    generate_dual_isotope_html_report,
    test_homogeneity_anova,
)


@patch("isotools.core.IsodatReader")
def test_save_html_report(mock_reader_cls, tmp_path):
    data = {
        "row": [1, 2, 3, 4, 5],
        "sample_name": ["USGS32", "USGS34", "Unknown1", "Unknown1", "Unknown1"],
        "peak_nr": [2, 2, 2, 2, 2],
        "d15n": [180.1, -1.7, 10.5, 10.6, 10.4],
        "amp_28": [1000, 1000, 1000, 1000, 1000],
    }
    mock_reader_cls.return_value.read.return_value = pd.DataFrame(data)

    batch = Batch("dummy.xls", config=NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.set_drift_monitors(["USGS32", "USGS34"])
    batch.process(TwoPointLinear())

    report_path = tmp_path / "report.html"
    batch.save_html_report(str(report_path))

    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "Isotools Report" in content
    assert "NITROGEN" in content or "Nitrogen" in content
    assert "plotly-2.35.2.min.js" in content
    assert "Drift Analysis" in content
    assert "No Drift Correction Applied" in content
    assert "Calibration Curve" in content
    assert "Unknown1" in content


@patch("isotools.core.IsodatReader")
def test_report_no_processing(mock_reader_cls, tmp_path):
    data = {
        "row": [1, 2],
        "sample_name": ["S1", "S2"],
        "peak_nr": [2, 2],
        "d15n": [10.0, 10.1],
        "amp_28": [1000, 1000],
    }
    mock_reader_cls.return_value.read.return_value = pd.DataFrame(data)

    batch = Batch("dummy.xls", config=NITROGEN)
    report_path = tmp_path / "report_unprocessed.html"
    batch.save_html_report(str(report_path))

    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "Not Processed" in content


@patch("isotools.core.IsodatReader")
def test_report_no_drift_monitors(mock_reader_cls, tmp_path):
    data = {
        "row": [1, 2, 3],
        "sample_name": ["S1", "S2", "S3"],
        "peak_nr": [2, 2, 2],
        "d15n": [10.0, 10.1, 10.2],
        "amp_28": [1000, 1000, 1000],
    }
    mock_reader_cls.return_value.read.return_value = pd.DataFrame(data)

    batch = Batch("dummy.xls", config=NITROGEN)
    report_path = tmp_path / "report_no_drift.html"
    batch.save_html_report(str(report_path))

    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "Drift Analysis" not in content


@patch("isotools.core.IsodatReader")
def test_report_drift_monitors_no_correction(mock_reader_cls, tmp_path):
    data = {
        "row": [1, 2, 3],
        "sample_name": ["USGS32", "USGS34", "S1"],
        "peak_nr": [2, 2, 2],
        "d15n": [180.1, -1.7, 10.0],
        "amp_28": [1000, 1000, 1000],
    }
    mock_reader_cls.return_value.read.return_value = pd.DataFrame(data)

    batch = Batch("dummy.xls", config=NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.set_drift_monitors(["USGS32", "USGS34"])
    batch.process(TwoPointLinear())

    report_path = tmp_path / "report_no_corr.html"
    batch.save_html_report(str(report_path))

    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "Drift Analysis" in content
    assert "No Drift Correction Applied" in content
    assert "Excluded rows: None" not in content


@patch("isotools.core.IsodatReader")
def test_generate_dual_isotope_html_report(mock_reader_cls, tmp_path):
    data_h = {
        "row": [1, 2, 3],
        "sample_name": ["Mar_H", "Sample1", "Sample1"],
        "peak_nr": [3, 3, 3],
        "d2h": [-0.5, -35.0, -35.2],
        "amp_2": [1000, 1000, 1000],
    }
    data_o = {
        "row": [1, 2, 3],
        "sample_name": ["Mar_O", "Sample1", "Sample1"],
        "peak_nr": [4, 4, 4],
        "d18o": [0.0, -5.0, -5.2],
        "amp_28": [1000, 1000, 1000],
    }

    mock_reader_cls.return_value.read.side_effect = [
        pd.DataFrame(data_h),
        pd.DataFrame(data_o),
    ]

    batch_h = Batch("dummy_h.xls", config=WATER_H)
    batch_h.set_anchors(["Mar_H"])
    batch_h.process(SinglePointOffset())

    batch_o = Batch("dummy_o.xls", config=WATER_O)
    batch_o.set_anchors(["Mar_O"])
    batch_o.process(SinglePointOffset())

    report_path = tmp_path / "dual_report.html"
    generate_dual_isotope_html_report(batch_h, batch_o, str(report_path))

    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "Dual Isotope" in content
    assert "Sample1" in content


@patch("isotools.core.IsodatReader")
def test_offline_html_report_and_qaqc_header(mock_reader_cls, tmp_path):
    """Verify offline=True avoids external URLs, escapes script tags, and formats QA/QC header."""
    data = {
        "row": [1, 2, 3, 4, 5, 6],
        "sample_name": ["USGS32", "USGS32", "USGS34", "USGS34", "USGS35", "USGS35"],
        "peak_nr": [2] * 6,
        "d15n": [180.0, 180.0, -1.8, -1.8, 2.7, 2.75],
        "amp_28": [1000.0] * 6,
        "area_28": [20.0] * 6,
    }
    mock_reader_cls.return_value.read.return_value = pd.DataFrame(data)

    batch = Batch("dummy.xls", config=NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.set_controls(["USGS35"])
    batch.apply_linearity_correction(slope=-0.01, area_ref=20.0, area_column="amp_28")
    batch.process(TwoPointLinear())

    report_path = tmp_path / "offline_report.html"
    batch.save_html_report(str(report_path), offline=True)
    content = report_path.read_text(encoding="utf-8")

    assert '<script src="https://cdn.plot.ly/' not in content
    assert "Plotly.newPlot" in content
    assert "fonts.googleapis.com" not in content
    assert "<th>Sample Identifier</th>" in content
    assert "<th>index</th>" not in content
    assert "Linearity Dependence" in content
    assert "amp_28" in content


@patch("isotools.core.IsodatReader")
def test_dual_isotope_unprocessed_and_cn_metadata(mock_reader_cls, tmp_path):
    """
    Verify dual report handles unprocessed batches without crashing, preserves unmatched
    samples via outer join, avoids duplicate shared metadata, and shows System on alerts.
    """
    df_c = pd.DataFrame(
        {
            "row": [1, 2, 3, 4],
            "sample_name": ["USGS40", "USGS40", "S_Both", "S_CarbonOnly"],
            "peak_nr": [3] * 4,
            "d13c": [-26.39, -26.39, -20.0, -25.0],
            "amp_44": [2000.0] * 4,
        }
    )
    df_n = pd.DataFrame(
        {
            "row": [1, 2, 3, 4],
            "sample_name": ["USGS40", "USGS40", "S_Both", "S_NitrogenOnly"],
            "peak_nr": [2] * 4,
            "d15n": [-4.52, -4.52, 5.0, 8.0],
            "amp_28": [2000.0] * 4,
        }
    )

    mock_reader_cls.return_value.read.side_effect = [df_c.copy(), df_n.copy()]
    unproc_c = Batch("c.xls", config=CARBON_13C)
    unproc_n = Batch("n.xls", config=NITROGEN)
    unproc_path = tmp_path / "dual_unprocessed.html"
    generate_dual_isotope_html_report(unproc_c, unproc_n, str(unproc_path))
    unproc_html = unproc_path.read_text(encoding="utf-8")
    assert "Pending Processing" in unproc_html
    assert "Batches not yet processed" in unproc_html

    mock_reader_cls.return_value.read.side_effect = [df_c.copy(), df_n.copy()]
    proc_c = Batch("c.xls", config=CARBON_13C)
    proc_c.set_anchors(["USGS40"])
    proc_c.process(SinglePointOffset())

    proc_n = Batch("n.xls", config=NITROGEN)
    proc_n.set_anchors(["USGS40"])
    proc_n.process(SinglePointOffset())

    meta = pd.DataFrame(
        {
            "sample_name": ["S_Both", "S_CarbonOnly", "S_NitrogenOnly"],
            "Site": ["Patagonia", "Pampa", "Andes"],
        }
    )
    proc_c.join_metadata(meta)
    proc_n.join_metadata(meta)

    dual_path = tmp_path / "dual_cn.html"
    generate_dual_isotope_html_report(proc_c, proc_n, str(dual_path), title="Dual CN")
    dual_html = dual_path.read_text(encoding="utf-8")

    assert "Meteoric Water Line" not in dual_html
    assert "Dual Isotope Relationship Plot" in dual_html
    assert "System</th>" in dual_html
    assert "S_CarbonOnly" in dual_html
    assert "S_NitrogenOnly" in dual_html
    assert "Site_d13c" not in dual_html
    assert "Site_d15n" not in dual_html
    assert "<th>Site</th>" in dual_html


@patch("isotools.core.IsodatReader")
def test_html_report_configurable_lab_branding(mock_reader_cls, tmp_path):
    """Verify default HTML omits hardcoded branding and custom lab_name/logo_path render."""
    df = pd.DataFrame(
        {
            "row": [1, 2, 3, 4],
            "sample_name": ["USGS32", "USGS34", "SampleA", "SampleA"],
            "peak_nr": [2, 2, 2, 2],
            "d15n": [180.0, -1.8, 10.0, 10.2],
            "amp_28": [1500.0, 1500.0, 1500.0, 1500.0],
        }
    )
    mock_reader_cls.return_value.read.return_value = df

    batch = Batch("brand.xls", config=NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.process(TwoPointLinear())

    default_html_path = tmp_path / "default_brand.html"
    batch.save_html_report(str(default_html_path))
    default_html = default_html_path.read_text(encoding="utf-8")
    assert "Laboratorio de Isotopía Hidrológica" not in default_html
    assert "isologo_lih" not in default_html

    logo_file = tmp_path / "custom_logo.png"
    logo_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    branded_html_path = tmp_path / "branded.html"
    batch.save_html_report(
        str(branded_html_path),
        lab_name="Custom Isotope Lab",
        logo_path=str(logo_file),
    )
    branded_html = branded_html_path.read_text(encoding="utf-8")
    assert "Custom Isotope Lab" in branded_html
    assert "data:image/png;base64," in branded_html

    df_c = pd.DataFrame(
        {
            "row": [1, 2, 3, 4],
            "sample_name": ["USGS40", "USGS41a", "SampleA", "SampleA"],
            "peak_nr": [2, 2, 2, 2],
            "d13c": [-26.3, 36.5, -20.0, -20.2],
            "amp_44": [1500.0, 1500.0, 1500.0, 1500.0],
        }
    )
    mock_reader_cls.return_value.read.return_value = df_c
    batch_c = Batch("brand_c.xls", config=CARBON_13C)
    batch_c.set_anchors(["USGS40", "USGS41a"])
    batch_c.process(TwoPointLinear())

    dual_branded_path = tmp_path / "dual_branded.html"
    generate_dual_isotope_html_report(
        batch_c,
        batch,
        str(dual_branded_path),
        lab_name="Dual Custom Lab",
        logo_path=str(logo_file),
    )
    dual_branded_html = dual_branded_path.read_text(encoding="utf-8")
    assert "Dual Custom Lab" in dual_branded_html
    assert "data:image/png;base64," in dual_branded_html


def test_v1_excel_and_html_reporting_new_stages_homogeneity_pt_and_profile(tmp_path):
    """Verify PR 3.4 Excel sheets, new stage lineage in HTML/Parameters, ∞ formatting, and LabProfile dual-report branding."""
    rows = []
    # Monitor with mild quadratic drift
    for r in (1, 4, 8, 12):
        dr = r - 6.25
        rows.append(
            {
                "row": r,
                "sample_name": "IAEA-600",
                "peak_nr": 2,
                "d15n": 1.0 + 0.05 * dr + 0.004 * (dr**2),
                "area_28": 20.0,
                "amp_28": 1500.0,
            }
        )
    # Varying-mass anchors for IndirectBlankStage + YorkLinear calibration (3 distinct standards)
    for r, name, d_true, area in (
        (2, "USGS40", -4.52, 8.0),
        (3, "USGS40", -4.52, 24.0),
        (5, "IAEA-N1", 0.43, 10.0),
        (6, "IAEA-N1", 0.43, 25.0),
        (7, "USGS41a", 47.55, 9.0),
        (9, "USGS41a", 47.55, 22.0),
    ):
        a_blk = 0.5
        d_blk = -15.0
        a_net = area - a_blk
        d_meas = (a_net * d_true + a_blk * d_blk) / area
        dr = r - 6.25
        d_meas += 0.05 * dr + 0.004 * (dr**2)
        rows.append(
            {
                "row": r,
                "sample_name": name,
                "peak_nr": 2,
                "d15n": d_meas,
                "area_28": area,
                "amp_28": 1500.0,
            }
        )
    rows.append(
        {
            "row": 10,
            "sample_name": "Sample_N1",
            "peak_nr": 2,
            "d15n": 12.0,
            "area_28": 18.0,
            "amp_28": 1400.0,
        }
    )

    batch = Batch.from_dataframe(pd.DataFrame(rows).sort_values("row"), NITROGEN)
    batch.set_drift_monitors(["IAEA-600"])
    batch.apply_drift_correction("IAEA-600", method="quadratic")
    batch.set_anchors(["USGS40", "IAEA-N1", "USGS41a"])
    batch.set_controls(["IAEA-600"])
    batch.apply_indirect_blank_correction(["USGS40", "USGS41a"])
    batch.process(YorkLinear(), use_method_precision=True)

    hom = test_homogeneity_anova([[10.1, 10.2], [10.3, 10.2], [10.0, 10.1]], sigma_pt=0.2)
    pt_df = evaluate_pt_table(batch.get_qaqc(round_decimals=None), sigma_pt=0.2)

    xlsx_path = tmp_path / "v1_report.xlsx"
    batch.save_report(str(xlsx_path), homogeneity_result=hom, pt_scores=pt_df)

    xl = pd.ExcelFile(xlsx_path)
    assert "Homogeneity" in xl.sheet_names
    assert "PT_Scores" in xl.sheet_names
    res_df = xl.parse("Results")
    for col in ("expanded_uncertainty", "coverage_factor", "eff_dof"):
        assert col in res_df.columns
    params_df = xl.parse("Parameters", index_col=0)["Value"]
    assert params_df["Blank Method"] == "indirect_varying_mass"
    assert params_df["Drift Method"] == "quadratic"
    assert "Lack-of-Fit Reduced Chi2" in params_df.index

    # Single-isotope HTML renders new stages without error
    html_path = tmp_path / "v1_single.html"
    batch.save_html_report(str(html_path), lab_name="Metro Lab")
    html_text = html_path.read_text(encoding="utf-8")
    assert "Indirect (Varying-Mass Regression)" in html_text
    assert "Quadratic Polynomial" in html_text
    assert "expanded_uncertainty" in html_text

    # Pure Type B uncertainties (use_method_precision=True, no finite-DoF stages) render ∞ in HTML
    df_inf = pd.DataFrame(
        {
            "row": [1, 2, 3],
            "sample_name": ["USGS32", "USGS34", "Sample_Inf"],
            "peak_nr": [2, 2, 2],
            "d15n": [180.0, -1.8, 12.0],
            "amp_28": [1500.0] * 3,
        }
    )
    b_inf = Batch.from_dataframe(df_inf, NITROGEN)
    b_inf.set_anchors(["USGS32", "USGS34"])
    b_inf.process(TwoPointLinear(), use_method_precision=True)
    inf_html_path = tmp_path / "inf.html"
    b_inf.save_html_report(str(inf_html_path))
    assert "∞" in inf_html_path.read_text(encoding="utf-8")

    # Bracketing drift batch (13C) & dual-isotope profile resolution (13C + 15N)
    df_b = pd.DataFrame(
        {
            "row": [1, 2, 3, 4, 5],
            "sample_name": ["IAEA-600", "USGS40", "USGS41a", "Sample_N1", "IAEA-600"],
            "peak_nr": [3] * 5,
            "d13c": [-27.7, -26.4, 36.5, -20.0, -27.5],
            "amp_44": [1500.0] * 5,
        }
    )
    b_brack = Batch.from_dataframe(df_b, CARBON_13C)
    b_brack.set_drift_monitors(["IAEA-600"])
    b_brack.apply_drift_correction("IAEA-600", method="bracketing")
    b_brack.set_anchors(["USGS40", "USGS41a"])
    b_brack.process(TwoPointLinear())

    brack_html_path = tmp_path / "brack.html"
    b_brack.save_html_report(str(brack_html_path))
    assert "Piecewise Bracketing" in brack_html_path.read_text(encoding="utf-8")

    prof = LabProfile(name="Profile Dual Lab")
    dual_path = tmp_path / "dual_prof.html"
    generate_dual_isotope_html_report(b_brack, batch, str(dual_path), profile=prof)
    dual_text = dual_path.read_text(encoding="utf-8")
    assert "Profile Dual Lab" in dual_text
    assert "Piecewise Bracketing" in dual_text
    assert "Quadratic Polynomial" in dual_text

    # Dual report falls back to batch2.profile if batch1.profile is None
    b_brack.profile = None
    batch.profile = LabProfile(name="Batch2 Fallback Lab")
    dual_b2_path = tmp_path / "dual_b2_prof.html"
    generate_dual_isotope_html_report(b_brack, batch, str(dual_b2_path))
    assert "Batch2 Fallback Lab" in dual_b2_path.read_text(encoding="utf-8")

    # Excel export writes "∞" (never IEEE inf) for pure Type B eff_dof and preserves unrounded budget
    inf_xlsx = tmp_path / "inf_report.xlsx"
    b_inf.save_report(str(inf_xlsx), round_decimals=None)
    inf_res_df = pd.ExcelFile(inf_xlsx).parse("Results")
    assert (inf_res_df["eff_dof"] == "∞").all()

    # Matplotlib & HTML drift plots render quadratic and bracketing fits
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ax_q = batch.plot_drift()
    assert "Quadratic" in ax_q.get_legend().get_title().get_text() or len(ax_q.lines) >= 1
    plt.close("all")
    ax_b = b_brack.plot_drift()
    assert len(ax_b.lines) >= 1
    plt.close("all")
    assert "Quadratic Fit" in html_text
    assert "Bracketing" in brack_html_path.read_text(encoding="utf-8")


def test_modern_html_report_sections_notes_mc_homogeneity_pt(tmp_path):
    """Verify modernized single & dual HTML reports include KPI cards, signal triage, budget chart, notes, MC, homogeneity, and PT."""
    from isotools.metrology import propagate_monte_carlo

    rows = [
        {"row": 1, "sample_name": "USGS40", "peak_nr": 2, "d15n": -4.52, "area_28": 15.0, "amp_28": 1500.0},
        {"row": 2, "sample_name": "USGS40", "peak_nr": 2, "d15n": -4.50, "area_28": 15.2, "amp_28": 1520.0},
        {"row": 3, "sample_name": "USGS41a", "peak_nr": 2, "d15n": 47.55, "area_28": 15.1, "amp_28": 1510.0},
        {"row": 4, "sample_name": "USGS41a", "peak_nr": 2, "d15n": 47.53, "area_28": 15.0, "amp_28": 1505.0},
        {"row": 5, "sample_name": "IAEA-600", "peak_nr": 2, "d15n": 1.02, "area_28": 15.0, "amp_28": 1500.0},
        {"row": 6, "sample_name": "Sample_X", "peak_nr": 2, "d15n": 8.40, "area_28": 14.8, "amp_28": 1480.0},
        {"row": 7, "sample_name": "Sample_X", "peak_nr": 2, "d15n": 8.46, "area_28": 14.9, "amp_28": 1490.0},
        {"row": 8, "sample_name": "Sample_Bad", "peak_nr": 2, "d15n": 99.0, "area_28": 2.0, "amp_28": 200.0},
    ]
    batch = Batch.from_dataframe(pd.DataFrame(rows), NITROGEN)
    batch.exclude_rows([8])
    batch.set_anchors(["USGS40", "USGS41a"])
    batch.set_controls(["IAEA-600"])
    batch.process(TwoPointLinear())

    mc_df = propagate_monte_carlo(batch, n_trials=400, seed=42)
    hom = test_homogeneity_anova([[8.4, 8.5], [8.3, 8.4], [8.4, 8.4]], sigma_pt=0.2)
    pt_df = evaluate_pt_table(batch.get_qaqc(round_decimals=None), sigma_pt=0.2)

    out_html = tmp_path / "modern_single.html"
    batch.save_html_report(
        str(out_html),
        offline=True,
        lab_name="Modern Metrology Lab",
        notes="Row 8 partial injection excluded.",
        mc_result=mc_df,
        homogeneity_result=hom,
        pt_scores=pt_df,
    )
    txt = out_html.read_text(encoding="utf-8")

    assert '<script src="https://cdn.plot.ly/' not in txt
    assert "fonts.googleapis.com" not in txt
    assert "theme-toggle-btn" in txt
    assert "@media print" in txt
    assert "Signal Intensity Triage" in txt
    assert "Uncertainty Variance Contribution" in txt
    assert "Registered Reference Materials Traceability Table" in txt
    assert "Replicates &amp; Exclusions Audit Log" in txt
    assert "Analyst Audit Notes" in txt
    assert "Row 8 partial injection excluded." in txt
    assert "GUM-S1 Monte Carlo Verification" in txt
    assert "ISO 13528 / Guide 35 Homogeneity Assessment" in txt
    assert "ISO 13528 Proficiency Testing (PT) Scores" in txt
    assert "Export CSV" in txt
    assert "Sample_Bad" in txt  # Included in Replicates audit log

    # Dual report also includes KPI strip, QA/QC pass badge, notes, and dual uncertainty budgets
    df_c = pd.DataFrame(
        [
            {"row": 1, "sample_name": "USGS40", "peak_nr": 3, "d13c": -26.39, "amp_44": 1500.0},
            {"row": 2, "sample_name": "USGS41a", "peak_nr": 3, "d13c": 36.55, "amp_44": 1500.0},
            {"row": 3, "sample_name": "Sample_X", "peak_nr": 3, "d13c": -21.50, "amp_44": 1500.0},
        ]
    )
    batch_c = Batch.from_dataframe(df_c, CARBON_13C)
    batch_c.set_anchors(["USGS40", "USGS41a"])
    batch_c.process(TwoPointLinear())

    dual_out = tmp_path / "modern_dual.html"
    generate_dual_isotope_html_report(
        batch_c,
        batch,
        str(dual_out),
        offline=True,
        notes="Dual CN check passed.",
    )
    dual_txt = dual_out.read_text(encoding="utf-8")
    assert "Dual CN check passed." in dual_txt
    assert "Merged Groups" in dual_txt
    assert "ISO 17025 Uncertainty Budgets" in dual_txt
    assert "1/1 Passed" in dual_txt
