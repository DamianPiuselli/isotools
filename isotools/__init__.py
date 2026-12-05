"""
isotools - A library for automated IRMS data processing.
"""

# 1. The Core Controller & QA/QC Log
# The user's primary starting point.
# 3. Configurations
# Pre-defined system setups.
from .config import CARBON_13C, NITROGEN, WATER_H, WATER_O, SystemConfig
from .core import Batch

# 2. Data Models
# Necessary for defining new standards or understanding the data structure.
from .models import ReferenceMaterial
from .qaqc_log import QualityControlLog

# 6. Reporting
from .reporting import generate_dual_isotope_html_report, generate_html_report

# 4. Standards
# The database of known reference materials.
from .standards import (
    ACETANILIDE_C,
    ACETANILIDE_N,
    ANTARTIDA_H,
    ANTARTIDA_O,
    BENZOIC_ACID_C,
    BUENOS_AIRES_H,
    BUENOS_AIRES_O,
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
    MAR_H,
    MAR_O,
    MENDOZA_H,
    MENDOZA_O,
    NBS18_C,
    NBS19_C,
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
from .strategies import CalibrationStrategy, MultiPointLinear, SinglePointOffset, TwoPointLinear

# Define what gets imported with `from isotools import *`
__all__ = [
    "Batch",
    "QualityControlLog",
    "ReferenceMaterial",
    "SystemConfig",
    "NITROGEN",
    "WATER_H",
    "WATER_O",
    "CARBON_13C",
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
    "ACETANILIDE_N",
    "MAR_H",
    "BUENOS_AIRES_H",
    "MENDOZA_H",
    "ANTARTIDA_H",
    "VSMOW_H",
    "SLAP_H",
    "VSMOW2_H",
    "SLAP2_H",
    "GISP_H",
    "USGS45_H",
    "USGS46_H",
    "USGS47_H",
    "USGS48_H",
    "MAR_O",
    "BUENOS_AIRES_O",
    "MENDOZA_O",
    "ANTARTIDA_O",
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
    "BENZOIC_ACID_C",
    "ACETANILIDE_C",
    "get_standard",
    "register_standard",
    "CalibrationStrategy",
    "SinglePointOffset",
    "TwoPointLinear",
    "MultiPointLinear",
    "generate_html_report",
    "generate_dual_isotope_html_report",
]
