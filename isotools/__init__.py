"""
isotools - A library for automated IRMS data processing.
"""

import warnings
from typing import Any

# 1. The Core Controller, QA/QC Log & Lab Profiles
# The user's primary starting point.
# 3. Configurations
# Pre-defined system setups.
from .config import CARBON_13C, NITROGEN, SULFUR_34S, WATER_H, WATER_O, SystemConfig, make_peak_filter
from .core import Batch

# 2. Data Models
# Necessary for defining new standards or understanding the data structure.
from .metrology import (
    HomogeneityResult,
    OutlierTestResult,
    PTScoreResult,
    TopDownUncertaintyResult,
    cochran_test,
    combine_sampling_uncertainty,
    compute_batch_expanded_uncertainty,
    compute_pt_scores,
    compute_top_down_uncertainty,
    coverage_factor,
    dixon_q_test,
    evaluate_pt_table,
    grubbs_test,
    propagate_monte_carlo,
    test_homogeneity_anova,
    welch_satterthwaite,
)
from .models import ReferenceMaterial
from .pipeline import (
    BlankStage,
    BracketingDriftStage,
    CorrectionStage,
    DriftStage,
    IndirectBlankStage,
    LinearityStage,
    MemoryStage,
    PerturbationParam,
    QuadraticDriftStage,
)
from .profiles import LabProfile, RunRecipe, SystemProfileOverride
from .qaqc_log import QualityControlLog
from .readers import BaseReader, CsvReader, DataFrameReader, IsodatReader

# 6. Reporting
from .reporting import generate_dual_isotope_html_report, generate_html_report

# 4. Standards
# The database of certified international reference materials.
from .standards import (
    _DEPRECATED_STANDARDS,
    GISP_H,
    GISP_O,
    IAEA600_C,
    IAEA600_N,
    IAEA601_C,
    IAEA603_C,
    IAEA_CH6,
    IAEA_N1,
    IAEA_N2,
    IAEA_NO3,
    IAEA_S1,
    IAEA_S2,
    IAEA_S3,
    IAEA_SO5,
    IAEA_SO6,
    INTERNATIONAL_STANDARDS,
    NBS18_C,
    NBS19_C,
    NBS127_S,
    NIST8541,
    SLAP2_H,
    SLAP2_O,
    SLAP_H,
    SLAP_O,
    SRM1649A,
    USGS32,
    USGS34,
    USGS35,
    USGS40_C,
    USGS40_N,
    USGS41A_C,
    USGS41A_N,
    USGS42_S,
    USGS43_S,
    USGS45_H,
    USGS45_O,
    USGS46_H,
    USGS46_O,
    USGS47_H,
    USGS47_O,
    USGS48_H,
    USGS48_O,
    USGS61_C,
    USGS61_N,
    USGS62_C,
    USGS62_N,
    USGS63_C,
    USGS63_N,
    VSMOW2_H,
    VSMOW2_O,
    VSMOW_H,
    VSMOW_O,
    SRM1649a,
    get_standard,
    register_standard,
)

# 5. Strategies
# The calibration logic needed for Batch.process()
from .strategies import (
    CalibrationStrategy,
    MultiPointLinear,
    SinglePointOffset,
    TwoPointLinear,
    WeightedLinear,
    YorkFitResult,
    YorkLinear,
    fit_york,
)


def __getattr__(name: str) -> Any:
    """Provides v0.x deprecated access to legacy lab-specific working standards."""
    if name in _DEPRECATED_STANDARDS:
        warnings.warn(
            f"Importing lab-specific standard '{name}' from isotools is deprecated and will be "
            "removed in v1.0. Define working standards in a TOML LabProfile or pass "
            "custom_standards to Batch.",
            DeprecationWarning,
            stacklevel=2,
        )
        return _DEPRECATED_STANDARDS[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Define what gets imported with `from isotools import *`
__all__ = [
    "Batch",
    "QualityControlLog",
    "LabProfile",
    "RunRecipe",
    "SystemProfileOverride",
    "BaseReader",
    "IsodatReader",
    "CsvReader",
    "DataFrameReader",
    "ReferenceMaterial",
    "SystemConfig",
    "make_peak_filter",
    "CorrectionStage",
    "PerturbationParam",
    "TopDownUncertaintyResult",
    "HomogeneityResult",
    "OutlierTestResult",
    "PTScoreResult",
    "welch_satterthwaite",
    "coverage_factor",
    "compute_batch_expanded_uncertainty",
    "propagate_monte_carlo",
    "compute_top_down_uncertainty",
    "test_homogeneity_anova",
    "combine_sampling_uncertainty",
    "cochran_test",
    "grubbs_test",
    "dixon_q_test",
    "compute_pt_scores",
    "evaluate_pt_table",
    "MemoryStage",
    "BlankStage",
    "IndirectBlankStage",
    "LinearityStage",
    "DriftStage",
    "BracketingDriftStage",
    "QuadraticDriftStage",
    "NITROGEN",
    "WATER_H",
    "WATER_O",
    "CARBON_13C",
    "SULFUR_34S",
    "INTERNATIONAL_STANDARDS",
    "USGS32",
    "USGS34",
    "USGS35",
    "IAEA_N1",
    "IAEA_N2",
    "IAEA_NO3",
    "IAEA600_N",
    "USGS40_N",
    "USGS41A_N",
    "USGS61_N",
    "USGS62_N",
    "USGS63_N",
    "VSMOW_H",
    "SLAP_H",
    "VSMOW2_H",
    "SLAP2_H",
    "GISP_H",
    "USGS45_H",
    "USGS46_H",
    "USGS47_H",
    "USGS48_H",
    "VSMOW_O",
    "SLAP_O",
    "VSMOW2_O",
    "SLAP2_O",
    "GISP_O",
    "USGS45_O",
    "USGS46_O",
    "USGS47_O",
    "USGS48_O",
    "NIST8541",
    "SRM1649A",
    "SRM1649a",
    "NBS19_C",
    "NBS18_C",
    "IAEA603_C",
    "IAEA_CH6",
    "IAEA600_C",
    "USGS40_C",
    "USGS41A_C",
    "USGS61_C",
    "USGS62_C",
    "USGS63_C",
    "IAEA601_C",
    "IAEA_S1",
    "IAEA_S2",
    "IAEA_S3",
    "IAEA_SO5",
    "IAEA_SO6",
    "NBS127_S",
    "USGS42_S",
    "USGS43_S",
    "get_standard",
    "register_standard",
    "CalibrationStrategy",
    "SinglePointOffset",
    "TwoPointLinear",
    "MultiPointLinear",
    "WeightedLinear",
    "YorkLinear",
    "YorkFitResult",
    "fit_york",
    "generate_html_report",
    "generate_dual_isotope_html_report",
]
