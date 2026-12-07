"""
Unit and integration tests for Carbon (13C) processing, blank mass-balance correction,
and double drop anomaly detection on atmospheric particulate sequences.
"""

from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from isotools.config import CARBON_13C
from isotools.core import Batch
from isotools.standards import get_standard
from isotools.strategies.normalization import SinglePointOffset

# pylint: disable=redefined-outer-name

# pylint: disable=redefined-outer-name


def _write_synthetic_particulate_seq(xlsx_path: Path, with_drop_anomaly: bool = True) -> Path:
    """Builds a self-contained Isodat-formatted 13C Excel sequence in `xlsx_path`."""
    # True blank: area = 1.50, d13c = -28.00; linearity slope = -0.020 per Area 44 unit (area_ref = 40.0)
    a_blk, d_blk = 1.50, -28.00
    lin_slope, a_ref = -0.020, 40.0

    def raw_d(d_true: float, a_net: float) -> float:
        a_raw = a_net + a_blk
        d_pre = d_true + 0.50 + lin_slope * (a_raw - a_ref)  # +0.50 machine offset
        return (a_net * d_pre + a_blk * d_blk) / a_raw

    entries = [
        # Rows 1-2: empty-capsule blanks
        (1, "bco cap", 0.0, d_blk, a_blk, True),
        (2, "bco cap", 0.0, d_blk, a_blk, True),
        # Rows 3-6: benzoic acid linearity series (varying amounts/areas)
        (3, "ac benzoico", 0.12, raw_d(-28.80, 18.5), 20.0, True),
        (4, "ac benzoico", 0.24, raw_d(-28.80, 38.5), 40.0, True),
        (5, "ac benzoico", 0.36, raw_d(-28.80, 58.5), 60.0, True),
        (6, "ac benzoico", 0.48, raw_d(-28.80, 78.5), 80.0, True),
        # Rows 7-8: 8541 anchor
        (7, "8541", 0.15, raw_d(-16.05, 38.5), 40.0, True),
        (8, "8541", 0.15, raw_d(-16.05, 38.5), 40.0, True),
        # Row 9: particulate sample (exact expected blank-corrected working_value verified in test_blank_correction_seq2)
        (9, "Particulate_PM10", 0.50, 7.0, 20.0, True),
        (10, "Particulate_PM10", 0.50, 7.0, 20.0, True),
    ]
    if with_drop_anomaly:
        entries.extend(
            [
                # Row 20: autosampler drop failure (no Peak Nr = 3 sample peak!)
                (20, "Particulate_PM25", 0.45, -24.0, 20.0, False),
                # Row 21: double drop immediately following Row 20 (>1.5x median response)
                (21, "Particulate_PM25", 0.45, -23.5, 150.0, True),
            ]
        )

    rows = []
    for row_id, name, amt, d_val, area_val, has_sample_peak in entries:
        # Reference gas peak (Peak Nr = 1)
        rows.append(
            {
                "Row": row_id,
                "Identifier 1": name,
                "Peak Nr": 1,
                "Amount": amt,
                "d 13C/12C": 0.0,
                "Ampl 44": 3000.0,
                "Area 44": 30.0,
            }
        )
        if has_sample_peak:
            rows.append(
                {
                    "Row": row_id,
                    "Identifier 1": name,
                    "Peak Nr": 3,
                    "Amount": amt,
                    "d 13C/12C": d_val,
                    "Ampl 44": area_val * 50.0,
                    "Area 44": area_val,
                }
            )
    pd.DataFrame(rows).to_excel(xlsx_path, index=False)
    return xlsx_path


def test_carbon_config_and_standards():
    assert CARBON_13C.name == "Carbon (13C)"
    assert CARBON_13C.target_column == "d13c"
    assert CARBON_13C.amplitude_column == "amp_44"

    std = get_standard("8541", target_column="d13c")
    assert std is not None
    assert std.name == "NIST8541"
    assert std.d_true == -16.05
    assert std.u_true == 0.04


@patch("isotools.utils.readers.pd.read_excel")
def test_synthetic_blank_correction_and_double_drop_alerts(mock_read):
    """
    Self-contained test verifying:
    1. Missing Sample Peak detection (Row 3 has only peak_nr=1, no peak_nr=3)
    2. Double Drop detection on Row 4 immediately following missing sample peak Row 3
    3. Mass-balance blank correction math using 'bco cap'
    """
    raw_df = pd.DataFrame(
        {
            "Row": [1, 2, 3, 4, 5, 6],
            "Identifier 1": ["bco cap", "bco cap", "DroppedSample", "NextSample", "8541", "8541"],
            "Peak Nr": [3, 3, 1, 3, 3, 3],  # Row 3 lacks Peak 3!
            "Amount": [0.0, 0.0, 0.10, 0.10, 0.10, 0.10],
            "d 13C/12C": [-28.0, -28.0, -20.0, -15.0, -16.0, -16.0],
            "Ampl 44": [200, 200, 1000, 4000, 2000, 2000],
            "Area 44": [2.0, 2.0, 10.0, 40.0, 20.0, 20.0],
        }
    )
    mock_read.return_value = raw_df

    batch = Batch("dummy_carbon.xls", CARBON_13C)

    # 1. Verify Missing Sample Peak on Row 3 and Double Drop on Row 4
    alerts = batch.alerts
    assert 3 in alerts["row"].values
    assert 4 in alerts["row"].values
    reasons_row3 = " ".join(alerts[alerts["row"] == 3]["reason"].tolist())
    reasons_row4 = " ".join(alerts[alerts["row"] == 4]["reason"].tolist())
    assert "Missing Sample Peak" in reasons_row3
    assert "Double Drop Suspected" in reasons_row4

    # 2. Exclude Row 4 and apply blank correction
    batch.exclude_rows([4])
    assert 4 not in batch.alerts["row"].values

    batch.apply_blank_correction(blank_identifier="bco cap")
    assert batch.blank_correction_applied is True
    assert batch.blank_info["mean_area"] == pytest.approx(2.0)
    assert batch.blank_info["mean_delta"] == pytest.approx(-28.0)

    # For Row 5 (8541): A_raw=20.0, d_raw=-16.0, A_blk=2.0, d_blk=-28.0
    # A_net = 18.0; d_corr = (20*(-16) - 2*(-28)) / 18 = (-320 + 56) / 18 = -264 / 18 = -14.6667
    row5 = batch.replicates[batch.replicates["row"] == 5].iloc[0]
    assert row5["area_net"] == pytest.approx(18.0)
    assert row5["working_value"] == pytest.approx(-264.0 / 18.0)


@patch("isotools.utils.readers.pd.read_excel")
def test_blank_subtraction_non_positive_net_area_guard(mock_read):
    """Verify a_raw <= a_blk warns, sets d_blank_corrected to NaN (no inf), and logs an alert."""
    raw_df = pd.DataFrame(
        {
            "Row": [1, 2, 3, 4],
            "Identifier 1": ["bco cap", "bco cap", "WeakPeak", "8541"],
            "Peak Nr": [3, 3, 3, 3],
            "d 13C/12C": [-28.0, -28.0, -22.0, -16.0],
            "Ampl 44": [200, 200, 150, 2000],
            "Area 44": [2.0, 2.0, 1.5, 20.0],
        }
    )
    mock_read.return_value = raw_df

    batch = Batch("dummy_carbon.xls", CARBON_13C)
    with pytest.warns(UserWarning, match="area_net <= 0"):
        batch.apply_blank_correction(blank_identifier="bco cap")

    weak_row = batch.replicates[batch.replicates["row"] == 3].iloc[0]
    assert pd.isna(weak_row["d_blank_corrected"])
    assert pd.isna(weak_row["working_value"])
    assert any("Blank Subtraction Invalid" in r for r in batch.alerts[batch.alerts["row"] == 3]["reason"].tolist())


def test_particulate_sequence_reading_and_double_drop_alerts(tmp_path: Path):
    xlsx_path = _write_synthetic_particulate_seq(tmp_path / "particulate_seq2.xlsx", with_drop_anomaly=True)
    batch = Batch(str(xlsx_path), CARBON_13C)
    assert not batch.replicates.empty
    assert "d13c" in batch.replicates.columns
    assert "area_44" in batch.replicates.columns

    alerts = batch.alerts
    assert not alerts.empty

    reasons = " ".join(alerts["reason"].tolist())
    assert "Missing Sample Peak" in reasons or "autosampler drop failure" in reasons
    assert "Double Drop Suspected" in reasons or "Abnormal Area/Amount Ratio" in reasons

    flagged_rows = alerts["row"].tolist()
    assert 20 in flagged_rows
    assert 21 in flagged_rows


def test_blank_correction_seq2(tmp_path: Path):
    xlsx_path = _write_synthetic_particulate_seq(tmp_path / "particulate_seq2.xlsx", with_drop_anomaly=True)
    batch = Batch(str(xlsx_path), CARBON_13C)
    batch.exclude_rows([20, 21])
    batch.apply_blank_correction(blank_identifier="bco cap")

    assert batch.blank_correction_applied is True
    assert batch.blank_info["identifier"] == "bco cap"
    assert "d_blank_corrected" in batch.replicates.columns

    # Row 9: A_raw = 20.0, d_raw = 7.0, A_blk = 1.5, d_blk = -28.0
    # d_corr = (20.0 * 7.0 - 1.5 * (-28.0)) / (20.0 - 1.5) = 182.0 / 18.5
    row9 = batch.replicates[batch.replicates["row"] == 9]
    assert not row9.empty
    d_corr_val = row9["working_value"].iloc[0]
    assert pytest.approx(d_corr_val, abs=1e-9) == 182.0 / 18.5


def test_full_carbon_pipeline(tmp_path: Path):
    xlsx_path = _write_synthetic_particulate_seq(tmp_path / "particulate_seq1.xlsx", with_drop_anomaly=True)
    batch = Batch(str(xlsx_path), CARBON_13C)
    batch.exclude_rows([20, 21])

    batch.apply_blank_correction(blank_identifier="bco cap")
    batch.apply_linearity_correction(substance_name="ac benzoico")
    assert batch.linearity_correction_applied is True
    assert batch.linearity_slope == pytest.approx(-0.020, abs=1e-9)

    batch.set_anchors(["8541"])
    strategy = SinglePointOffset()
    batch.process(strategy)

    assert batch.summary is not None
    assert "NIST8541" in batch.summary.index
    assert "corrected_d13c" in batch.summary.columns

    nist_corr = batch.summary.loc["NIST8541", "corrected_d13c"]
    assert pytest.approx(nist_corr, abs=1e-9) == -16.05
