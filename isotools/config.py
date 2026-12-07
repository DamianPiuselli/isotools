"""
Configuration module for isotope systems and their specific processing rules.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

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


def make_value_filter(
    column: Optional[str],
    values: Optional[Sequence[Any]],
) -> Callable[[pd.DataFrame], pd.DataFrame]:
    """
    Creates a flexible DataFrame value-filter closure on `column` matching any entry in `values`.

    Matches numeric values tolerantly (e.g. `3`, `3.0`, `"3"`) and strings stripped
    case-insensitively (e.g. `"N2"` matches `"n2"`). Returns identity if `column` or
    `values` is empty.
    """
    if not column or not values:
        return _identity_filter

    target_col = str(column)
    numeric_targets: set[float] = set()
    string_targets: set[str] = set()
    for val in values:
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            numeric_targets.add(float(val))
            string_targets.add(str(val).strip().lower())
        else:
            s_val = str(val).strip()
            string_targets.add(s_val.lower())
            try:
                numeric_targets.add(float(s_val))
            except ValueError:
                pass

    def _filter_values(df: pd.DataFrame) -> pd.DataFrame:
        if target_col not in df.columns:
            return df
        series = df[target_col]
        mask = pd.Series(False, index=df.index)
        if numeric_targets:
            num_series = pd.to_numeric(series, errors="coerce")
            mask = mask | num_series.isin(numeric_targets)
        if string_targets:
            str_series = series.fillna("").astype(str).str.strip().str.lower()
            mask = mask | str_series.isin(string_targets)
        return df[mask].copy()

    return _filter_values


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
    # Optional preferred peak area column name (e.g., "area_all", "area_28")
    area_column: str = ""
    # Generalized peak/component selector (takes precedence over sample_peak_nr when set)
    peak_filter_column: Optional[str] = None
    peak_filter_values: Optional[Tuple[Any, ...]] = None

    def __post_init__(self) -> None:
        if self.peak_filter_values and self.filter_func is _identity_filter:
            self.filter_func = make_value_filter(self.peak_filter_column or "peak_nr", self.peak_filter_values)
        elif self.sample_peak_nr is not None and self.filter_func is _identity_filter:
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

CARBONATE_O_MAPPING = {
    "Row": "row",
    "Identifier 1": "sample_name",
    "Identifier 2": "sample_id_2",
    "Peak Nr": "peak_nr",
    "Area All": "area_all",
    "Comment": "comment",
    "d 18O/16O": "d18o",
    "Ampl 44": "amp_44",
    "Area 44": "area_44",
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

CARBONATE_O = SystemConfig(
    name="Carbonate (18O)",
    target_column="d18o",
    column_mapping=CARBONATE_O_MAPPING,
    sample_peak_nr=None,
    method_precision=0.10,
    amplitude_column="amp_44",
    absolute_range=(-40.0, 20.0),
    scale="VPDB",
    element_symbol="O",
)

# --- CF-IRMS Technique & Scale Catalogs ---

CFIRMS_TECHNIQUES: Dict[str, Dict[str, Any]] = {
    "ea_irms": {
        "label": "EA-IRMS (Elemental Analyzer — Combustion)",
        "description": "Bulk solid/liquid combustion for δ15N, δ13C, δ34S; typically uses Blank, Linearity, Drift, and %Element.",
        "typical_systems": ["d15n", "d13c", "d34s"],
        "typical_cues": ["blank", "linearity", "drift", "elemental"],
    },
    "tcea_irms": {
        "label": "TC/EA-IRMS (High-Temperature Pyrolysis)",
        "description": "Water & organic H/O pyrolysis (δ2H, δ18O); typically uses Memory/First-k, Drift, and Linearity.",
        "typical_systems": ["d2h", "d18o"],
        "typical_cues": ["memory", "blank", "linearity", "drift"],
    },
    "gasbench": {
        "label": "GasBench / Headspace Equilibration (CO2 / Carbonates)",
        "description": "Multi-peak vial equilibration (δ13C, δ18O, δ2H); supports selecting sample peak(s) and Drift/Linearity.",
        "typical_systems": ["d18o", "d13c", "d2h"],
        "typical_cues": ["linearity", "drift"],
    },
    "generic_cfirms": {
        "label": "Generic / Pre-filtered CF-IRMS Table",
        "description": "1 row per injection without vendor peak filtering (CSV/TSV/Excel summary tables).",
        "typical_systems": ["d15n", "d13c", "d2h", "d18o", "d34s", "custom"],
        "typical_cues": ["blank", "linearity", "drift"],
    },
}

ISOTOPE_SCALES: Dict[str, list[str]] = {
    "d15n": ["AIR-N2"],
    "d13c": ["VPDB", "VPDB-LSVEC"],
    "d2h": ["VSMOW-SLAP"],
    "d18o": ["VSMOW-SLAP", "VPDB"],
    "d34s": ["VCDT"],
}
