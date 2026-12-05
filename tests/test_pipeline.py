"""
Unit and integration tests for composable CorrectionStage pipeline architecture.
"""

from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest

from isotools import (
    CARBON_13C,
    NITROGEN,
    Batch,
    BlankStage,
    CorrectionStage,
    DriftStage,
    LinearityStage,
    PerturbationParam,
    ReferenceMaterial,
    SinglePointOffset,
    TwoPointLinear,
)


def _carbon_sequence_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "bco cap", "Peak Nr": 3, "d 13C/12C": -28.0, "Area 44": 1.5, "Ampl 44": 150},
            {"Row": 2, "Identifier 1": "bco cap", "Peak Nr": 3, "d 13C/12C": -28.2, "Area 44": 1.5, "Ampl 44": 150},
            {
                "Row": 3,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "d 13C/12C": -24.5,
                "Area 44": 20.0,
                "Ampl 44": 1000,
            },
            {
                "Row": 4,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "d 13C/12C": -24.9,
                "Area 44": 50.0,
                "Ampl 44": 2500,
            },
            {
                "Row": 5,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "d 13C/12C": -25.4,
                "Area 44": 90.0,
                "Ampl 44": 4500,
            },
            {
                "Row": 6,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "d 13C/12C": -25.8,
                "Area 44": 120.0,
                "Ampl 44": 6000,
            },
            {"Row": 7, "Identifier 1": "8541", "Peak Nr": 3, "d 13C/12C": -16.2, "Area 44": 40.0, "Ampl 44": 2000},
            {"Row": 8, "Identifier 1": "Sample_A", "Peak Nr": 3, "d 13C/12C": -21.0, "Area 44": 35.0, "Ampl 44": 1750},
            {"Row": 9, "Identifier 1": "Sample_A", "Peak Nr": 3, "d 13C/12C": -20.8, "Area 44": 37.0, "Ampl 44": 1850},
            {"Row": 10, "Identifier 1": "8541", "Peak Nr": 3, "d 13C/12C": -15.9, "Area 44": 42.0, "Ampl 44": 2100},
            {"Row": 14, "Identifier 1": "8541", "Peak Nr": 3, "d 13C/12C": -15.5, "Area 44": 39.0, "Ampl 44": 1950},
        ]
    )


def test_add_stage_reverse_order_matches_legacy_methods() -> None:
    df = _carbon_sequence_df()
    benzoic = ReferenceMaterial("Benzoic", -28.8, 0.1, aliases=["ac benzoico"], target_column="d13c")

    b_legacy = Batch.from_dataframe(df, CARBON_13C, custom_standards=[benzoic])
    b_legacy.set_anchors(["NIST8541"])
    b_legacy.set_drift_monitors(["NIST8541"])
    b_legacy.apply_blank_correction("bco cap")
    b_legacy.apply_linearity_correction(substance_name="ac benzoico")
    b_legacy.apply_drift_correction("NIST8541")
    b_legacy.process(SinglePointOffset())

    b_staged = Batch.from_dataframe(df, CARBON_13C, custom_standards=[benzoic])
    b_staged.set_anchors(["NIST8541"])
    b_staged.set_drift_monitors(["NIST8541"])
    b_staged.add_stage(DriftStage("NIST8541"))
    b_staged.add_stage(LinearityStage(substance_name="ac benzoico"))
    b_staged.add_stage(BlankStage("bco cap"))
    b_staged.process(SinglePointOffset())

    assert list(b_staged.stages.keys()) == ["drift", "linearity", "blank"]
    pd.testing.assert_frame_equal(
        b_legacy.get_report(round_decimals=None),
        b_staged.get_report(round_decimals=None),
        atol=1e-12,
        rtol=1e-12,
    )
    pd.testing.assert_frame_equal(
        b_legacy.uncertainty_budget,
        b_staged.uncertainty_budget,
        atol=1e-12,
        rtol=1e-12,
    )


def test_remove_stage_and_rollback_safety() -> None:
    df = _carbon_sequence_df()
    benzoic = ReferenceMaterial("Benzoic", -28.8, 0.1, aliases=["ac benzoico"], target_column="d13c")

    batch = Batch.from_dataframe(df, CARBON_13C, custom_standards=[benzoic])
    batch.set_anchors(["NIST8541"])
    batch.set_drift_monitors(["NIST8541"])
    batch.add_stage(BlankStage("bco cap"))
    batch.add_stage(DriftStage("NIST8541"))

    assert batch.blank_correction_applied is True
    assert batch.drift_correction_applied is True
    working_before_fail = batch.replicates["working_value"].copy()

    # Failing stage must roll back cleanly without disturbing active stages
    with pytest.raises(ValueError, match="missing_blank"):
        batch.add_stage(BlankStage("missing_blank"))

    assert batch.blank_correction_applied is True
    assert isinstance(batch.stages["blank"], BlankStage)
    assert batch.stages["blank"].blank_identifier == "bco cap"
    pd.testing.assert_series_equal(batch.replicates["working_value"], working_before_fail)

    with pytest.raises(ValueError, match="MissingMonitor"):
        batch.add_stage(DriftStage("MissingMonitor"))

    assert batch.drift_correction_applied is True
    pd.testing.assert_series_equal(batch.replicates["working_value"], working_before_fail)

    # Removing drift leaves blank intact; removing blank restores raw target_column
    batch.remove_stage("drift")
    assert batch.drift_correction_applied is False
    assert batch.drift_info is None
    assert "d_drift_corrected" not in batch.replicates.columns
    assert batch.blank_correction_applied is True

    batch.remove_stage("blank")
    assert batch.blank_correction_applied is False
    assert batch.blank_info is None
    assert "d_blank_corrected" not in batch.replicates.columns
    assert "area_net" not in batch.replicates.columns
    pd.testing.assert_series_equal(
        batch.replicates["working_value"],
        batch.replicates["d13c"],
        check_names=False,
    )


def test_custom_correction_stage_ordering_and_joint_kragten() -> None:
    class AreaScaledOffsetStage(CorrectionStage):
        """Custom stage at order=25 adding k * (area_28 - 25.0) to non-anchor unknowns."""

        name = "custom_offset"
        order = 25
        output_columns = ("d_custom_offset",)

        def __init__(self, k: float, u_k: float) -> None:
            self.k = k
            self.u_k = u_k

        def fit(self, batch: Any) -> "AreaScaledOffsetStage":
            return self

        def apply(self, batch: Any) -> None:
            adj = self.k * (batch.replicates["area_28"] - 25.0)
            out = batch.replicates["working_value"] - adj
            batch.replicates["d_custom_offset"] = out
            batch.replicates["working_value"] = out

        def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
            return [PerturbationParam(name="custom_k", category="linearity", value=self.k, uncertainty=self.u_k)]

        def apply_with_params(
            self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]
        ) -> np.ndarray:
            k_val = params.get("custom_k", self.k)
            return values - k_val * (summary_data["area_28"].to_numpy(dtype=float) - 25.0)

    df = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "USGS32", "Peak Nr": 2, "d 15N/14N": 180.0, "Area 28": 25.0},
            {"Row": 2, "Identifier 1": "USGS32", "Peak Nr": 2, "d 15N/14N": 180.0, "Area 28": 25.0},
            {"Row": 3, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8, "Area 28": 25.0},
            {"Row": 4, "Identifier 1": "USGS34", "Peak Nr": 2, "d 15N/14N": -1.8, "Area 28": 25.0},
            {"Row": 5, "Identifier 1": "Sample_Custom", "Peak Nr": 2, "d 15N/14N": 12.0, "Area 28": 45.0},
            {"Row": 6, "Identifier 1": "Sample_Custom", "Peak Nr": 2, "d 15N/14N": 12.0, "Area 28": 45.0},
        ]
    )

    batch = Batch.from_dataframe(df, NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.add_stage(AreaScaledOffsetStage(k=0.05, u_k=0.02))
    batch.process(TwoPointLinear())

    rep = batch.get_report(round_decimals=None)
    # 12.0 - 0.05 * (45.0 - 25.0) = 11.0
    assert rep.loc["Sample_Custom", "corrected_d15n"] == pytest.approx(11.0, abs=1e-12)
    # Joint Kragten should propagate u_k * (45 - 25) = 0.4 ‰ into u_linearity / var_linearity
    assert batch.summary.loc["Sample_Custom", "u_linearity"] == pytest.approx(0.4, abs=1e-9)
    assert batch.uncertainty_budget.loc["Sample_Custom", "pct_linearity"] > 50.0
