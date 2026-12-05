"""
Stage 3: Temporal sequence drift correction for CF-IRMS sequences.
"""

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .base import CorrectionStage, PerturbationParam


class DriftStage(CorrectionStage):
    """
    Linear temporal drift correction across sequence row number:
        d_corr = d_pre - slope * row
    """

    name: str = "drift"
    order: int = 40
    output_columns: Tuple[str, ...] = ("pre_drift_working_value", "d_drift_corrected")

    def __init__(self, monitor_name: str) -> None:
        self.monitor_name = monitor_name
        self.resolved_monitor: Optional[str] = None
        self.fitted_slope: float = 0.0
        self.fitted_std_err: float = 0.0
        self.fitted_ci95: float = 0.0
        self.fitted_p_value: float = 1.0
        self.fitted_r2: float = 0.0

    def fit(self, batch: Any) -> "DriftStage":
        batch.replicates["pre_drift_working_value"] = batch.replicates["working_value"].copy()
        drift_stats = batch.check_drift(use_working=False, target_col_override="pre_drift_working_value")

        resolved_monitor: Optional[str] = self.monitor_name
        if resolved_monitor not in drift_stats.index:
            resolved_monitor = batch.get_canonical_name(self.monitor_name, batch.drift_monitors)
            if not resolved_monitor or resolved_monitor not in drift_stats.index:
                raise ValueError(
                    f"Monitor standard '{self.monitor_name}' not found or has insufficient data for drift analysis."
                )

        self.resolved_monitor = resolved_monitor
        self.fitted_slope = float(drift_stats.loc[resolved_monitor, "Slope"])
        self.fitted_std_err = float(drift_stats.loc[resolved_monitor, "Std_Err"])
        self.fitted_ci95 = float(drift_stats.loc[resolved_monitor, "CI_95"])
        self.fitted_p_value = float(drift_stats.loc[resolved_monitor, "p_value"])
        self.fitted_r2 = float(drift_stats.loc[resolved_monitor, "R_squared"])
        return self

    def apply(self, batch: Any) -> None:
        d_drift = batch.replicates["pre_drift_working_value"] - (self.fitted_slope * batch.replicates["row"])
        batch.replicates["d_drift_corrected"] = d_drift
        batch.replicates["working_value"] = d_drift

    def export_params(self) -> Dict[str, Any]:
        return {
            "monitor": self.resolved_monitor,
            "slope": self.fitted_slope,
            "std_err": self.fitted_std_err,
            "ci_95": self.fitted_ci95,
            "p_value": self.fitted_p_value,
            "r_squared": self.fitted_r2,
        }

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        if self.fitted_std_err <= 0 or "row" not in summary_data.columns:
            return []
        return [
            PerturbationParam(
                name="drift_slope",
                category="drift",
                value=self.fitted_slope,
                uncertainty=self.fitted_std_err,
            )
        ]

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        if "row" not in summary_data.columns:
            return values
        m_drift = params.get("drift_slope", self.fitted_slope)
        row_arr = summary_data["row"].to_numpy(dtype=float)
        return values - m_drift * row_arr

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if self.fitted_std_err <= 0 or "row" not in group_df.columns:
            return 0.0
        mean_anchor_row = float(anchor_rows["row"].mean()) if not anchor_rows.empty else 0.0
        r_samp = float(group_df["row"].mean())
        return float(abs(r_samp - mean_anchor_row) * self.fitted_std_err)

    def sync_batch_state(self, batch: Any) -> None:
        batch.drift_correction_applied = True
        batch.drift_monitor_used = self.resolved_monitor
        batch.drift_slope = self.fitted_slope
        batch.drift_std_err = self.fitted_std_err
        batch.drift_ci95 = self.fitted_ci95
        batch.drift_p_value = self.fitted_p_value
        batch.drift_r2 = self.fitted_r2
        batch.drift_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        super().clear_batch_state(batch)
        batch.drift_correction_applied = False
        batch.drift_monitor_used = None
        batch.drift_slope = None
        batch.drift_std_err = None
        batch.drift_ci95 = None
        batch.drift_p_value = None
        batch.drift_r2 = None
        batch.drift_info = None
