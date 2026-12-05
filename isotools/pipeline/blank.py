"""
Stage 1: Mass-balance blank correction for CF-IRMS sequences.
"""

import warnings
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from ..utils.kragten import propagate_kragten
from .base import CorrectionStage, PerturbationParam


class BlankStage(CorrectionStage):
    """
    Mass-balance blank subtraction stage:
        A_net = A_raw - A_blk
        d_corr = (A_raw * d_raw - A_blk * d_blk) / A_net
    """

    name: str = "blank"
    order: int = 20
    output_columns: Tuple[str, ...] = ("area_net", "d_blank_corrected")

    def __init__(self, blank_identifier: str, area_column: Optional[str] = None) -> None:
        self.blank_identifier = str(blank_identifier)
        self.area_column = area_column
        self.resolved_area_column: str = ""
        self.mean_area: float = 0.0
        self.std_area: float = 0.0
        self.sem_area: float = 0.0
        self.mean_delta: float = 0.0
        self.std_delta: float = 0.0
        self.sem_delta: float = 0.0
        self.n_blanks: int = 0

    def is_blank_mask(self, df: pd.DataFrame) -> pd.Series:
        """Returns a boolean Series marking rows matching `blank_identifier`."""
        blank_id = self.blank_identifier.strip().lower()
        if not blank_id or "sample_name" not in df.columns:
            return pd.Series(False, index=df.index)
        return df["sample_name"].astype(str).str.strip().str.lower() == blank_id

    def fit(self, batch: Any) -> "BlankStage":
        valid = batch.replicates[~batch.replicates["excluded"]].copy()
        blank_mask = self.is_blank_mask(valid)
        blank_rows = valid[blank_mask]

        if blank_rows.empty:
            raise ValueError(f"No valid rows matching blank identifier '{self.blank_identifier}' found.")

        area_col = (
            self.area_column if self.area_column is not None else batch.find_preferred_area_column(batch.replicates)
        )
        if not area_col or area_col not in batch.replicates.columns:
            raise KeyError("Could not auto-detect a valid 'area' column for blank correction.")

        n_blk = len(blank_rows)
        a_blk = float(blank_rows[area_col].mean())
        a_blk_std = float(blank_rows[area_col].std()) if n_blk > 1 else 0.0
        a_blk_sem = float(a_blk_std / np.sqrt(n_blk)) if n_blk > 1 else 0.0

        d_blk = float(blank_rows["working_value"].mean())
        d_blk_std = float(blank_rows["working_value"].std()) if n_blk > 1 else 0.0
        d_blk_sem = float(d_blk_std / np.sqrt(n_blk)) if n_blk > 1 else 0.0

        self.resolved_area_column = area_col
        self.mean_area = a_blk
        self.std_area = a_blk_std
        self.sem_area = a_blk_sem
        self.mean_delta = d_blk
        self.std_delta = d_blk_std
        self.sem_delta = d_blk_sem
        self.n_blanks = n_blk
        return self

    def apply(self, batch: Any) -> None:
        a_raw = batch.replicates[self.resolved_area_column]
        d_raw = batch.replicates["working_value"]

        a_net = a_raw - self.mean_area
        full_blank_mask = self.is_blank_mask(batch.replicates)

        invalid_mask = (~full_blank_mask) & (~batch.replicates["excluded"]) & a_net.notna() & (a_net <= 0)
        if invalid_mask.any():
            bad_rows = batch.replicates.loc[invalid_mask, "row"].tolist() if "row" in batch.replicates.columns else []
            warnings.warn(
                f"Blank subtraction yielded non-positive net peak area (area_net <= 0) "
                f"for row(s) {bad_rows}. Resulting blank-corrected delta set to NaN.",
                stacklevel=3,
            )

        valid_div = (~full_blank_mask) & a_net.notna() & (a_net > 0)
        d_corr_arr = np.full(len(batch.replicates), np.nan, dtype=float)
        d_corr_arr[full_blank_mask.values] = d_raw.values[full_blank_mask.values]
        valid_idx = valid_div.values
        d_corr_arr[valid_idx] = (
            a_raw.values[valid_idx] * d_raw.values[valid_idx] - self.mean_area * self.mean_delta
        ) / a_net.values[valid_idx]
        d_corr = pd.Series(d_corr_arr, index=batch.replicates.index)

        batch.replicates["area_net"] = a_net
        batch.replicates["d_blank_corrected"] = d_corr
        batch.replicates["working_value"] = d_corr

    def export_params(self) -> Dict[str, Any]:
        return {
            "identifier": self.blank_identifier,
            "area_column": self.resolved_area_column,
            "mean_area": self.mean_area,
            "std_area": self.std_area,
            "sem_area": self.sem_area,
            "mean_delta": self.mean_delta,
            "std_delta": self.std_delta,
            "sem_delta": self.sem_delta,
            "n": self.n_blanks,
        }

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        if self.resolved_area_column not in summary_data.columns:
            return []

        a_raw = summary_data[self.resolved_area_column].to_numpy(dtype=float)
        pos_margins = a_raw[(~np.isnan(a_raw)) & (a_raw > self.mean_area)] - self.mean_area
        params: List[PerturbationParam] = []

        if self.sem_area > 0 and pos_margins.size > 0:
            max_step = 0.25 * float(np.min(pos_margins))
            if max_step > 0:
                params.append(
                    PerturbationParam(
                        name="a_blk",
                        category="blank",
                        value=self.mean_area,
                        uncertainty=self.sem_area,
                        max_step=max_step,
                    )
                )
        if self.sem_delta > 0:
            params.append(
                PerturbationParam(
                    name="d_blk",
                    category="blank",
                    value=self.mean_delta,
                    uncertainty=self.sem_delta,
                )
            )
        return params

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        if self.resolved_area_column not in summary_data.columns:
            return values
        a_blk = params.get("a_blk", self.mean_area)
        d_blk = params.get("d_blk", self.mean_delta)
        a_raw = summary_data[self.resolved_area_column].to_numpy(dtype=float)
        a_net = a_raw - a_blk
        valid_div = (~np.isnan(a_net)) & (a_net > 0)
        out = np.full_like(values, np.nan, dtype=float)
        out[valid_div] = (a_raw[valid_div] * values[valid_div] - a_blk * d_blk) / a_net[valid_div]
        return out

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        if self.resolved_area_column not in group_df.columns:
            return 0.0
        if self.sem_area <= 0 and self.sem_delta <= 0:
            return 0.0
        a_raw_mean = float(group_df[self.resolved_area_column].mean())
        d_raw_mean = float(group_df[pre_stage_col].mean())
        if a_raw_mean <= self.mean_area:
            return 0.0

        def blank_model(args: List[float]) -> float:
            ab, db = args
            return (a_raw_mean * d_raw_mean - ab * db) / (a_raw_mean - ab)

        _, u_b = propagate_kragten(blank_model, [self.mean_area, self.mean_delta], [self.sem_area, self.sem_delta])
        return float(u_b)

    def sync_batch_state(self, batch: Any) -> None:
        batch.blank_correction_applied = True
        batch.blank_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        super().clear_batch_state(batch)
        batch.blank_correction_applied = False
        batch.blank_info = None
