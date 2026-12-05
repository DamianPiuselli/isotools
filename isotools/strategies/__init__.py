"""
Calibration strategies for IRMS data.
"""

from .abstract import CalibrationStrategy
from .normalization import MultiPointLinear, SinglePointOffset, TwoPointLinear

__all__ = ["CalibrationStrategy", "SinglePointOffset", "TwoPointLinear", "MultiPointLinear"]
