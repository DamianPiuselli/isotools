"""
Stage 0b: Sample-to-sample memory (carryover) correction for CF-IRMS sequences.
"""

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .base import CorrectionStage


class MemoryStage(CorrectionStage):
    """
    Applies Gröning (2011/2018) & van Geldern & Barth (2012) sample-to-sample
    memory carryover correction across contiguous vial blocks.
    """

    name: str = "memory"
    order: int = 10
    output_columns: Tuple[str, ...] = ("d_memory_corrected",)

    def __init__(self, coefficients: Optional[List[float]] = None, max_injections: int = 3) -> None:
        if coefficients is not None:
            for c in coefficients:
                c_val = float(c)
                if not 0.0 <= c_val < 1.0:
                    raise ValueError(f"Memory coefficients must satisfy 0.0 <= m_j < 1.0 (got {c}).")
        self.coefficients = [float(c) for c in coefficients] if coefficients is not None else None
        self.max_injections = int(max_injections)
        self.fitted_coefficients: List[float] = []
        self.is_auto: bool = self.coefficients is None

    def _estimate_coefficients(self, batch: Any, all_sorted: pd.DataFrame) -> List[float]:
        block_keys = all_sorted["sample_name"].apply(batch.get_group_name)
        block_ids = (block_keys != block_keys.shift()).cumsum()
        blocks = [group for _, group in all_sorted.groupby(block_ids)]
        min_step = max(5.0, 15.0 * batch.config.method_precision)

        coeff_samples: List[List[float]] = [[] for _ in range(self.max_injections)]
        for idx in range(1, len(blocks)):
            prev_blk = blocks[idx - 1]
            curr_blk = blocks[idx]
            if len(curr_blk) <= self.max_injections:
                continue

            prev_valid = prev_blk[~prev_blk["excluded"]]
            curr_valid = curr_blk[~curr_blk["excluded"]]
            if prev_valid.empty or curr_valid.empty:
                continue

            prev_final = float(prev_valid["working_value"].iloc[-2:].mean())
            curr_final = float(curr_valid["working_value"].iloc[-2:].mean())
            step = curr_final - prev_final
            if abs(step) < min_step:
                continue

            for j in range(self.max_injections):
                if bool(curr_blk["excluded"].iloc[j]):
                    continue
                meas_j = float(curr_blk["working_value"].iloc[j])
                m_j = (curr_final - meas_j) / step
                if 0.0 <= m_j < 0.8:
                    coeff_samples[j].append(m_j)

        estimated: List[float] = []
        for j in range(self.max_injections):
            if coeff_samples[j]:
                estimated.append(round(float(np.median(coeff_samples[j])), 4))
            else:
                estimated.append(0.0)
        return estimated

    def fit(self, batch: Any) -> "MemoryStage":
        if batch.replicates.empty:
            self.fitted_coefficients = list(self.coefficients or [])
            return self

        if self.coefficients is None:
            all_sorted = batch.replicates.sort_values("row").copy()
            self.fitted_coefficients = self._estimate_coefficients(batch, all_sorted)
            self.is_auto = True
        else:
            self.fitted_coefficients = list(self.coefficients)
            self.is_auto = False
        return self

    def apply(self, batch: Any) -> None:
        if batch.replicates.empty:
            return

        all_sorted = batch.replicates.sort_values("row").copy()
        coeffs = self.fitted_coefficients

        block_keys = all_sorted["sample_name"].apply(batch.get_group_name)
        block_ids = (block_keys != block_keys.shift()).cumsum()
        blocks = list(all_sorted.groupby(block_ids))

        d_mem_series = batch.replicates["working_value"].copy()
        prev_final: Optional[float] = None

        for _, grp in blocks:
            if prev_final is not None:
                for j, (row_idx, row_data) in enumerate(grp.iterrows()):
                    if j < len(coeffs) and 0.0 < coeffs[j] < 1.0:
                        m_j = coeffs[j]
                        d_meas = float(row_data["working_value"])
                        d_corr = d_meas + (m_j / (1.0 - m_j)) * (d_meas - prev_final)
                        d_mem_series.loc[row_idx] = d_corr

            valid_grp = grp[~grp["excluded"]]
            ref_grp = valid_grp if not valid_grp.empty else grp
            tail_count = min(2, len(ref_grp))
            prev_final = float(d_mem_series.loc[ref_grp.index].iloc[-tail_count:].mean())

        batch.replicates["d_memory_corrected"] = d_mem_series
        batch.replicates["working_value"] = d_mem_series

    def export_params(self) -> Dict[str, Any]:
        return {
            "coefficients": list(self.fitted_coefficients),
            "source": "Auto-Estimated from Sequence Step Transitions" if self.is_auto else "Manual Coefficients",
        }

    def sync_batch_state(self, batch: Any) -> None:
        batch.memory_correction_applied = True
        batch.memory_coefficients = list(self.fitted_coefficients)
        batch.memory_info = self.export_params()

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        super().clear_batch_state(batch)
        batch.memory_correction_applied = False
        batch.memory_coefficients = None
        batch.memory_info = None
