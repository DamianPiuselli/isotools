"""
Configuration module for isotope systems and their specific processing rules.
"""

from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

import pandas as pd


def _identity_filter(df: pd.DataFrame) -> pd.DataFrame:
    """Default no-op peak filter."""
    return df


def make_peak_filter(peak_nr: Optional[int]) -> Callable[[pd.DataFrame], pd.DataFrame]:
    """Creates a DataFrame peak-number filter closure (or identity if peak_nr is None)."""
    if peak_nr is None:
        return _identity_filter

    def _filter_peaks(df: pd.DataFrame) -> pd.DataFrame:
        if "peak_nr" in df.columns:
            return df[df["peak_nr"] == peak_nr].copy()
        return df

    return _filter_peaks


@dataclass
class SystemConfig:
    """
    Configuration for a specific isotope system (e.g., N2, CO2).
    Defines how to interpret the raw spectrometer columns and rows.
    """

    name: str
    target_column: str
    column_mapping: Dict[str, str]
    # A function that takes the raw DF and returns the filtered DF (e.g. keeping specific peaks)
    filter_func: Callable[[pd.DataFrame], pd.DataFrame] = field(default=_identity_filter)
    # Optional sample peak number (binds make_peak_filter when filter_func is left at default)
    sample_peak_nr: Optional[int] = None
    # Optional method repeatability (1-sigma instrument precision)
    method_precision: float = 0.0
    # Expected environmental range (min, max)
    absolute_range: tuple[float, float] = (-2000.0, 2000.0)
    # The column used for signal intensity/amplitude (e.g. amp_28, amp_2)
    amplitude_column: str = ""
    # International reference scale (e.g., "VSMOW-SLAP", "VPDB", "AIR-N2")
    scale: str = ""
    # Chemical symbol of the element (e.g., "H", "O", "C", "N")
    element_symbol: str = ""

    def __post_init__(self) -> None:
        if self.sample_peak_nr is not None and self.filter_func is _identity_filter:
            self.filter_func = make_peak_filter(self.sample_peak_nr)


# --- Configurations ---

NITROGEN_MAPPING = {
    # Standard Isodat Columns
    "Row": "row",
    "Identifier 1": "sample_name",
    "Identifier 2": "sample_id_2",
    "Peak Nr": "peak_nr",
    "Amount": "amount",
    "Area All": "area_all",
    "Comment": "comment",
    # N2 Specifics
    "d 15N/14N": "d15n",
    "R 15N/14N": "r15n",
    "Ampl 28": "amp_28",
    "Ampl 29": "amp_29",
    "Area 28": "area_28",
    "Area 29": "area_29",
}

WATER_H_MAPPING = {
    "Row": "row",
    "Identifier 1": "sample_name",
    "Identifier 2": "sample_id_2",
    "Peak Nr": "peak_nr",
    "d 3H2/2H2": "d2h",
    "d 2H/1H": "d2h",
    "Ampl 2": "amp_2",
    "Area 2": "area_2",
}

WATER_O_MAPPING = {
    "Row": "row",
    "Identifier 1": "sample_name",
    "Identifier 2": "sample_id_2",
    "Peak Nr": "peak_nr",
    "d 18O/16O": "d18o",
    "Ampl 28": "amp_28",
    "Area 28": "area_28",
}

CARBON_13C_MAPPING = {
    "Row": "row",
    "Identifier 1": "sample_name",
    "Identifier 2": "sample_id_2",
    "Peak Nr": "peak_nr",
    "Amount": "amount",
    "Area All": "area_all",
    "Comment": "comment",
    "d 13C/12C": "d13c",
    "R 13C/12C": "r13c",
    "Ampl 44": "amp_44",
    "Ampl 45": "amp_45",
    "Ampl 46": "amp_46",
    "Area 44": "area_44",
    "Area 45": "area_45",
    "Area 46": "area_46",
}

SULFUR_34S_MAPPING = {
    "Row": "row",
    "Identifier 1": "sample_name",
    "Identifier 2": "sample_id_2",
    "Peak Nr": "peak_nr",
    "Amount": "amount",
    "Area All": "area_all",
    "Comment": "comment",
    "d 34S/32S": "d34s",
    "R 34S/32S": "r34s",
    "Ampl 64": "amp_64",
    "Ampl 66": "amp_66",
    "Area 64": "area_64",
    "Area 66": "area_66",
}

# The public objects
NITROGEN = SystemConfig(
    name="Nitrogen (N2)",
    target_column="d15n",
    column_mapping=NITROGEN_MAPPING,
    sample_peak_nr=2,
    method_precision=0.15,
    amplitude_column="amp_28",
    absolute_range=(-20.0, 50.0),
    scale="AIR-N2",
    element_symbol="N",
)


WATER_H = SystemConfig(
    name="Water (2H)",
    target_column="d2h",
    column_mapping=WATER_H_MAPPING,
    sample_peak_nr=3,
    method_precision=1.4,
    amplitude_column="amp_2",
    absolute_range=(-500.0, 100.0),  # Covers Antarctic precipitation through evaporated brines
    scale="VSMOW-SLAP",
    element_symbol="H",
)

WATER_O = SystemConfig(
    name="Water (18O)",
    target_column="d18o",
    column_mapping=WATER_O_MAPPING,
    sample_peak_nr=4,
    method_precision=0.24,
    amplitude_column="amp_28",
    absolute_range=(-60.0, 20.0),
    scale="VSMOW-SLAP",
    element_symbol="O",
)

CARBON_13C = SystemConfig(
    name="Carbon (13C)",
    target_column="d13c",
    column_mapping=CARBON_13C_MAPPING,
    sample_peak_nr=3,
    method_precision=0.15,
    amplitude_column="amp_44",
    absolute_range=(-100.0, 50.0),
    scale="VPDB",
    element_symbol="C",
)

SULFUR_34S = SystemConfig(
    name="Sulfur (34S)",
    target_column="d34s",
    column_mapping=SULFUR_34S_MAPPING,
    sample_peak_nr=2,
    method_precision=0.30,
    amplitude_column="amp_64",
    absolute_range=(-60.0, 60.0),
    scale="VCDT",
    element_symbol="S",
)
