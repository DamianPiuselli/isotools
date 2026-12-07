"""
Stage 2: Signal intensity / peak area linearity correction for CF-IRMS sequences.
"""

import warnings
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .base import CorrectionStage, PerturbationParam


class LinearityStage(CorrectionStage):
    """
    Peak-area / intensity linearity correction:
        d_corr = d_pre - slope * (area - area_ref)
    """

    name: str = "linearity"
    order: int = 30
    output_columns: Tuple[str, ...] = ("pre_linearity_working_value", "d_linearity_corrected")

    def __init__(
        self,
        slope: Optional[float] = None,
        substance_name: Optional[str] = None,
        area_ref: Optional[float] = None,
        area_column: Optional[str] = None,
        slope_std_err: float = 0.0,
    ) -> None:
        if slope is None and not substance_name:
            raise ValueError("Must provide either a direct 'slope' or a 'substance_name' to infer slope.")
        if slope_std_err < 0:
            raise ValueError("slope_std_err cannot be negative.")

        self.slope = float(slope) if slope is not None else None
        self.substance_name = substance_name
        self.area_ref = float(area_ref) if area_ref is not None else None
        self.area_column = area_column
        self.slope_std_err = float(slope_std_err)

        self.resolved_area_column: str = ""
        self.fitted_slope: float = 0.0
        self.fitted_std_err: float = 0.0
        self.fitted_ci95: Optional[float] = None
        self.fitted_p_value: Optional[float] = None
        self.fitted_r2: Optional[float] = None
        self.fitted_area_ref: float = 0.0
        self.is_direct: bool = slope is not None
        self.source: str = "Direct Input (Transferred Slope)" if self.is_direct else "Inferred from Run Replicates"

    def fit(self, batch: Any) -> "LinearityStage":
        area_col = batch.detect_area_column(self.area_column)
        batch.replicates["pre_linearity_working_value"] = batch.replicates["working_value"].copy()

        std_err = float(self.slope_std_err)
        ci_95: Optional[float] = None
        p_val: Optional[float] = None
        r2: Optional[float] = None

        if self.slope is None:
            stats = batch.check_linearity(
                substance_name=self.substance_name,
                area_column=area_col,
                target_col_override="pre_linearity_working_value",
            )
            if stats.empty:
                raise ValueError(
                    f"Could not calculate linearity slope for substance '{self.substance_name}'. Insufficient data."
                )
            if len(stats) > 1:
                warnings.warn(
                    f"Multiple substances {list(stats.index)} matched '{self.substance_name}' "
                    f"for linearity regression; using '{stats.index[0]}'.",
                    stacklevel=3,
                )
            matched_name = stats.index[0]
            fitted_slope = float(stats.loc[matched_name, "Slope"])
            std_err = float(stats.loc[matched_name, "Std_Err"])
            ci_95 = float(stats.loc[matched_name, "CI_95"])
            p_val = float(stats.loc[matched_name, "p_value"])
            r2 = float(stats.loc[matched_name, "R_squared"])
            n_fit = int(stats.loc[matched_name, "n"])
            self.dof = float(n_fit - 2) if n_fit >= 3 else float("inf")
        else:
            fitted_slope = float(self.slope)
            self.dof = float("inf")

        valid_mask = ~batch.replicates["excluded"]
        non_blank_valid = valid_mask & ~batch.is_blank_mask(batch.replicates)
        if self.area_ref is None:
            ref_mask = non_blank_valid if non_blank_valid.any() else valid_mask
            area_ref = float(batch.replicates.loc[ref_mask, area_col].median())
        else:
            area_ref = float(self.area_ref)

        self.resolved_area_column = area_col
        self.fitted_slope = fitted_slope
        self.fitted_std_err = std_err
        self.fitted_ci95 = ci_95
        self.fitted_p_value = p_val
        self.fitted_r2 = r2
        self.fitted_area_ref = area_ref
        return self

    def apply(self, batch: Any) -> None:
        d_lin = batch.replicates["pre_linearity_working_value"] - self.fitted_slope * (
            batch.replicates[self.resolved_area_column] - self.fitted_area_ref
        )
        batch.replicates["d_linearity_corrected"] = d_lin
        batch.replicates["working_value"] = d_lin

    def export_params(self) -> Dict[str, Any]:
        return {
            "slope": self.fitted_slope,
            "std_err": self.fitted_std_err,
            "ci_95": self.fitted_ci95,
            "p_value": self.fitted_p_value,
            "r_squared": self.fitted_r2,
            "substance": self.substance_name or "Manual Input",
            "area_ref": self.fitted_area_ref,
            "area_column": self.resolved_area_column,
            "is_direct": self.is_direct,
            "source": self.source,
        }

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        if self.fitted_std_err <= 0 or self.resolved_area_column not in summary_data.columns:
            return []
        return [
            PerturbationParam(
                name="linearity_slope",
                category="linearity",
                value=self.fitted_slope,
                uncertainty=self.fitted_std_err,
                dof=self.dof,
            )
        ]

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        if self.resolved_area_column not in summary_data.columns:
            return values
        m_lin = params.get("linearity_slope", self.fitted_slope)
        a_lin = summary_data[self.resolved_area_column].to_numpy(dtype=float)
        return values - m_lin * (a_lin - self.fitted_area_ref)

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if self.fitted_std_err <= 0 or self.resolved_area_column not in group_df.columns:
            return 0.0
        a_samp = float(group_df[self.resolved_area_column].mean())
        return float(abs(a_samp - self.fitted_area_ref) * self.fitted_std_err)

    def sync_batch_state(self, batch: Any) -> None:
        batch.linearity_correction_applied = True
        batch.linearity_slope = self.fitted_slope
        batch.linearity_std_err = self.fitted_std_err
        batch.linearity_ci95 = self.fitted_ci95
        batch.linearity_p_value = self.fitted_p_value
        batch.linearity_r2 = self.fitted_r2
        batch.linearity_substance_used = self.substance_name or "Manual Input"
        batch.linearity_area_ref = self.fitted_area_ref
        batch.linearity_is_direct = self.is_direct
        batch.linearity_source = self.source
        batch.linearity_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        super().clear_batch_state(batch)
        batch.linearity_correction_applied = False
        batch.linearity_slope = None
        batch.linearity_std_err = None
        batch.linearity_ci95 = None
        batch.linearity_p_value = None
        batch.linearity_r2 = None
        batch.linearity_substance_used = None
        batch.linearity_area_ref = None
        batch.linearity_is_direct = False
        batch.linearity_source = None
        batch.linearity_info = None
