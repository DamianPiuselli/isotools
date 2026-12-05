"""
Unit and integration tests for pluggable readers (BaseReader, IsodatReader,
CsvReader, DataFrameReader), Batch.from_dataframe(), and configurable peak filtering.
"""

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from isotools import (
    CARBON_13C,
    NITROGEN,
    BaseReader,
    Batch,
    CsvReader,
    DataFrameReader,
    IsodatReader,
    SystemConfig,
    TwoPointLinear,
    make_peak_filter,
)
from isotools import utils as utils_pkg


def _sample_nitrogen_raw_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Row": 1,
                "Identifier 1": "USGS32",
                "Peak Nr": 2,
                "Amount": 0.50,
                "d 15N/14N": 176.50,
                "Ampl 28": 3200,
                "Area 28": 28.8,
            },
            {
                "Row": 2,
                "Identifier 1": "USGS32",
                "Peak Nr": 2,
                "Amount": 0.52,
                "d 15N/14N": 176.70,
                "Ampl 28": 3328,
                "Area 28": 29.9,
            },
            {
                "Row": 3,
                "Identifier 1": "USGS34",
                "Peak Nr": 2,
                "Amount": 0.50,
                "d 15N/14N": -1.70,
                "Ampl 28": 3180,
                "Area 28": 28.7,
            },
            {
                "Row": 4,
                "Identifier 1": "USGS34",
                "Peak Nr": 2,
                "Amount": 0.48,
                "d 15N/14N": -1.90,
                "Ampl 28": 3050,
                "Area 28": 27.6,
            },
            {
                "Row": 5,
                "Identifier 1": "Sample_A",
                "Peak Nr": 2,
                "Amount": 1.20,
                "d 15N/14N": 12.10,
                "Ampl 28": 3100,
                "Area 28": 27.9,
            },
            {
                "Row": 6,
                "Identifier 1": "Sample_A",
                "Peak Nr": 2,
                "Amount": 1.25,
                "d 15N/14N": 12.35,
                "Ampl 28": 3230,
                "Area 28": 29.1,
            },
        ]
    )


def test_deprecated_utils_readers_shim_and_canonical_import() -> None:
    from isotools.readers import IsodatReader as CanonicalIsodatReader

    assert CanonicalIsodatReader is IsodatReader

    with pytest.warns(DeprecationWarning, match="isotools.utils.readers is deprecated"):
        legacy_cls = utils_pkg.readers.IsodatReader
    assert legacy_cls is IsodatReader

    with pytest.raises(AttributeError):
        _ = utils_pkg.readers.NoSuchReader  # type: ignore[attr-defined]


def test_excel_csv_and_dataframe_produce_identical_reports(tmp_path: Path) -> None:
    raw_df = _sample_nitrogen_raw_df()
    xlsx_path = tmp_path / "seq.xlsx"
    csv_path = tmp_path / "seq.csv"
    raw_df.to_excel(xlsx_path, index=False)
    raw_df.to_csv(csv_path, index=False)

    b_xlsx = Batch(str(xlsx_path), NITROGEN)
    b_csv = Batch(str(csv_path), NITROGEN)
    b_df = Batch.from_dataframe(raw_df, NITROGEN)

    for b in (b_xlsx, b_csv, b_df):
        b.set_anchors(["USGS32", "USGS34"])
        b.calibrate_elemental_composition()
        b.process(TwoPointLinear())

    pd.testing.assert_frame_equal(
        b_xlsx.get_report(round_decimals=None),
        b_csv.get_report(round_decimals=None),
        atol=1e-12,
        rtol=1e-12,
    )
    pd.testing.assert_frame_equal(
        b_xlsx.get_report(round_decimals=None),
        b_df.get_report(round_decimals=None),
        atol=1e-12,
        rtol=1e-12,
    )
    pd.testing.assert_frame_equal(
        b_xlsx.uncertainty_budget,
        b_df.uncertainty_budget,
        atol=1e-12,
        rtol=1e-12,
    )


def test_csv_and_tsv_with_canonical_headers_and_synthesized_rows(tmp_path: Path) -> None:
    canonical_df = pd.DataFrame(
        {
            "sample_name": ["USGS32", "USGS32", "USGS34", "USGS34", "Sample_1", "Sample_1"],
            "d15n": [179.8, 180.2, -1.7, -1.9, 10.0, 10.2],
            "amp_28": [3000.0, 3050.0, 3020.0, 2980.0, 3100.0, 3120.0],
        }
    )
    tsv_path = tmp_path / "canonical.tsv"
    canonical_df.to_csv(tsv_path, sep="\t", index=False)

    batch = Batch(str(tsv_path), NITROGEN)
    assert list(batch.replicates["row"]) == [1, 2, 3, 4, 5, 6]
    batch.set_anchors(["USGS32", "USGS34"])
    batch.process(TwoPointLinear())
    assert batch.get_report(round_decimals=None).loc["Sample_1", "corrected_d15n"] == pytest.approx(10.1, abs=0.05)


def test_dataframe_reader_validation_and_non_mutation() -> None:
    raw_df = pd.DataFrame(
        {
            "sample_name": ["NIST8541", "Sample_C"],
            "d13c": [-16.05, -24.0],
        }
    )
    original_cols = list(raw_df.columns)
    reader = DataFrameReader(CARBON_13C)
    cleaned = reader.read(raw_df)
    assert list(raw_df.columns) == original_cols
    assert list(cleaned["row"]) == [1, 2]

    with pytest.raises(TypeError, match="pandas.DataFrame"):
        reader.read("not_a_dataframe")

    with pytest.raises(ValueError, match="Missing ESSENTIAL columns"):
        reader.read(pd.DataFrame({"sample_name": ["A"]}))


def test_custom_base_reader_and_configurable_peak_filtering(tmp_path: Path) -> None:
    class SyntheticReader(BaseReader):
        def read(self, source: Any, **kwargs: Any) -> pd.DataFrame:
            df = pd.DataFrame(
                {
                    "Row": [1, 1, 2, 2, 3, 3],
                    "Identifier 1": ["USGS32", "USGS32", "USGS34", "USGS34", "SampleX", "SampleX"],
                    "Peak Nr": [1, 5, 1, 5, 1, 5],
                    "d 15N/14N": [0.0, 180.0, 0.0, -1.8, 0.0, 12.0],
                }
            )
            return self._normalize_dataframe(df, source_label=str(source))

    cfg_peak5 = SystemConfig(
        name="CustomN2",
        target_column="d15n",
        column_mapping=NITROGEN.column_mapping,
        sample_peak_nr=5,
    )
    batch = Batch("synthetic_src", cfg_peak5, reader=SyntheticReader)
    assert len(batch.replicates) == 3
    assert list(batch.replicates["peak_nr"].unique()) == [5]

    # sample_peak_nr=None preserves all peaks
    cfg_all = SystemConfig(
        name="AllPeaks",
        target_column="d15n",
        column_mapping=NITROGEN.column_mapping,
        sample_peak_nr=None,
    )
    df_mixed = pd.DataFrame({"peak_nr": [1, 2, 5], "d15n": [1.0, 2.0, 3.0]})
    assert len(cfg_all.filter_func(df_mixed)) == 3
    assert len(make_peak_filter(None)(df_mixed)) == 3

    # CsvReader direct check
    csv_file = tmp_path / "direct.csv"
    pd.DataFrame({"sample_name": ["S1"], "d15n": [5.0]}).to_csv(csv_file, index=False)
    csv_out = CsvReader(cfg_all).read(str(csv_file))
    assert list(csv_out["row"]) == [1]
