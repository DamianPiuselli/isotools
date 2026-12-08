"""
Abstract base reader and shared canonical normalization for IRMS data sources.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Sequence, Set

import pandas as pd

from ..config import SystemConfig, _identity_filter


class BaseReader(ABC):
    """
    Abstract base class for IRMS sequence readers.

    Subclasses load a specific file or in-memory format into a raw DataFrame and
    delegate to `_normalize_dataframe()` to produce isotools' canonical schema.
    """

    def __init__(self, config: SystemConfig) -> None:
        self.config = config

    @abstractmethod
    def read(self, source: Any, **kwargs: Any) -> pd.DataFrame:
        """Reads and normalizes an IRMS sequence source into a canonical DataFrame."""

    def _normalize_dataframe(
        self,
        df: pd.DataFrame,
        source_label: str,
        exclude_rows: Optional[List[int]] = None,
        require_row: bool = True,
        require_peak_nr: bool = True,
        decimal: str = ".",
    ) -> pd.DataFrame:
        """
        Cleans headers, validates and maps essential columns non-destructively,
        tracks missing sample peaks prior to peak filtering, coerces numeric columns,
        and applies row exclusions.
        """
        df = df.copy()

        # 1. Clean headers (collapse repeated Isodat whitespace)
        df.columns = df.columns.astype(str).str.replace(r"\s+", " ", regex=True).str.strip()

        # 2. Build normalized lookup and map configured + canonical columns (first match wins)
        df_cols_norm: Dict[str, str] = {str(col).lower().replace(" ", ""): str(col) for col in df.columns}
        dynamic_mapping: Dict[str, str] = {}
        mapped_internal_names: Set[str] = set()

        for raw_col, internal_name in self.config.column_mapping.items():
            if internal_name in mapped_internal_names:
                continue
            raw_col_norm = raw_col.lower().replace(" ", "")
            if raw_col_norm in df_cols_norm:
                actual_col = df_cols_norm[raw_col_norm]
                dynamic_mapping[actual_col] = internal_name
                mapped_internal_names.add(internal_name)

        canonical_exact: Set[str] = {
            c
            for c in (
                "sample_name",
                "row",
                "peak_nr",
                "amount",
                "comment",
                "area_all",
                "sample_id_2",
                self.config.target_column,
                self.config.amplitude_column,
            )
            if c
        }
        for col in df.columns:
            col_str = str(col)
            if col_str in dynamic_mapping:
                continue
            col_lower = col_str.lower()
            if col_lower in canonical_exact or col_lower.startswith(("area_", "amp_", "r1", "r3")):
                if col_lower not in mapped_internal_names:
                    dynamic_mapping[col_str] = col_lower
                    mapped_internal_names.add(col_lower)

        # 3. Validate essential columns
        essential_internal_names: List[str] = ["sample_name", self.config.target_column]
        if require_row and "row" in self.config.column_mapping.values():
            essential_internal_names.append("row")
        has_peak_filter = (
            self.config.sample_peak_nr is not None
            or bool(self.config.peak_filter_values)
            or self.config.filter_func is not _identity_filter
        )
        if require_peak_nr and has_peak_filter and "peak_nr" in self.config.column_mapping.values():
            essential_internal_names.append("peak_nr")

        missing_essential = [name for name in essential_internal_names if name not in mapped_internal_names]
        if missing_essential:
            raise ValueError(
                f"Missing ESSENTIAL columns in '{source_label}': {missing_essential}. "
                f"These are required for IRMS processing. Found columns: {list(df.columns)}"
            )

        # 4. Rename columns
        df = df.rename(columns=dynamic_mapping)

        if self.config.peak_filter_values:
            filter_col = self.config.peak_filter_column or "peak_nr"
            if filter_col not in df.columns:
                raise ValueError(
                    f"Peak filter column '{filter_col}' not found in '{source_label}'. "
                    f"Available columns: {list(df.columns)}"
                )

        # 5. Standardize sample names (drop missing/empty)
        if "sample_name" in df.columns:
            df = df[df["sample_name"].notna()].copy()
            df["sample_name"] = df["sample_name"].astype(str).str.strip()
            df = df[df["sample_name"] != ""].copy()

        # Synthesize sequential row IDs for pre-filtered or rowless inputs
        if "row" not in df.columns:
            df["row"] = list(range(1, len(df) + 1))

        # Coerce row and peak_nr before filtering so string-formatted cells work cleanly
        df = self._coerce_numeric_columns(df, targets=("row", "peak_nr"), decimal=decimal)

        # 6. Track raw row metadata before peak filtering
        missing_sample_info: Dict[int, str] = {}
        if "row" in df.columns:
            all_raw_rows = {int(r) for r in df["row"].dropna().unique()}
            filtered_df = self.config.filter_func(df)
            filtered_rows = {int(r) for r in filtered_df["row"].dropna().unique()}
            missing_rows = sorted(all_raw_rows - filtered_rows)
            for r in missing_rows:
                sub = df[df["row"] == r]
                name = str(sub["sample_name"].iloc[0]) if "sample_name" in sub.columns and not sub.empty else f"Row {r}"
                missing_sample_info[int(r)] = name
            df = filtered_df
            df.attrs["missing_sample_rows_info"] = missing_sample_info
            df.attrs["all_raw_rows"] = sorted(all_raw_rows)
        else:
            df = self.config.filter_func(df)

        # 6b. Coerce expected numeric columns if stored as object/string dtype
        df = self._coerce_numeric_columns(df, decimal=decimal)

        # 7. Apply manual row exclusions
        if exclude_rows and "row" in df.columns:
            df = df[~df["row"].isin(exclude_rows)]

        return df

    def _coerce_numeric_columns(
        self,
        df: pd.DataFrame,
        targets: Optional[Sequence[str]] = None,
        decimal: str = ".",
    ) -> pd.DataFrame:
        """Coerces expected numeric measurement columns to numeric dtype."""
        if targets is not None:
            numeric_targets = list(targets)
        else:
            numeric_targets = [
                self.config.target_column,
                self.config.amplitude_column,
                self.config.area_column,
                "amount",
                "row",
                "peak_nr",
            ]
            numeric_targets.extend(str(c) for c in df.columns if str(c).startswith(("area_", "amp_", "r1", "r3")))

        for col in set(numeric_targets):
            if col and col in df.columns and not pd.api.types.is_numeric_dtype(df[col]):
                series = df[col]
                if decimal != ".":
                    series = series.map(lambda v: v.strip().replace(decimal, ".") if isinstance(v, str) else v)
                df[col] = pd.to_numeric(series, errors="coerce")
        return df
