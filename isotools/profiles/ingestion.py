"""
Declarative CF-IRMS ingestion specification, vendor presets, and schema auto-detection.
"""

import csv
import io
import re
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

from ..config import SystemConfig, _identity_filter, make_value_filter

ROLE_LABELS: Dict[str, str] = {
    "sample_name": "Sample Name (Required)",
    "raw_delta": "Raw δ Value (Required)",
    "row": "Row / Run Order (Optional)",
    "peak_nr": "Peak Nr / Component (Optional)",
    "area": "Peak Area (Optional — Blank/Linearity/%Element)",
    "amplitude": "Signal / Amplitude (Optional — Triage & Alerts)",
    "amount": "Sample Mass / Amount (Optional — %Element)",
    "comment": "Comment / Notes (Optional)",
}

VENDOR_PRESETS: Dict[str, Dict[str, Any]] = {
    "isodat": {
        "label": "Thermo Isodat (.xlsx / .csv)",
        "synonyms": {
            "sample_name": ["Identifier 1", "Ident 1", "Sample Name", "Analysis", "sample_name"],
            "row": ["Row", "Run", "Nr", "Index", "row"],
            "peak_nr": ["Peak Nr", "Peak", "Peak#", "peak_nr"],
            "area": ["Area All", "Area 44", "Area 28", "Area 2", "Area 64", "area_all"],
            "amplitude": ["Ampl 44", "Ampl 28", "Ampl 2", "Ampl 64", "Ampl All", "Amplitude"],
            "amount": ["Amount", "Weight", "Mass", "amount"],
            "comment": ["Comment", "Comments", "Notes", "comment"],
        },
        "delta_synonyms": {
            "d15n": ["d 15N/14N", "d15N/14N", "d15N", "d15n"],
            "d13c": ["d 13C/12C", "d13C/12C", "d13C", "d13c"],
            "d2h": ["d 2H/1H", "d 3H2/2H2", "d2H/1H", "d2H", "d2h"],
            "d18o": ["d 18O/16O", "d18O/16O", "d18O", "d18o"],
            "d34s": ["d 34S/32S", "d34S/32S", "d34S", "d34s"],
        },
    },
    "ionos": {
        "label": "Elementar ionOS / isoprime (.csv / .xlsx)",
        "synonyms": {
            "sample_name": ["Name", "Sample", "Sample Name", "Sample ID", "Ident"],
            "row": ["#", "Index", "Run Order", "Order", "Row", "Cycle"],
            "peak_nr": ["Peak", "Component", "Peak Nr", "Species", "Peak ID"],
            "area": ["Peak Area", "Total Area", "Area", "Area All", "15N Area", "13C Area", "18O Area"],
            "amplitude": ["Max Height", "Height", "Signal", "Ampl", "Intensity", "Amplitude"],
            "amount": ["Weight [mg]", "Weight (mg)", "Weight", "Mass [mg]", "Mass", "Amount"],
            "comment": ["Info", "Comment", "Memo", "Notes"],
        },
        "delta_synonyms": {
            "d15n": ["d15N", "δ15N", "d15N [‰]", "d15N_raw", "d 15N/14N"],
            "d13c": ["d13C", "δ13C", "d13C [‰]", "d13C_raw", "d 13C/12C"],
            "d2h": ["d2H", "δ2H", "d2H [‰]", "dD", "d2H_raw", "d 2H/1H"],
            "d18o": ["d18O", "δ18O", "d18O [‰]", "d18O_raw", "d 18O/16O"],
            "d34s": ["d34S", "δ34S", "d34S [‰]", "d34S_raw", "d 34S/32S"],
        },
    },
    "callisto": {
        "label": "Sercon Callisto (.csv / .xlsx)",
        "synonyms": {
            "sample_name": ["Sample ID", "Sample Name", "Identifier", "Sample"],
            "row": ["Run #", "Run", "Seq", "Row", "Index"],
            "peak_nr": ["Peak", "Peak #", "Peak Nr", "Component"],
            "area": ["Beam Area", "Total Area", "Area", "Area All"],
            "amplitude": ["Peak Height", "Height", "Ampl", "Amplitude"],
            "amount": ["Sample Weight", "Weight", "Mass", "Amount"],
            "comment": ["Comment", "Notes"],
        },
        "delta_synonyms": {
            "d15n": ["15N/14N", "d15N", "d15N raw", "d 15N/14N"],
            "d13c": ["13C/12C", "d13C", "d13C raw", "d 13C/12C"],
            "d2h": ["2H/1H", "d2H", "d2H raw", "d 2H/1H"],
            "d18o": ["18O/16O", "d18O", "d18O raw", "d 18O/16O"],
            "d34s": ["34S/32S", "d34S", "d34S raw", "d 34S/32S"],
        },
    },
    "generic": {
        "label": "Generic CF-IRMS Table",
        "synonyms": {
            "sample_name": [
                "sample_name",
                "Sample",
                "Sample ID",
                "Sample Name",
                "Identity",
                "Name",
                "ID",
                "Identifier 1",
            ],
            "row": ["row", "Row", "Position", "Order", "Run", "Index", "Seq", "#"],
            "peak_nr": ["peak_nr", "Peak Nr", "Peak", "Component", "Species"],
            "area": ["area_all", "Area", "Total Area", "Peak Area", "Area All", "Intensity"],
            "amplitude": ["Amplitude", "Signal", "Signal_44", "Signal_28", "Height", "Ampl"],
            "amount": ["amount", "Amount", "Weight", "Mass", "mg"],
            "comment": ["comment", "Comment", "Notes", "Remark"],
        },
        "delta_synonyms": {
            "d15n": ["d15n", "d15N", "d15N_raw", "δ15N", "d 15N/14N"],
            "d13c": ["d13c", "d13C", "d13C_raw", "δ13C", "d 13C/12C"],
            "d2h": ["d2h", "d2H", "d2H_raw", "δ2H", "dD", "d 2H/1H"],
            "d18o": ["d18o", "d18O", "d18O_raw", "δ18O", "d 18O/16O"],
            "d34s": ["d34s", "d34S", "d34S_raw", "δ34S", "d 34S/32S"],
        },
    },
}


@dataclass
class IngestionSpec:
    """
    Declarative CF-IRMS table layout, column role mapping, and peak-selection rules.
    """

    vendor_preset: str = "auto"
    technique: str = "ea_irms"
    scale: Optional[str] = None
    sheet_name: Union[int, str] = 0
    header_row: int = 0
    delimiter: Optional[str] = None
    decimal: str = "."
    column_map: Dict[str, str] = field(default_factory=dict)
    peak_filter_mode: Literal["default", "none", "values"] = "default"
    peak_filter_column: Optional[str] = None
    peak_filter_values: List[Union[int, float, str]] = field(default_factory=list)


def _norm_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def detect_delimiter(data: bytes, filename: str = "") -> str:
    """
    Infers the most likely field delimiter ('\\t', ';', or ',') from delimited text bytes.
    """
    suffix = Path(filename).suffix.lower() if filename else ""
    try:
        sample_text = data[:16384].decode("utf-8", errors="replace")
    except Exception:
        return "\t" if suffix == ".tsv" else ","

    lines = [line for line in sample_text.splitlines() if line.strip()][:25]
    if not lines:
        return "\t" if suffix == ".tsv" else ","

    # Scan candidate lines (skipping metadata preamble lines with 0 delimiters)
    best_sep = "\t" if suffix == ".tsv" else ","
    best_score = -1.0
    for sep in ("\t", ";", ","):
        counts = [line.count(sep) for line in lines if line.count(sep) >= 2]
        if not counts:
            continue
        # Reward frequency and consistency across lines (tabular header + data rows)
        median_cnt = float(np.median(counts))
        consistency = sum(1 for c in counts if c == int(round(median_cnt)))
        score = consistency * 10.0 + median_cnt
        if score > best_score:
            best_score = score
            best_sep = sep
    return best_sep


def _read_preview_matrix(
    data: bytes,
    filename: str,
    sheet_name: Union[int, str] = 0,
    delimiter: Optional[str] = None,
    max_rows: int = 15,
) -> pd.DataFrame:
    """Reads up to `max_rows` with `header=None` to inspect preamble vs. header rows."""
    suffix = Path(filename).suffix.lower()
    if suffix in {".xlsx", ".xls", ".xlsm"}:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
            return pd.read_excel(io.BytesIO(data), sheet_name=sheet_name, header=None, nrows=max_rows)
    sep = delimiter if delimiter is not None else detect_delimiter(data, filename)
    text = data[:32768].decode("utf-8", errors="replace")
    parsed_rows: List[List[str]] = []
    for row in csv.reader(io.StringIO(text), delimiter=sep):
        parsed_rows.append(row)
        if len(parsed_rows) >= max_rows:
            break
    if not parsed_rows:
        return pd.DataFrame()
    max_cols = max(len(r) for r in parsed_rows)
    padded = [r + [""] * (max_cols - len(r)) for r in parsed_rows]
    return pd.DataFrame(padded)


def detect_header_row(
    data: bytes,
    filename: str,
    sheet_name: Union[int, str] = 0,
    delimiter: Optional[str] = None,
    max_scan: int = 15,
) -> int:
    """
    Scans the top `max_scan` rows of an uploaded file and returns the 0-based index
    of the most likely column-header row (defaults to 0).
    """
    try:
        preview = _read_preview_matrix(data, filename, sheet_name=sheet_name, delimiter=delimiter, max_rows=max_scan)
    except Exception:
        return 0

    if preview.empty:
        return 0

    header_tokens = {
        "row",
        "position",
        "identifier1",
        "ident1",
        "identity",
        "sample",
        "samplename",
        "sampleid",
        "name",
        "peak",
        "peaknr",
        "component",
        "area",
        "areaall",
        "peakarea",
        "ampl",
        "amplitude",
        "amount",
        "weight",
        "mass",
        "measuredisotopedelta",
        "d15n",
        "d13c",
        "d18o",
        "d2h",
        "d34s",
        "d15n14n",
        "d13c12c",
        "d18o16o",
        "d2h1h",
        "d34s32s",
    }

    best_idx = 0
    best_score = -1
    for r_idx in range(len(preview)):
        row_vals = [str(v).strip() for v in preview.iloc[r_idx].tolist() if pd.notna(v) and str(v).strip()]
        if len(row_vals) < 2:
            continue
        norm_cells = {_norm_token(v) for v in row_vals}
        matches = sum(
            1
            for cell in norm_cells
            if cell in header_tokens
            or any(tok in cell for tok in ("sample", "identifier", "d13c", "d15n", "d18o", "d2h", "d34s"))
        )
        if matches >= 2 and matches > best_score:
            best_score = matches
            best_idx = int(r_idx)
    return best_idx


def read_raw_table_bytes(
    data: bytes,
    filename: str,
    sheet_name: Union[int, str] = 0,
    header_row: int = 0,
    delimiter: Optional[str] = None,
    decimal: str = ".",
) -> pd.DataFrame:
    """
    Reads raw uploaded bytes into a pandas DataFrame without imposing Isodat column names.
    Collapses repeated whitespace in headers cleanly.
    """
    suffix = Path(filename).suffix.lower()
    if suffix in {".xlsx", ".xls", ".xlsm"}:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
            df = pd.read_excel(io.BytesIO(data), sheet_name=sheet_name, header=header_row)
    else:
        sep = delimiter if delimiter is not None else detect_delimiter(data, filename)
        df = pd.read_csv(io.BytesIO(data), sep=sep, header=header_row, decimal=decimal)

    df.columns = df.columns.astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    return df


def _match_column(
    candidates: Sequence[str],
    available: Sequence[str],
    used: set[str],
    *,
    allow_substring: bool = True,
) -> Optional[str]:
    norm_to_actual: Dict[str, str] = {}
    for col in available:
        if col not in used:
            norm_to_actual.setdefault(_norm_token(col), col)

    # 1. Exact normalized match
    for cand in candidates:
        c_norm = _norm_token(cand)
        if c_norm in norm_to_actual:
            return norm_to_actual[c_norm]

    if not allow_substring:
        return None

    # 2. Substring match on longer tokens (>= 4 chars)
    for cand in candidates:
        c_norm = _norm_token(cand)
        if len(c_norm) < 4:
            continue
        for col in available:
            if col in used:
                continue
            if c_norm in _norm_token(col):
                return col
    return None


def guess_column_map(
    columns: Sequence[str],
    target_column: str,
    vendor_preset: str = "auto",
) -> Tuple[str, Dict[str, str]]:
    """
    Auto-guesses `(matched_preset, column_map)` from raw column headers.
    Guarantees each raw column is assigned to at most one semantic role,
    prioritizing exact normalized matches across all roles before substring fallbacks.
    """
    cols = [str(c) for c in columns]
    target_key = target_column.strip().lower()
    presets_to_try = (
        ["isodat", "ionos", "callisto", "generic"]
        if vendor_preset == "auto" or vendor_preset not in VENDOR_PRESETS
        else [vendor_preset]
    )

    best_preset = presets_to_try[0]
    best_map: Dict[str, str] = {}
    best_score = -1
    roles_order = ("sample_name", "row", "peak_nr", "area", "amplitude", "amount", "comment")

    for preset_name in presets_to_try:
        preset = VENDOR_PRESETS[preset_name]
        used: set[str] = set()
        mapping: Dict[str, str] = {}

        delta_cands = list(preset.get("delta_synonyms", {}).get(target_key, []))
        delta_cands.extend(
            [
                target_key,
                "Measured isotope delta",
                "isotope delta",
                "delta",
                "d_raw",
                "d13c",
                "d15n",
                "d18o",
                "d2h",
                "d34s",
            ]
        )

        # Pass 1: exact normalized matches across all roles (prevents e.g. 'Peak' stealing 'Peak Area')
        delta_col = _match_column(delta_cands, cols, used, allow_substring=False)
        if delta_col:
            mapping["raw_delta"] = delta_col
            used.add(delta_col)
        for role in roles_order:
            cands = preset.get("synonyms", {}).get(role, [])
            matched = _match_column(cands, cols, used, allow_substring=False)
            if matched:
                mapping[role] = matched
                used.add(matched)

        # Pass 2: substring fallback for any still-unmatched roles
        if "raw_delta" not in mapping:
            delta_col = _match_column(delta_cands, cols, used, allow_substring=True)
            if delta_col:
                mapping["raw_delta"] = delta_col
                used.add(delta_col)
        for role in roles_order:
            if role in mapping:
                continue
            cands = preset.get("synonyms", {}).get(role, [])
            matched = _match_column(cands, cols, used, allow_substring=True)
            if matched:
                mapping[role] = matched
                used.add(matched)

        score = len(mapping) + (2 if "sample_name" in mapping and "raw_delta" in mapping else 0)
        if score > best_score:
            best_score = score
            best_preset = preset_name
            best_map = mapping

    return best_preset, best_map


def summarize_peak_candidates(
    raw_df: pd.DataFrame,
    peak_col: str,
    amp_col: Optional[str] = None,
    sample_col: Optional[str] = None,
) -> pd.DataFrame:
    """
    Summarizes unique values in a candidate peak/component column with row counts,
    median amplitudes, and example sample names so analysts can pick the sample peak visually.
    """
    if peak_col not in raw_df.columns or raw_df.empty:
        return pd.DataFrame(columns=["value", "count", "median_amplitude", "sample_preview"])

    rows: List[Dict[str, Any]] = []
    amp_num = pd.to_numeric(raw_df[amp_col], errors="coerce") if amp_col and amp_col in raw_df.columns else None

    for val, grp in raw_df.groupby(peak_col, dropna=True, sort=True):
        med_amp: Optional[float] = None
        if amp_num is not None:
            sub_amp = amp_num.loc[grp.index].dropna()
            if not sub_amp.empty:
                med_amp = round(float(sub_amp.median()), 1)

        preview = ""
        if sample_col and sample_col in grp.columns:
            uniq_samples = grp[sample_col].dropna().astype(str).str.strip().unique().tolist()
            preview = ", ".join(uniq_samples[:3]) + ("…" if len(uniq_samples) > 3 else "")

        clean_val: Union[int, float, str]
        if isinstance(val, (int, np.integer)):
            clean_val = int(val)
        elif isinstance(val, (float, np.floating)) and float(val).is_integer():
            clean_val = int(val)
        else:
            clean_val = str(val).strip()

        rows.append(
            {
                "value": clean_val,
                "count": int(len(grp)),
                "median_amplitude": med_amp,
                "sample_preview": preview,
            }
        )

    return pd.DataFrame(rows)


def build_config_from_ingestion(
    base_config: SystemConfig,
    spec: IngestionSpec,
    *,
    custom_name: Optional[str] = None,
    custom_target_column: Optional[str] = None,
    custom_element_symbol: Optional[str] = None,
    method_precision: Optional[float] = None,
    absolute_range: Optional[Tuple[float, float]] = None,
) -> SystemConfig:
    """
    Builds a fresh `SystemConfig` from a preset/base config plus a declarative `IngestionSpec`.
    Never mutates `base_config`.
    """
    target_col = (custom_target_column or base_config.target_column).strip().lower()
    amp_internal = base_config.amplitude_column or "amp_signal"
    area_internal = "area_all"

    role_to_internal: Dict[str, str] = {
        "sample_name": "sample_name",
        "raw_delta": target_col,
        "row": "row",
        "peak_nr": "peak_nr",
        "area": area_internal,
        "amplitude": amp_internal,
        "amount": "amount",
        "comment": "comment",
    }

    role_priority = (
        "sample_name",
        "raw_delta",
        "row",
        "peak_nr",
        "area",
        "amplitude",
        "amount",
        "comment",
    )
    explicit_internals: set[str] = set()
    new_mapping: Dict[str, str] = {}
    resolved_internals: Dict[str, str] = {}

    for role in role_priority:
        if role not in spec.column_map:
            continue
        raw_clean = str(spec.column_map[role]).strip()
        internal = role_to_internal.get(role)
        if not raw_clean or not internal:
            continue
        if raw_clean in new_mapping:
            # Do not overwrite a higher-priority role when two roles share one raw column
            # (e.g. 'Peak area' selected for both area and amplitude).
            resolved_internals[role] = new_mapping[raw_clean]
            explicit_internals.add(internal)
            continue
        new_mapping[raw_clean] = internal
        resolved_internals[role] = internal
        explicit_internals.add(internal)

    # Handle any unrecognized custom keys deterministically if present
    for role, raw_col in spec.column_map.items():
        if role in role_priority:
            continue
        raw_clean = str(raw_col).strip()
        internal = role_to_internal.get(role)
        if raw_clean and internal and raw_clean not in new_mapping:
            new_mapping[raw_clean] = internal
            resolved_internals[role] = internal
            explicit_internals.add(internal)

    # Retain base mappings only for auxiliary roles when spec.column_map is non-empty
    # so intentionally unmapped 'row' or 'peak_nr' on generic Excel files are not required.
    skip_fallback = {"row", "peak_nr"} if spec.column_map else set()
    for raw_col, internal in base_config.column_mapping.items():
        if internal == base_config.target_column and target_col != base_config.target_column:
            continue
        if internal in skip_fallback:
            continue
        if internal not in explicit_internals and raw_col not in new_mapping:
            new_mapping[raw_col] = internal

    updates: Dict[str, Any] = {
        "target_column": target_col,
        "column_mapping": new_mapping,
    }
    if custom_name is not None and custom_name.strip():
        updates["name"] = custom_name.strip()
    if custom_element_symbol is not None:
        updates["element_symbol"] = custom_element_symbol.strip()
    if spec.scale is not None and spec.scale.strip():
        updates["scale"] = spec.scale.strip()
    if "area" in resolved_internals:
        updates["area_column"] = resolved_internals["area"]
    if "amplitude" in resolved_internals:
        updates["amplitude_column"] = resolved_internals["amplitude"]
    if method_precision is not None:
        updates["method_precision"] = float(method_precision)
    if absolute_range is not None:
        updates["absolute_range"] = absolute_range

    if spec.peak_filter_mode == "none":
        updates["sample_peak_nr"] = None
        updates["peak_filter_column"] = None
        updates["peak_filter_values"] = None
        updates["filter_func"] = _identity_filter
    elif spec.peak_filter_mode == "values":
        vals = tuple(spec.peak_filter_values)
        raw_peak_col = spec.column_map.get("peak_nr", "").strip()
        if not spec.peak_filter_column or spec.peak_filter_column == raw_peak_col:
            filter_col = "peak_nr"
        else:
            filter_col = spec.peak_filter_column
        updates["peak_filter_column"] = filter_col
        updates["peak_filter_values"] = vals
        updates["filter_func"] = make_value_filter(filter_col, vals)
        if filter_col == "peak_nr" and len(vals) == 1 and isinstance(vals[0], int) and not isinstance(vals[0], bool):
            updates["sample_peak_nr"] = vals[0]
        else:
            updates["sample_peak_nr"] = None

    return replace(base_config, **updates)
