"""
Tests for Phase 3 (Rigorous QA/QC: En_Score, small-N replicate flyer pinpointing,
scale extrapolation alerts, unweighed area anomaly alerts, metadata integration)
and Phase 6 (QualityControlLog and Shewhart control charts).
"""

import os
import tempfile
from unittest.mock import patch

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest

from isotools.config import NITROGEN
from isotools.core import Batch
from isotools.models import ReferenceMaterial
from isotools.qaqc_log import QualityControlLog
from isotools.strategies.normalization import SinglePointOffset, TwoPointLinear


@patch("isotools.utils.readers.pd.read_excel")
def test_qaqc_en_score_and_extrapolation_alert(mock_read):
    """Verify En_Score in batch.qaqc and Scale Extrapolation alert for out-of-bracket samples."""
    data = {
        "Row": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
        "Identifier 1": [
            "USGS34",
            "USGS34",
            "USGS35",
            "USGS35",
            "IAEA-N-1",
            "IAEA-N-1",
            "IAEA-N-2",
            "IAEA-N-2",
            "ExtremeSample",
            "ExtremeSample",
        ],
        "Peak Nr": [2] * 10,
        "Ampl 28": [2000.0] * 10,
        # Anchors: USGS34 (-1.8) and USGS35 (+2.7)
        # Controls: IAEA-N-1 (true 0.4, measured 0.42 -> En <= 1.0)
        #           IAEA-N-2 (true 20.3, measured 30.0 -> En > 1.0 + extrapolated)
        # Sample: ExtremeSample (measured -15.0 -> extrapolated below -1.8)
        "d 15N/14N": [
            -1.80,
            -1.80,
            2.70,
            2.70,
            0.41,
            0.43,
            29.95,
            30.05,
            -15.00,
            -15.05,
        ],
    }
    mock_read.return_value = pd.DataFrame(data)
    batch = Batch("dummy.xls", config=NITROGEN)
    batch.set_anchors(["USGS34", "USGS35"])
    batch.set_controls(["IAEA-N-1", "IAEA-N-2"])
    batch.process(TwoPointLinear())

    qaqc = batch.qaqc
    assert "En_Score" in qaqc.columns
    assert "u_True" in qaqc.columns

    assert qaqc.loc["IAEA-N-1", "En_Score"] <= 1.0
    assert bool(qaqc.loc["IAEA-N-1", "Within_Unc"]) is True

    assert qaqc.loc["IAEA-N-2", "En_Score"] > 1.0
    assert bool(qaqc.loc["IAEA-N-2", "Within_Unc"]) is False

    # Verify Scale Extrapolation alerts for ExtremeSample and IAEA-N-2
    extrap_alerts = batch.alerts[batch.alerts["reason"].str.contains("Scale Extrapolation", na=False)]
    assert not extrap_alerts.empty
    flagged_samples = set(extrap_alerts["sample_name"].unique())
    assert "ExtremeSample" in flagged_samples


@patch("isotools.utils.readers.pd.read_excel")
def test_small_n_replicate_flyer_pinpointing(mock_read):
    """Verify median-based flyer pinpointing for n>=3 and n=2 fallback."""
    data = {
        "Row": [1, 2, 3, 4, 5],
        # Group3 has 3 replicates: two tight at 5.0, 5.05, and Row 3 is a flyer at 8.5
        # Group2 has 2 replicates far apart: 2.0 and 6.0 (both should be flagged without flyer guess)
        "Identifier 1": ["Group3", "Group3", "Group3", "Group2", "Group2"],
        "Peak Nr": [2] * 5,
        "Ampl 28": [2000.0] * 5,
        "d 15N/14N": [5.00, 5.05, 8.50, 2.00, 6.00],
    }
    mock_read.return_value = pd.DataFrame(data)
    batch = Batch("dummy.xls", config=NITROGEN)

    alerts = batch.alerts
    g3_var = alerts[(alerts["sample_name"] == "Group3") & (alerts["reason"].str.contains("High Variance", na=False))]
    assert not g3_var.empty
    assert "Suspected flyer: Row 3" in g3_var.iloc[0]["reason"]

    # For n=2 (Group2), both rows 4 and 5 should be flagged without a flyer guess
    g2_var = alerts[(alerts["sample_name"] == "Group2") & (alerts["reason"].str.contains("High Variance", na=False))]
    assert set(g2_var["row"].tolist()) == {4, 5}
    assert "Suspected flyer" not in g2_var.iloc[0]["reason"]


@patch("isotools.utils.readers.pd.read_excel")
def test_linear_drift_metadata_join_and_area_anomaly(mock_read):
    """Verify linear drift removal, join_metadata, and unweighed area anomaly flagging."""
    rows_idx = np.arange(1, 10, dtype=float)
    # Linear drift curve: +0.15 * row
    lin_drift = 0.15 * rows_idx
    true_vals = np.array([2.7, 10.0, 2.7, 10.0, 2.7, 10.0, 2.7, 10.0, 2.7])
    names = ["USGS35", "S1", "USGS35", "S1", "USGS35", "S1", "USGS35", "S1", "USGS35"]
    # Row 8 has a > 1.5x peak area anomaly (no Amount column present)
    areas = [20.0, 20.0, 20.0, 20.0, 20.0, 20.0, 20.0, 48.0, 20.0]

    df = pd.DataFrame(
        {
            "Row": rows_idx.astype(int),
            "Identifier 1": names,
            "Peak Nr": [2] * 9,
            "Ampl 28": [2000.0] * 9,
            "Area All": areas,
            "d 15N/14N": true_vals + lin_drift,
        }
    )
    mock_read.return_value = df

    batch = Batch("dummy.xls", config=NITROGEN)
    batch.set_anchors(["USGS35"])
    batch.set_drift_monitors(["USGS35"])
    batch.apply_drift_correction("USGS35")
    batch.process(SinglePointOffset())

    assert batch.drift_info["r_squared"] == pytest.approx(1.0, abs=1e-6)
    assert batch.report.loc["S1", "corrected_d15n"] == pytest.approx(10.0, abs=1e-4)
    assert batch.summary.loc["S1", "sem"] == pytest.approx(0.0, abs=1e-4)

    # Verify unweighed peak area anomaly on Row 8 is detected
    area_alerts = batch.alerts[batch.alerts["reason"].str.contains("Abnormal Peak Area", na=False)]
    assert not area_alerts.empty
    assert 8 in set(area_alerts["row"].tolist())

    # Verify join_metadata enriches both replicates and summary/report
    meta_df = pd.DataFrame(
        {
            "sample_name": ["S1"],
            "Site": ["Patagonia"],
            "Depth_cm": [15],
        }
    )
    batch.join_metadata(meta_df)
    assert batch.report.loc["S1", "Site"] == "Patagonia"
    assert batch.report.loc["S1", "Depth_cm"] == 15
    assert "Site" in batch.replicates.columns


@patch("isotools.utils.readers.pd.read_excel")
def test_quality_control_log_and_shewhart_charts(mock_read):
    """Verify QualityControlLog records multiple batches and generates Shewhart plots & HTML."""
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_path = os.path.join(tmpdir, "lab_qc_log.csv")
        html_path = os.path.join(tmpdir, "shewhart_usgs35.html")
        qc_log = QualityControlLog(csv_path)

        # Simulate 4 analytical batches over time with slight random variation on USGS35
        measured_controls = [2.68, 2.74, 2.65, 2.72]
        for idx, ctrl_val in enumerate(measured_controls, start=1):
            df = pd.DataFrame(
                {
                    "Row": [1, 2, 3, 4, 5, 6],
                    "Identifier 1": ["USGS34", "USGS34", "USGS32", "USGS32", "USGS35", "USGS35"],
                    "Peak Nr": [2] * 6,
                    "Ampl 28": [2000.0] * 6,
                    "d 15N/14N": [-1.8, -1.8, 180.0, 180.0, ctrl_val - 0.02, ctrl_val + 0.02],
                }
            )
            mock_read.return_value = df
            batch = Batch(f"run_{idx}.xls", config=NITROGEN)
            batch.set_anchors(["USGS34", "USGS32"])
            batch.set_controls(["USGS35"])
            batch.process(TwoPointLinear())
            appended = qc_log.record_batch(batch)
            assert len(appended) == 1

        history = qc_log.get_control_history("USGS35", target_column="d15n")
        assert len(history) == 4
        assert np.all(history["within_unc"])

        # Test Matplotlib Shewhart plot
        ax = qc_log.plot_shewhart("USGS35")
        assert ax is not None
        assert "USGS35" in ax.get_title()
        plt.close("all")

        # Test standalone HTML Shewhart report
        qc_log.save_shewhart_html("USGS35", html_path)
        assert os.path.exists(html_path)
        with open(html_path, "r", encoding="utf-8") as f:
            html_content = f.read()
        assert "Shewhart Control Chart" in html_content
        assert "USGS35" in html_content
        assert "run_4.xls" in html_content


@patch("isotools.utils.readers.pd.read_excel")
def test_en_score_zero_uncertainty_and_anchor_control_overlap_warning(mock_read):
    """
    Verify En_Score returns inf (Within_Unc=False) when u_bias == 0 and Bias != 0,
    returns 0.0 when both u_bias == 0 and Bias == 0, and warns on Anchor/Control overlap.
    """
    data = {
        "Row": [1, 2, 3, 4, 5, 6, 7, 8],
        "Identifier 1": ["A", "A", "B", "B", "C_Biased", "C_Biased", "C_Exact", "C_Exact"],
        "Peak Nr": [2] * 8,
        "Ampl 28": [2000.0] * 8,
        "d 15N/14N": [0.0, 0.0, 10.0, 10.0, 25.0, 25.0, 5.0, 5.0],
    }
    mock_read.return_value = pd.DataFrame(data)
    cfg_zero_prec = NITROGEN.__class__(**{**NITROGEN.__dict__, "method_precision": 0.0})

    batch = Batch("dummy.xls", config=cfg_zero_prec)
    anc_a = ReferenceMaterial("A", 0.0, 0.0)
    anc_b = ReferenceMaterial("B", 10.0, 0.0)
    ctrl_biased = ReferenceMaterial("C_Biased", 5.0, 0.0)
    ctrl_exact = ReferenceMaterial("C_Exact", 5.0, 0.0)

    batch.set_anchors([anc_a, anc_b])
    with pytest.warns(UserWarning, match="both Anchor and Control"):
        batch.set_controls([anc_a, ctrl_biased, ctrl_exact])

    batch.process(TwoPointLinear())
    qaqc = batch.get_qaqc(round_decimals=None)

    assert qaqc.loc["C_Biased", "Bias"] == pytest.approx(20.0)
    assert np.isinf(qaqc.loc["C_Biased", "En_Score"])
    assert bool(qaqc.loc["C_Biased", "Within_Unc"]) is False

    assert qaqc.loc["C_Exact", "Bias"] == pytest.approx(0.0)
    assert qaqc.loc["C_Exact", "En_Score"] == pytest.approx(0.0)
    assert bool(qaqc.loc["C_Exact", "Within_Unc"]) is True


@patch("isotools.utils.readers.pd.read_excel")
def test_qc_log_dedup_schema_chronology_and_offline_html(mock_read, tmp_path):
    """
    Verify QualityControlLog skips duplicate batch/standard entries (unless allow_duplicates=True),
    aligns legacy CSV schemas, sorts history chronologically by acquisition_date,
    and embeds inline Plotly JS in offline Shewhart HTML reports.
    """

    def _make_batch(filename, acq_date):
        data = {
            "Row": [1, 2, 3, 4],
            "Identifier 1": ["USGS34", "USGS34", "USGS35", "USGS35"],
            "Peak Nr": [2, 2, 2, 2],
            "Ampl 28": [2000.0] * 4,
            "d 15N/14N": [-1.8, -1.8, 2.7, 2.7],
        }
        mock_read.return_value = pd.DataFrame(data)
        batch = Batch(filename, config=NITROGEN)
        batch.acquisition_date = acq_date
        batch.set_anchors(["USGS34"])
        batch.set_controls(["USGS35"])
        batch.process(SinglePointOffset())
        return batch

    log_path = tmp_path / "qc_log.csv"
    qc_log = QualityControlLog(str(log_path))

    # Record out-of-order acquisition dates
    batch_later = _make_batch("run_later.xls", "2026-03-10")
    batch_earlier = _make_batch("run_earlier.xls", "2026-01-05")
    qc_log.record_batch(batch_later)
    qc_log.record_batch(batch_earlier)

    history = qc_log.get_control_history("USGS35", target_column="d15n")
    assert list(history["filename"]) == ["run_earlier.xls", "run_later.xls"]

    # Duplicate recording skipped with warning by default
    with pytest.warns(UserWarning, match="Skipped 1 duplicate"):
        qc_log.record_batch(batch_later)
    assert len(qc_log.get_control_history("USGS35", target_column="d15n")) == 2

    # Explicit opt-in allows duplicate entry
    qc_log.record_batch(batch_later, allow_duplicates=True)
    assert len(qc_log.get_control_history("USGS35", target_column="d15n")) == 3

    # Legacy CSV missing new columns is aligned automatically on next append
    legacy_path = tmp_path / "legacy_qc.csv"
    pd.DataFrame(
        [
            {
                "timestamp": "2025-12-01T00:00:00",
                "filename": "old_run.xls",
                "target_column": "d15n",
                "standard_name": "USGS35",
                "measured_value": 2.68,
            }
        ]
    ).to_csv(legacy_path, index=False)
    legacy_log = QualityControlLog(str(legacy_path))
    legacy_log.record_batch(batch_earlier)
    reloaded = pd.read_csv(legacy_path)
    assert list(reloaded.columns) == QualityControlLog.COLUMNS
    assert len(reloaded) == 2

    # Offline Shewhart HTML embeds Plotly JS locally without CDN script tag
    offline_html = tmp_path / "shewhart_offline.html"
    qc_log.save_shewhart_html("USGS35", str(offline_html), offline=True)
    html_content = offline_html.read_text(encoding="utf-8")
    assert '<script src="https://cdn.plot.ly/' not in html_content
    assert "Plotly.newPlot" in html_content
    assert "<script>" in html_content
