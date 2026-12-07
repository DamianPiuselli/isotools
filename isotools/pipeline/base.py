"""
Abstract base classes and parameter descriptors for composable CF-IRMS pipeline stages.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PerturbationParam:
    """
    Describes a fitted pre-calibration parameter propagated through joint
    end-to-end Kragten uncertainty perturbation.
    """

    name: str
    category: str
    value: float
    uncertainty: float
    max_step: Optional[float] = None
    dof: float = float("inf")


class CorrectionStage(ABC):
    """
    Base class for composable CF-IRMS pre-calibration correction stages.

    Stages execute deterministically in ascending `order` prior to scale normalization.
    """

    name: str = "stage"
    order: int = 50
    output_columns: Tuple[str, ...] = ()
    dof: float = float("inf")

    @abstractmethod
    def fit(self, batch: Any) -> "CorrectionStage":
        """Fits stage parameters against the current Batch state."""

    @abstractmethod
    def apply(self, batch: Any) -> None:
        """Applies the fitted correction to `batch.replicates`, updating `working_value`."""

    def export_params(self) -> Dict[str, Any]:
        """Returns serializable parameter metadata for audit reporting."""
        return {}

    def get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]:
        """Returns parameters to perturb jointly during end-to-end Kragten propagation."""
        return []

    def get_parameter_covariance(self, param_names: Sequence[str]) -> Optional[np.ndarray]:
        """Returns an optional k x k covariance matrix for `param_names` (None = independent)."""
        return None

    def apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray:
        """
        Vectorized evaluation on `summary_data` using perturbed parameter values.
        Used by joint Kragten and Monte Carlo propagation.
        """
        return values

    def compute_legacy_uncertainty(
        self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame
    ) -> float:
        """
        Fallback working-scale uncertainty for strategies lacking `predict_from_anchor_means()`.
        """
        return 0.0

    def sync_batch_state(self, batch: Any) -> None:
        """Synchronizes stage summary attributes onto `batch` after execution."""
        return None

    @classmethod
    def clear_batch_state(cls, batch: Any) -> None:
        """Removes stale stage output columns and resets stage state on `batch`."""
        drop_cols = [c for c in cls.output_columns if c in batch.replicates.columns]
        if drop_cols:
            batch.replicates = batch.replicates.drop(columns=drop_cols)
