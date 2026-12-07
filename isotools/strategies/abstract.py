"""
Abstract base classes for calibration strategies.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from ..models import ReferenceMaterial


class CalibrationStrategy(ABC):
    """
    Abstract base class for calibration logic.

    Defines the interface for fitting, applying, and propagating uncertainty.
    """

    def __init__(self):
        self.slope = 1.0
        self.intercept = 0.0
        self.r_squared = 0.0
        self._anchor_meas_vars: Dict[str, np.ndarray] = {}

    @abstractmethod
    def fit(self, anchor_stats: pd.DataFrame, refs: Dict[str, ReferenceMaterial]):
        """
        Calculates model parameters (Slope, Intercept) based on Anchor Standards.

        Args:
            anchor_stats: DataFrame with index=sample_name, columns=['mean', 'sem'].
            refs: Dictionary mapping sample_name -> ReferenceMaterial object.
        """

    @abstractmethod
    def apply(self, df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        """
        Applies the calibration to the 'Row-Level' data (vectorized).

        Adds a 'corrected_<target_col>' column.

        Args:
            df: Input DataFrame.
            target_col: Name of the column to correct.
        """

    @abstractmethod
    def propagate(self, summary_df: pd.DataFrame, target_col: str) -> pd.DataFrame:
        """
        Applies Kragten propagation to the 'Sample-Level' aggregated data.

        Returns DataFrame with 'combined_uncertainty'.

        Args:
            summary_df: Aggregated sample stats.
            target_col: Name of the original target column.
        """

    def get_anchor_arrays(self) -> Tuple[List[str], np.ndarray, np.ndarray]:
        """
        Returns (anchor_names, anchor_means, anchor_trues) in the strategy's fit order.
        """
        raise NotImplementedError(f"{type(self).__name__} does not implement get_anchor_arrays().")

    def predict_from_anchor_means(
        self,
        anchor_means: np.ndarray,
        anchor_trues: np.ndarray,
        sample_means: np.ndarray,
    ) -> np.ndarray:
        """
        Predicts normalized sample delta values from perturbed anchor means,
        anchor certified values, and sample working means.
        """
        raise NotImplementedError(f"{type(self).__name__} does not implement predict_from_anchor_means().")
