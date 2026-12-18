"""
Core processing logic for IRMS data batches.
"""

# pylint: disable=too-many-lines
import datetime
import inspect
import os
import re
import warnings
from datetime import datetime as dt
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from .config import SystemConfig
from .diagnostics import detect_batch_outliers
from .elemental import attach_elemental_to_summary, execute_elemental_calibration
from .metrology import compute_batch_expanded_uncertainty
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
from .plotting import plot_batch_calibration, plot_batch_drift
from .profiles import LabProfile
from .readers import BaseReader, CsvReader, DataFrameReader, IsodatReader
from .reporting.excel import export_batch_to_excel
from .reporting.html import generate_html_report
from .standards import get_standard, scales_compatible
from .strategies.abstract import CalibrationStrategy


class Batch:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """
    The central object representing a single IRMS run/sequence.

    Manages the lifecycle of data from Raw -> Cleaned -> Calibrated -> Reported.
    Enforces the canonical CF-IRMS order of operations:
        0. Exclusions -> 0b. Memory Correction -> 1. Blank Correction ->
        2. Linearity Correction -> 3. Drift Correction -> 4. Scale Normalization ->
        4b. Elemental Composition Calibration
    """

    def __init__(  # pylint: disable=too-many-statements
        self,
        filepath: str,
        config: SystemConfig,
        sheet_name: int | str = 0,
        custom_standards: Optional[List[ReferenceMaterial]] = None,
        profile: Optional[LabProfile] = None,
        reader: Optional[BaseReader | type[BaseReader]] = None,
        *,
        header_row: int = 0,
        delimiter: Optional[str] = None,
        decimal: str = ".",
        _dataframe: Optional[pd.DataFrame] = None,
    ):
        """
        Initializes a new Batch from an IRMS sequence file or custom reader.

        Args:
            filepath: Path to the .xls, .xlsx, .csv, or .tsv sequence file.
            config: SystemConfig defining the isotope system.
            sheet_name: Name or index of the Excel sheet to read.
            custom_standards: Optional batch-local ReferenceMaterial list checked
                before the global standards registry without mutating globals.
            profile: Optional LabProfile providing laboratory-specific working
                standards, system overrides, blank identifiers, and report branding.
            reader: Optional BaseReader instance or subclass overriding auto-detection.
        """
        self.profile: Optional[LabProfile] = profile
        if profile is not None:
            config = profile.apply_to_config(config)

        self.config = config
        self.filepath = filepath
        self.custom_standards: List[ReferenceMaterial] = list(custom_standards or []) + (
            list(profile.standards) if profile is not None else []
        )

        # 1. Load the Raw Data (Replicates Table)
        if reader is not None:
            active_reader: BaseReader = (
                reader(config) if isinstance(reader, type) and issubclass(reader, BaseReader) else reader
            )
        elif _dataframe is not None:
            active_reader = DataFrameReader(config)
        elif str(filepath).lower().endswith((".csv", ".tsv", ".txt")):
            active_reader = CsvReader(config)
        else:
            active_reader = IsodatReader(config)

        if _dataframe is not None:
            if reader is not None:
                self.replicates = active_reader.read(_dataframe)
            else:
                self.replicates = active_reader.read(_dataframe, source_label=filepath)
        elif isinstance(active_reader, CsvReader):
            self.replicates = active_reader.read(filepath, sep=delimiter, header=header_row, decimal=decimal)
        elif reader is None:
            self.replicates = active_reader.read(filepath, sheet_name=sheet_name, header=header_row, decimal=decimal)
        else:
            sig = inspect.signature(active_reader.read)
            if "sheet_name" in sig.parameters:
                self.replicates = active_reader.read(filepath, sheet_name=sheet_name)
            else:
                self.replicates = active_reader.read(filepath)

        self.replicates["excluded"] = False

        # Initialize working_value as a copy of the raw target
        self.replicates["working_value"] = self.replicates[config.target_column].copy()

        # 2. State Containers
        self.anchors: Dict[str, ReferenceMaterial] = {}
        self.controls: Dict[str, ReferenceMaterial] = {}
        self.drift_monitors: Dict[str, ReferenceMaterial] = {}
        self.stages: Dict[str, CorrectionStage] = {}

        # Stage 0b: Memory (carryover) correction state
        self.memory_correction_applied: bool = False
        self.memory_coefficients: Optional[List[float]] = None
        self.memory_info: Optional[Dict[str, Any]] = None

        # Stage 1: Blank correction state
        self.blank_correction_applied: bool = False
        self.blank_info: Optional[Dict[str, Any]] = None

        # Stage 2: Linearity correction state
        self.linearity_correction_applied: bool = False
        self.linearity_slope: Optional[float] = None
        self.linearity_std_err: Optional[float] = None
        self.linearity_ci95: Optional[float] = None
        self.linearity_p_value: Optional[float] = None
        self.linearity_r2: Optional[float] = None
        self.linearity_substance_used: Optional[str] = None
        self.linearity_area_ref: Optional[float] = None
        self.linearity_is_direct: bool = False
        self.linearity_source: Optional[str] = None
        self.linearity_info: Optional[Dict[str, Any]] = None

        # Stage 3: Drift correction state
        self.drift_correction_applied: bool = False
        self.drift_monitor_used: Optional[str] = None
        self.drift_slope: Optional[float] = None
        self.drift_std_err: Optional[float] = None
        self.drift_ci95: Optional[float] = None
        self.drift_p_value: Optional[float] = None
        self.drift_r2: Optional[float] = None
        self.drift_info: Optional[Dict[str, Any]] = None

        # Stage 4b: Elemental composition calibration state
        self.elemental_calibration_applied: bool = False
        self.elemental_info: Optional[Dict[str, Any]] = None
        self._elemental_params: Optional[Dict[str, Any]] = None

        # External sample metadata state
        self.metadata: Optional[pd.DataFrame] = None
        self._metadata_cols: List[str] = []

        # Processing & diagnostics state
        self.use_method_precision: bool = False
        self._anchor_counts: Dict[str, int] = {}
        self._anchor_dofs: Dict[str, float] = {}
        self._stage_type_a_terms: List[tuple[np.ndarray, float]] = []
        self.summary: Optional[pd.DataFrame] = None
        self.strategy: Optional[CalibrationStrategy] = None
        self._alerts: pd.DataFrame = pd.DataFrame(columns=["row", "sample_name", "reason"])
        self._acquisition_date: Optional[str] = None
        self._missing_sample_rows_info: Dict[int, str] = dict(self.replicates.attrs.get("missing_sample_rows_info", {}))
        self._initial_missing_sample_rows_info: Dict[int, str] = dict(self._missing_sample_rows_info)

        # 3. Initial Diagnostics
        self.detect_outliers()
        self.initial_alerts: pd.DataFrame = self._alerts.copy()
        if not self._alerts.empty:
            warnings.warn(
                f"Detected {len(self._alerts)} suspicious data points on initial load. "
                "Check the .alerts property for details.",
                stacklevel=2,
            )

    @classmethod
    def from_dataframe(
        cls,
        df: pd.DataFrame,
        config: SystemConfig,
        custom_standards: Optional[List[ReferenceMaterial]] = None,
        profile: Optional[LabProfile] = None,
        source_name: str = "<DataFrame>",
    ) -> "Batch":
        """Initializes a Batch directly from an in-memory pandas DataFrame."""
        return cls(
            filepath=source_name,
            config=config,
            custom_standards=custom_standards,
            profile=profile,
            _dataframe=df,
        )

    @property
    def filename(self) -> str:
        """Returns the basename of the source data file."""
        return os.path.basename(self.filepath) if self.filepath else "Unknown File"

    @property
    def acquisition_date(self) -> str:
        """
        Returns the measurement/acquisition date (YYYY-MM-DD).
        Can be set manually or inferred from filename/file mtime.
        """
        if self._acquisition_date:
            return self._acquisition_date

        if self.filepath:
            fname = os.path.basename(self.filepath)
            m_ymd = re.search(r"(\d{4})[-_]?(\d{2})[-_]?(\d{2})", fname)
            if m_ymd:
                y, m, d = m_ymd.groups()
                if 1990 <= int(y) <= 2100:
                    try:
                        d_obj = datetime.date(int(y), int(m), int(d))
                        return d_obj.strftime("%Y-%m-%d")
                    except ValueError:
                        pass

            m_dmy = re.search(r"(\d{2})(\d{2})(\d{2,4})", fname)
            if m_dmy:
                d, m, y = m_dmy.groups()
                if len(y) == 2:
                    y = "20" + y
                if 1990 <= int(y) <= 2100:
                    try:
                        d_obj = datetime.date(int(y), int(m), int(d))
                        return d_obj.strftime("%Y-%m-%d")
                    except ValueError:
                        pass

            try:
                mtime = os.path.getmtime(self.filepath)
                return datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
            except OSError:
                pass

        return dt.now().strftime("%Y-%m-%d")

    @acquisition_date.setter
    def acquisition_date(self, value: str):
        self._acquisition_date = value

    @property
    def data_view(self) -> pd.DataFrame:
        """Returns the full raw data for preliminary analysis and inspection."""
        return self.replicates

    @property
    def alerts(self) -> pd.DataFrame:
        """Returns a table of flagged outliers and problematic data."""
        return self._alerts

    @property
    def missing_sample_rows_info(self) -> Dict[int, str]:
        """Returns a mapping of missing sample row IDs to sample identifiers."""
        return dict(self._missing_sample_rows_info)

    def is_blank_mask(self, df: pd.DataFrame) -> pd.Series:
        """Returns a boolean Series marking rows that match the active blank identifier."""
        blank_stage = self.stages.get("blank")
        if isinstance(blank_stage, BlankStage):
            return blank_stage.is_blank_mask(df)
        if not self.blank_correction_applied or not self.blank_info or "sample_name" not in df.columns:
            return pd.Series(False, index=df.index)
        blank_id = str(self.blank_info.get("identifier", "")).strip().lower()
        if not blank_id:
            return pd.Series(False, index=df.index)
        return df["sample_name"].astype(str).str.strip().str.lower() == blank_id

    def _is_blank_mask(self, df: pd.DataFrame) -> pd.Series:
        """Backward-compatible alias for is_blank_mask."""
        return self.is_blank_mask(df)

    def detect_outliers(self):
        """
        Runs automatic diagnostics to identify suspicious data points and updates `.alerts`.
        """
        self._alerts = detect_batch_outliers(self)

    @property
    def excluded_rows_list(self) -> List[int]:
        """Returns a sorted list of unique Isodat row IDs currently marked as excluded."""
        if (
            hasattr(self, "replicates")
            and isinstance(self.replicates, pd.DataFrame)
            and "row" in self.replicates.columns
            and "excluded" in self.replicates.columns
        ):
            excluded_df = self.replicates[self.replicates["excluded"]]
            if not excluded_df.empty:
                vals = []
                for r in excluded_df["row"].dropna().unique():
                    try:
                        vals.append(int(r))
                    except (TypeError, ValueError):
                        continue
                return sorted(set(vals))
        return []

    # --- Data Cleaning & Canonical Correction Pipeline ---

    def exclude_rows(self, row_ids: List[int]):
        """
        Manually excludes specific rows (by Isodat Row number) from processing.
        Automatically recomputes active pre-calibration corrections and refreshes diagnostics.

        Args:
            row_ids: List of 'row' numbers to exclude.
        """
        if "row" in self.replicates.columns:
            mask = self.replicates["row"].isin(row_ids)
            self.replicates.loc[mask, "excluded"] = True
            for r in row_ids:
                self._missing_sample_rows_info.pop(r, None)
            self._recompute_working_values()
        else:
            raise KeyError("Data does not contain 'row' column for exclusion.")

    def include_rows(self, row_ids: List[int]):
        """
        Re-includes previously excluded rows (by Isodat Row number) and recomputes
        active pre-calibration corrections and diagnostics.
        """
        if "row" in self.replicates.columns:
            mask = self.replicates["row"].isin(row_ids)
            self.replicates.loc[mask, "excluded"] = False
            for r in row_ids:
                if r in self._initial_missing_sample_rows_info:
                    self._missing_sample_rows_info[r] = self._initial_missing_sample_rows_info[r]
            self._recompute_working_values()
        else:
            raise KeyError("Data does not contain 'row' column for inclusion.")

    def reset_exclusions(self):
        """Clears all manual and automatic row exclusions and recomputes the pipeline."""
        self.replicates["excluded"] = False
        self._missing_sample_rows_info = dict(self._initial_missing_sample_rows_info)
        self._recompute_working_values()

    def exclude_first_injections(self, n_skip: int = 1):
        """
        Excludes the first `n_skip` physical injections of every contiguous vial/sample block
        (ordered by injection 'row'), provided the block has more than `n_skip` injections.
        Essential for liquid water IRMS runs where early injections suffer from memory carryover.

        Args:
            n_skip: Number of initial injections to exclude per contiguous sample block.
        """
        if n_skip < 1:
            raise ValueError("n_skip must be >= 1.")

        all_sorted = self.replicates.sort_values("row")
        if all_sorted.empty:
            return

        # Identify contiguous physical blocks using canonical group names
        block_keys = all_sorted["sample_name"].apply(self._get_group_name)
        block_ids = (block_keys != block_keys.shift()).cumsum()
        rows_to_exclude = []
        for _, block in all_sorted.groupby(block_ids):
            if len(block) > n_skip:
                first_k = block.iloc[:n_skip]
                pending = first_k[~first_k["excluded"]]["row"].tolist()
                rows_to_exclude.extend(pending)

        if rows_to_exclude:
            self.exclude_rows(rows_to_exclude)

    def add_stage(self, stage: CorrectionStage) -> None:
        """Registers a pre-calibration CorrectionStage and recomputes working values with rollback on failure."""
        had_prev = stage.name in self.stages
        prev_stage = self.stages.get(stage.name)
        self.stages[stage.name] = stage
        try:
            self._recompute_working_values()
        except Exception:
            if had_prev and prev_stage is not None:
                self.stages[stage.name] = prev_stage
            else:
                self.stages.pop(stage.name, None)
                stage.clear_batch_state(self)
            self._recompute_working_values()
            raise

    def remove_stage(self, name: str) -> None:
        """Removes a registered CorrectionStage by name, clears its columns/state, and recomputes."""
        stage = self.stages.pop(name, None)
        if stage is not None:
            stage.clear_batch_state(self)
        self._recompute_working_values()

    def _recompute_working_values(self) -> None:
        """
        Executes all active pre-calibration corrections in the strict CF-IRMS order of operations:
            0. Reset working_value from raw target_column
            0b. Memory / Carryover Correction (order 10)
            1. Blank Correction (order 20)
            2. Linearity Correction (order 30)
            3. Drift Correction (order 40)
            4. Refresh diagnostics and invalidate calibration summary
        """
        self.replicates["working_value"] = self.replicates[self.config.target_column].copy()

        for stage_name, stage_cls in (
            ("memory", MemoryStage),
            ("blank", BlankStage),
            ("linearity", LinearityStage),
            ("drift", DriftStage),
        ):
            if stage_name not in self.stages:
                stage_cls.clear_batch_state(self)

        for stage in sorted(self.stages.values(), key=lambda s: s.order):
            stage.fit(self)
            stage.apply(self)
            stage.sync_batch_state(self)

        # Stage 4b: Recompute Elemental Composition if active
        if self.elemental_calibration_applied and self._elemental_params is not None:
            self._execute_elemental_stage(**self._elemental_params)

        # Invalidate calibration summary and refresh outlier diagnostics
        self.summary = None
        self.detect_outliers()

    # --- Standards Management ---

    def _warn_anchor_control_overlap(self):
        """Warns if any standard is registered as both an anchor and a QC control."""
        overlap = sorted(set(self.anchors.keys()) & set(self.controls.keys()))
        if overlap:
            warnings.warn(
                f"Standard(s) {overlap} registered as both Anchor and Control. "
                "Using calibration anchors as trueness controls causes circular QA/QC validation.",
                stacklevel=2,
            )

    def set_anchors(self, names: List[str | ReferenceMaterial]):
        """Registers the standards used to BUILD the calibration curve."""
        self.anchors = self._resolve_standards(names)
        self.summary = None
        self._warn_anchor_control_overlap()

    def set_controls(self, names: List[str | ReferenceMaterial]):
        """Registers standards used to CHECK accuracy (QC), not for fitting."""
        self.controls = self._resolve_standards(names)
        self.summary = None
        self._warn_anchor_control_overlap()

    def set_drift_monitors(self, names: List[str | ReferenceMaterial]):
        """Registers standards used to monitor analytical DRIFT."""
        self.drift_monitors = self._resolve_standards(names)
        self.summary = None

    def _resolve_standards(self, names: List[str | ReferenceMaterial]) -> Dict[str, ReferenceMaterial]:
        """Helper to look up standard objects from the registry or accept ReferenceMaterial instances."""
        active_scale = self.config.scale.strip() if self.config.scale else None
        resolved = {}
        for item in names:
            if isinstance(item, ReferenceMaterial):
                if active_scale and item.scale and not scales_compatible(item.scale, active_scale):
                    warnings.warn(
                        f"ReferenceMaterial '{item.name}' has scale '{item.scale}', which differs from active "
                        f"Batch scale '{active_scale}'. Verify scale traceability.",
                        stacklevel=3,
                    )
                resolved[item.name] = item
                continue
            std = get_standard(
                item,
                target_column=self.config.target_column,
                custom_standards=self.custom_standards,
                scale=active_scale,
            )
            if not std:
                any_scale_std = (
                    get_standard(
                        item,
                        target_column=self.config.target_column,
                        custom_standards=self.custom_standards,
                        scale=None,
                    )
                    if active_scale
                    else None
                )
                if any_scale_std is not None:
                    raise ValueError(
                        f"Standard '{item}' ({any_scale_std.name}) is defined on scale '{any_scale_std.scale}', "
                        f"which is incompatible with the active batch scale '{active_scale}'."
                    )
                raise ValueError(f"Standard '{item}' not found in library. Please define it manually.")
            resolved[std.name] = std
        return resolved

    def get_canonical_name(self, raw_name: str, registry: Dict[str, ReferenceMaterial]) -> Optional[str]:
        """
        Maps a potentially messy raw sample name to a canonical standard name
        if it matches any aliases in the provided registry.
        """
        for std in registry.values():
            if std.matches(raw_name):
                return std.name
        return None

    # --- Stage 0b: Memory / Carryover Correction ---

    def apply_memory_correction(self, coefficients: Optional[List[float]] = None, max_injections: int = 3) -> None:
        """
        Applies sample-to-sample memory (carryover) correction across contiguous vial blocks
        (Stage 0b of CF-IRMS pipeline, following Gröning 2011/2018 & van Geldern & Barth 2012).
        """
        self.add_stage(MemoryStage(coefficients=coefficients, max_injections=max_injections))

    # --- Stage 1: Blank Correction ---

    def find_preferred_area_column(self, df: pd.DataFrame) -> Optional[str]:
        """Finds the primary peak area column based on explicit config, amplitude suffix, or standard names."""
        possible_areas = []
        if getattr(self.config, "area_column", ""):
            possible_areas.append(self.config.area_column)
        if self.config.amplitude_column:
            suffix = self.config.amplitude_column.split("_")[-1]
            possible_areas.append(f"area_{suffix}")
        possible_areas.extend(["area_64", "area_44", "area_28", "area_2", "area_all"])

        for col in possible_areas:
            if col in df.columns:
                return col
        return None

    def _find_preferred_area_column(self, df: pd.DataFrame) -> Optional[str]:
        """Backward-compatible alias for find_preferred_area_column."""
        return self.find_preferred_area_column(df)

    def apply_blank_correction(self, blank_identifier: Optional[str] = None, area_column: Optional[str] = None) -> None:
        """
        Applies mass-balance blank correction to working values (Stage 1 of CF-IRMS pipeline).

        Formula:
            A_net = A_raw - A_blk
            d_corr = (A_raw * d_raw - A_blk * d_blk) / A_net

        Args:
            blank_identifier: Name (or partial alias) of the blank sample. If None,
                resolves from the active LabProfile (or falls back to deprecated 'bco cap').
            area_column: Specific area column to use. If None, auto-detected.
        """
        resolved_blank_id = blank_identifier
        if resolved_blank_id is None and self.profile is not None:
            resolved_blank_id = self.profile.get_blank_identifier(self.config)
        if resolved_blank_id is None:
            warnings.warn(
                "Calling apply_blank_correction() without 'blank_identifier' (or a LabProfile "
                "blank setting) is deprecated and falls back to 'bco cap' during v0.x; "
                "pass blank_identifier explicitly or configure a LabProfile.",
                DeprecationWarning,
                stacklevel=2,
            )
            resolved_blank_id = "bco cap"

        self.add_stage(BlankStage(blank_identifier=resolved_blank_id, area_column=area_column))

    def apply_indirect_blank_correction(
        self,
        standards: Sequence[str | ReferenceMaterial],
        area_column: Optional[str] = None,
    ) -> None:
        """
        Estimates and subtracts the analytical blank via varying-mass reference material
        measurements (Stage 1 of CF-IRMS pipeline, Ohlsson & Wallmark 1999).

        Args:
            standards: Sequence of >= 2 reference material names or ReferenceMaterial objects
                analyzed across varying peak areas.
            area_column: Specific area column to use. If None, auto-detected.
        """
        self.add_stage(IndirectBlankStage(standards=standards, area_column=area_column))

    # --- Stage 2: Linearity Analysis & Correction ---

    def detect_area_column(self, area_column: Optional[str] = None) -> str:
        """Detects the numeric peak area or amplitude column for linearity analysis."""
        if area_column and area_column in self.replicates.columns:
            return area_column

        preferred = self._find_preferred_area_column(self.replicates)
        if preferred:
            return preferred

        numeric_cols = self.replicates.select_dtypes(include=[np.number]).columns
        candidates = [
            col
            for col in numeric_cols
            if any(k in col.lower() for k in ["area", "ampl", "intensity", "signal"]) and col != "area_net"
        ]
        if candidates:
            area_candidates = [c for c in candidates if "area" in c.lower()]
            if area_candidates:
                return area_candidates[0]
            return candidates[0]

        raise ValueError("Could not auto-detect numeric peak area/amplitude column. Please specify 'area_column'.")

    def _detect_area_column(self, area_column: Optional[str] = None) -> str:
        """Backward-compatible alias for detect_area_column."""
        return self.detect_area_column(area_column)

    def match_substance_rows(self, valid_data: pd.DataFrame, substance_name: Optional[str]) -> pd.DataFrame:
        """Filters `valid_data` for rows matching `substance_name` via canonical or alias lookup."""
        if not substance_name:
            return valid_data

        combined_reg = {**self.anchors, **self.controls, **self.drift_monitors}
        sub_canonical = self.get_canonical_name(substance_name, combined_reg)
        std_obj: Optional[ReferenceMaterial]
        if sub_canonical:
            std_obj = combined_reg[sub_canonical]
        else:
            std_obj = get_standard(
                substance_name,
                target_column=self.config.target_column,
                custom_standards=self.custom_standards,
            )
            sub_canonical = std_obj.name if std_obj else substance_name

        mask = valid_data["sample_name"].str.strip().str.lower() == sub_canonical.strip().lower()
        if not mask.any() and std_obj:
            mask = valid_data["sample_name"].apply(std_obj.matches)
        if not mask.any():
            mask = valid_data["sample_name"].str.contains(substance_name, case=False, na=False, regex=False)
        return valid_data[mask]

    def check_linearity(  # pylint: disable=too-many-locals
        self,
        substance_name: Optional[str] = None,
        area_column: Optional[str] = None,
        use_working: bool = True,
        target_col_override: Optional[str] = None,
    ) -> pd.DataFrame:
        """
        Quantifies signal intensity / peak area dependence (linearity) using OLS regression.

        Calculates:
        - Slope (delta per area/amplitude unit)
        - Std_Err (1-sigma standard error of the slope)
        - CI_95 (95% Confidence Interval for slope)
        - p_value and R_squared

        Args:
            substance_name: Optional standard/sample name to evaluate. If None, evaluates all groups.
            area_column: Specific peak area or amplitude column name. Auto-detected if None.
            use_working: Whether to regress working_value (True) or raw target delta (False).
            target_col_override: Optional internal column name to regress against area.
        """
        if target_col_override and target_col_override in self.replicates.columns:
            col_to_use = target_col_override
        else:
            col_to_use = "working_value" if use_working else self.config.target_column

        area_col = self.detect_area_column(area_column)
        valid_data = self.replicates[~self.replicates["excluded"]].copy()
        filtered = self.match_substance_rows(valid_data, substance_name).copy()

        if filtered.empty:
            return pd.DataFrame(columns=["Slope", "Std_Err", "CI_95", "p_value", "R_squared", "n", "Mean_Area"])

        filtered["_group_name"] = filtered["sample_name"].apply(self._get_group_name)
        results = []
        for name, group in filtered.groupby("_group_name"):
            group_clean = group.dropna(subset=[area_col, col_to_use])
            if len(group_clean) < 3:
                continue

            x = group_clean[area_col]
            y = group_clean[col_to_use]

            if x.max() == x.min():
                continue

            slope, _, r_value, p_value, std_err = sp_stats.linregress(x, y)
            df_deg = len(x) - 2
            t_crit = sp_stats.t.ppf(0.975, df_deg)
            ci_95 = t_crit * std_err if not np.isnan(std_err) else 0.0

            results.append(
                {
                    "Substance": name,
                    "Slope": slope,
                    "Std_Err": float(std_err) if not np.isnan(std_err) else 0.0,
                    "CI_95": ci_95,
                    "p_value": p_value,
                    "R_squared": r_value**2,
                    "n": len(x),
                    "Mean_Area": x.mean(),
                }
            )

        if not results:
            return pd.DataFrame(columns=["Slope", "Std_Err", "CI_95", "p_value", "R_squared", "n", "Mean_Area"])

        return pd.DataFrame(results).set_index("Substance")

    def apply_linearity_correction(
        self,
        slope: Optional[float] = None,
        substance_name: Optional[str] = None,
        area_ref: Optional[float] = None,
        area_column: Optional[str] = None,
        slope_std_err: float = 0.0,
    ) -> None:
        """
        Applies mass/intensity linearity correction to working_value (Stage 2 of CF-IRMS pipeline).

        Formula:
            working_value = working_value - slope * (area - area_ref)
        """
        self.add_stage(
            LinearityStage(
                slope=slope,
                substance_name=substance_name,
                area_ref=area_ref,
                area_column=area_column,
                slope_std_err=slope_std_err,
            )
        )

    # --- Stage 3: Drift Analysis & Correction ---

    def get_pre_drift_column(self) -> str:
        """
        Returns the column representing the data state immediately prior to drift correction.
        """
        if self.drift_correction_applied and "pre_drift_working_value" in self.replicates.columns:
            return "pre_drift_working_value"
        if self.linearity_correction_applied and "d_linearity_corrected" in self.replicates.columns:
            return "d_linearity_corrected"
        if self.blank_correction_applied and "d_blank_corrected" in self.replicates.columns:
            return "d_blank_corrected"
        if self.memory_correction_applied and "d_memory_corrected" in self.replicates.columns:
            return "d_memory_corrected"
        return self.config.target_column

    def _get_pre_drift_column(self) -> str:
        """Backward-compatible alias for get_pre_drift_column."""
        return self.get_pre_drift_column()

    def check_drift(self, use_working: bool = False, target_col_override: Optional[str] = None) -> pd.DataFrame:
        """
        Calculates linear regression (Target vs Row) for all drift monitors.

        Returns a summary of slopes, standard errors, p-values, and 95% Confidence Intervals.
        """
        if not self.drift_monitors:
            raise ValueError("No drift monitors set. Use set_drift_monitors() first.")

        valid_data = self.replicates[~self.replicates["excluded"]].copy()

        valid_data["canonical_name"] = valid_data["sample_name"].apply(
            lambda x: self.get_canonical_name(x, self.drift_monitors)
        )
        drift_data = valid_data[valid_data["canonical_name"].notna()]

        if target_col_override and target_col_override in valid_data.columns:
            col_to_use = target_col_override
        elif use_working:
            col_to_use = "working_value"
        else:
            col_to_use = self._get_pre_drift_column()

        results = []
        for name, group in drift_data.groupby("canonical_name"):
            group_clean = group.dropna(subset=["row", col_to_use])
            if len(group_clean) < 3:
                continue

            x = group_clean["row"]
            y = group_clean[col_to_use]
            if x.max() == x.min():
                continue

            slope, _, r_value, p_value, std_err = sp_stats.linregress(x, y)

            df_deg = len(x) - 2
            t_crit = sp_stats.t.ppf(0.975, df_deg)
            std_err_val = float(std_err) if not np.isnan(std_err) else 0.0
            ci_95 = float(t_crit * std_err_val)

            results.append(
                {
                    "Standard": name,
                    "Slope": slope,
                    "Std_Err": std_err_val,
                    "CI_95": ci_95,
                    "p_value": p_value,
                    "R_squared": r_value**2,
                    "n": len(x),
                }
            )

        if not results:
            return pd.DataFrame(columns=["Slope", "Std_Err", "CI_95", "p_value", "R_squared", "n"])

        return pd.DataFrame(results).set_index("Standard")

    def plot_drift(self, ax=None, use_working: bool = False):
        """Plots target column vs row for all drift monitors with trendlines."""
        return plot_batch_drift(self, ax=ax, use_working=use_working)

    def apply_drift_correction(self, monitor_name: str, method: str = "linear") -> None:
        """
        Applies temporal drift correction to working values based on the specified
        monitor standard (Stage 3 of CF-IRMS pipeline).

        Args:
            monitor_name: Name or alias of the drift monitor standard.
            method: Drift model: "linear" (default), "bracketing", or "quadratic".
        """
        norm_method = method.strip().lower()
        if norm_method == "linear":
            self.add_stage(DriftStage(monitor_name=monitor_name))
        elif norm_method == "bracketing":
            self.add_stage(BracketingDriftStage(monitor_name=monitor_name))
        elif norm_method == "quadratic":
            self.add_stage(QuadraticDriftStage(monitor_name=monitor_name))
        else:
            raise ValueError(
                f"Unknown drift correction method '{method}'. Expected 'linear', 'bracketing', or 'quadratic'."
            )

    # --- Stage 4b: Elemental Mass Fraction (%C, %N) Calibration ---

    def calibrate_elemental_composition(
        self,
        standards: Optional[Dict[str, float]] = None,
        area_column: Optional[str] = None,
    ):
        """
        Calibrates elemental weight percent (%C, %N) using sample weights ('amount')
        and peak areas against reference standards with known mass fractions.

        Args:
            standards: Optional dictionary mapping standard name -> weight percent (e.g. {"ac benzoico": 68.85}).
                       If None, uses `mass_fraction` from registered anchors/controls or default standards.
            area_column: Optional area column name. Defaults to 'area_net' if blank-corrected,
                         else auto-detected area column.
        """
        self._elemental_params = {
            "standards": standards,
            "area_column": area_column,
        }
        self.elemental_calibration_applied = True
        self._execute_elemental_stage(standards=standards, area_column=area_column)
        if self.summary is not None:
            self._attach_elemental_to_summary()

    def _execute_elemental_stage(
        self,
        standards: Optional[Dict[str, float]] = None,
        area_column: Optional[str] = None,
    ):
        """Internal execution of elemental weight percent calibration."""
        self.elemental_info = execute_elemental_calibration(
            self,
            standards=standards,
            area_column=area_column,
            get_standard_fn=get_standard,
        )

    def _attach_elemental_to_summary(self):
        """Aggregates elemental weight percent into self.summary if elemental calibration is active."""
        attach_elemental_to_summary(self)

    # --- Stage 4: Calibration & Uncertainty Propagation ---

    def get_working_value_label(self) -> str:
        """Returns a descriptive y-axis label reflecting active pre-calibration corrections."""
        active = []
        if self.memory_correction_applied:
            active.append("Memory")
        if self.blank_correction_applied:
            active.append("Blank")
        if self.linearity_correction_applied:
            active.append("Linearity")
        if self.drift_correction_applied:
            active.append("Drift")
        if active:
            return f"Measured {self.config.target_column} ({'/'.join(active)}-Corrected)"
        return f"Measured {self.config.target_column} (Raw)"

    def _get_working_value_label(self) -> str:
        """Backward-compatible alias for get_working_value_label."""
        return self.get_working_value_label()

    def plot_calibration(self, ax=None):
        """Plots the calibration curve showing anchor replicates and fitted calibration line."""
        return plot_batch_calibration(self, ax=ax)

    def get_group_name(self, raw_name: str) -> str:
        """Maps raw sample names to canonical anchor/control/monitor names, or preserves unknown sample names."""
        for reg in (self.anchors, self.controls, self.drift_monitors):
            can_name = self.get_canonical_name(raw_name, reg)
            if can_name:
                return can_name
        return raw_name

    def _get_group_name(self, raw_name: str) -> str:
        """Backward-compatible alias for get_group_name."""
        return self.get_group_name(raw_name)

    def _filter_metadata_columns(self, meta_df: pd.DataFrame) -> List[str]:
        """Filters out metadata columns that collide with core analytical columns."""
        protected_exact = {
            "row",
            "excluded",
            "working_value",
            "sample_name",
            "peak_nr",
            "amount",
            "area_net",
            "mean",
            "sem",
            "count",
            "u_measurement",
            "combined_uncertainty",
            self.config.target_column,
            f"corrected_{self.config.target_column}",
        }
        protected_prefixes = ("d_", "pct_", "var_", "u_", "weight_pct_")
        skipped = [c for c in meta_df.columns if c in protected_exact or str(c).startswith(protected_prefixes)]
        if skipped:
            warnings.warn(
                f"Metadata column(s) {skipped} collide with core analytical columns and were skipped.",
                stacklevel=2,
            )
        return [c for c in meta_df.columns if c not in skipped]

    def join_metadata(self, metadata: pd.DataFrame | str, on: str = "sample_name"):
        """
        Joins external sample metadata (e.g., site info, coordinates, depth) to the Batch
        replicates and summary/report tables.

        Args:
            metadata: A pandas DataFrame or filepath (.csv, .xls, .xlsx) containing metadata.
            on: Column name in `metadata` matching sample identifiers (default 'sample_name').
                If `on` is not a column in `metadata`, the DataFrame index is used.
        """
        if isinstance(metadata, str):
            meta_df = pd.read_csv(metadata) if metadata.lower().endswith(".csv") else pd.read_excel(metadata)
        elif isinstance(metadata, pd.DataFrame):
            meta_df = metadata.copy()
        else:
            raise TypeError("Expected a pandas DataFrame or file path string for metadata.")

        if on in meta_df.columns:
            meta_df[on] = meta_df[on].astype(str).str.strip()
            meta_df = meta_df.drop_duplicates(subset=[on]).set_index(on)
        else:
            meta_df.index = meta_df.index.astype(str).str.strip()
            meta_df = meta_df[~meta_df.index.duplicated(keep="first")]

        # Clean up any previously attached metadata columns to avoid orphans on re-join
        old_cols = [c for c in self._metadata_cols if c in self.replicates.columns]
        if old_cols:
            self.replicates = self.replicates.drop(columns=old_cols)
        if self.summary is not None and self._metadata_cols:
            self.summary = self.summary.drop(columns=[c for c in self._metadata_cols if c in self.summary.columns])

        new_cols = self._filter_metadata_columns(meta_df)
        self.metadata = meta_df[new_cols].copy()
        self._metadata_cols = list(new_cols)

        group_series = self.replicates["sample_name"].apply(self._get_group_name)
        for col in self._metadata_cols:
            mapped_raw = self.replicates["sample_name"].map(self.metadata[col])
            self.replicates[col] = mapped_raw.fillna(group_series.map(self.metadata[col]))

        if self.summary is not None:
            self._attach_metadata_to_summary()

    def _attach_metadata_to_summary(self):
        """Attaches registered external metadata columns to self.summary."""
        if self.metadata is None or not self._metadata_cols or self.summary is None:
            return
        for col in self._metadata_cols:
            self.summary[col] = self.summary.index.map(self.metadata[col])

    def _compute_legacy_precalibration_uncertainties(
        self, summary_df: pd.DataFrame, summary_data: pd.DataFrame, anchor_rows: pd.DataFrame
    ) -> pd.DataFrame:
        """
        Fallback independent working-scale pre-calibration uncertainty calculation
        for custom strategies that do not expose predict_from_anchor_means().
        """
        groups = summary_data.groupby("group_name")
        u_blank_map: Dict[Any, float] = {}
        u_lin_map: Dict[Any, float] = {}
        u_drift_map: Dict[Any, float] = {}

        pre_blank_col = (
            "d_memory_corrected"
            if (self.memory_correction_applied and "d_memory_corrected" in summary_data.columns)
            else self.config.target_column
        )
        ordered_stages = [s for s in sorted(self.stages.values(), key=lambda st: st.order) if s.order > 10]

        for gname, grp in groups:
            cat_sq: Dict[str, float] = {"blank": 0.0, "linearity": 0.0, "drift": 0.0}
            for stage in ordered_stages:
                u_stage = stage.compute_legacy_uncertainty(grp, pre_blank_col, anchor_rows)
                if u_stage > 0:
                    cat = "blank" if stage.name == "blank" else ("linearity" if stage.name == "linearity" else "drift")
                    cat_sq[cat] += u_stage**2

            u_blank_map[gname] = float(np.sqrt(cat_sq["blank"]))
            u_lin_map[gname] = float(np.sqrt(cat_sq["linearity"]))
            u_drift_map[gname] = float(np.sqrt(cat_sq["drift"]))

        summary_df["u_blank"] = pd.Series(u_blank_map)
        summary_df["u_linearity"] = pd.Series(u_lin_map)
        summary_df["u_drift"] = pd.Series(u_drift_map)
        return summary_df

    def _compute_precalibration_uncertainties(
        self,
        summary_df: pd.DataFrame,
        summary_data: pd.DataFrame,
        anchor_rows: pd.DataFrame,
        strategy: CalibrationStrategy,
    ) -> pd.DataFrame:
        """
        Computes sample-level pre-calibration variances (var_blank, var_linearity, var_drift)
        on the calibrated scale by jointly perturbing shared pre-calibration parameters
        across BOTH anchor replicates and sample replicates in the end-to-end Kragten pipeline.
        """
        try:
            anchor_names, _, anchor_trues = strategy.get_anchor_arrays()
        except NotImplementedError:
            return self._compute_legacy_precalibration_uncertainties(summary_df, summary_data, anchor_rows)

        group_names_arr = summary_data["group_name"].to_numpy()
        summary_index = list(summary_df.index)

        pre_blank_col = (
            "d_memory_corrected"
            if (self.memory_correction_applied and "d_memory_corrected" in summary_data.columns)
            else self.config.target_column
        )
        base_vals = summary_data[pre_blank_col].to_numpy(dtype=float)

        ordered_stages = [s for s in sorted(self.stages.values(), key=lambda st: st.order) if s.order > 10]
        param_specs: List[PerturbationParam] = []
        for stage in ordered_stages:
            param_specs.extend(stage.get_perturbation_params(summary_data))

        base_params: Dict[str, float] = {p.name: p.value for p in param_specs}

        def eval_fn(params: Dict[str, float]) -> np.ndarray:
            vals = base_vals.copy()
            for stage in ordered_stages:
                vals = stage.apply_with_params(vals, summary_data, params)
            grouped = pd.Series(vals).groupby(group_names_arr).mean()
            samp_means = grouped.reindex(summary_index).to_numpy(dtype=float)
            anc_means = grouped.reindex(anchor_names).to_numpy(dtype=float)
            return strategy.predict_from_anchor_means(anc_means, anchor_trues, samp_means)

        n_summary = len(summary_df)
        category_vars: Dict[str, np.ndarray] = {
            "blank": np.zeros(n_summary, dtype=np.float64),
            "linearity": np.zeros(n_summary, dtype=np.float64),
            "drift": np.zeros(n_summary, dtype=np.float64),
        }
        self._stage_type_a_terms = []

        for stage in ordered_stages:
            stage_params = stage.get_perturbation_params(summary_data)
            active_params: List[PerturbationParam] = []
            sens_cols: List[np.ndarray] = []
            diffs_sq: List[np.ndarray] = []

            for param in stage_params:
                if param.uncertainty <= 0 or np.isnan(param.uncertainty):
                    continue
                step = min(param.uncertainty, param.max_step) if param.max_step is not None else param.uncertainty
                if step <= 0:
                    continue
                p_plus = dict(base_params)
                p_minus = dict(base_params)
                p_plus[param.name] = param.value + step
                p_minus[param.name] = param.value - step
                half_diff = (eval_fn(p_plus) - eval_fn(p_minus)) / 2.0
                if param.max_step is not None and step != param.uncertainty:
                    half_diff_scaled = half_diff * (param.uncertainty / step)
                else:
                    half_diff_scaled = half_diff
                active_params.append(param)
                sens_cols.append(np.nan_to_num(half_diff / step, nan=0.0))
                diffs_sq.append(np.nan_to_num(half_diff_scaled**2, nan=0.0))

            if not active_params:
                continue

            cov = stage.get_parameter_covariance([p.name for p in active_params])
            if cov is not None and cov.shape == (len(active_params), len(active_params)):
                sens_mat = np.column_stack(sens_cols)
                stage_var = np.maximum(np.einsum("ni,ij,nj->n", sens_mat, cov, sens_mat), 0.0)
                bucket = category_vars.setdefault(active_params[0].category, np.zeros(n_summary, dtype=np.float64))
                bucket += stage_var
                if np.isfinite(stage.dof) and stage.dof > 0:
                    self._stage_type_a_terms.append((stage_var, float(stage.dof)))
            else:
                for param, p_var in zip(active_params, diffs_sq, strict=True):
                    bucket = category_vars.setdefault(param.category, np.zeros(n_summary, dtype=np.float64))
                    bucket += p_var
                    p_dof = param.dof if np.isfinite(param.dof) else stage.dof
                    if np.isfinite(p_dof) and p_dof > 0:
                        self._stage_type_a_terms.append((p_var, float(p_dof)))

        summary_df["var_blank"] = category_vars["blank"]
        summary_df["var_linearity"] = category_vars["linearity"]
        summary_df["var_drift"] = category_vars["drift"]
        summary_df["u_blank"] = np.sqrt(category_vars["blank"])
        summary_df["u_linearity"] = np.sqrt(category_vars["linearity"])
        summary_df["u_drift"] = np.sqrt(category_vars["drift"])
        return summary_df

    def _compute_measurement_uncertainties(
        self, stats_df: pd.DataFrame, use_method_precision: bool
    ) -> tuple[pd.Series, pd.Series]:
        """Computes display SEM (with n=1 fallback) and floored measurement uncertainty."""
        prec = self.config.method_precision if self.config.method_precision > 0 else 0.10
        if use_method_precision:
            forced = prec / np.sqrt(stats_df["count"])
            return forced, forced
        sem_filled = stats_df["sem"].fillna(prec / np.sqrt(stats_df["count"]))
        if self.config.method_precision > 0:
            floor = self.config.method_precision / np.sqrt(stats_df["count"])
            return sem_filled, np.maximum(sem_filled, floor)
        return sem_filled, sem_filled

    def process(self, strategy: CalibrationStrategy, use_method_precision: bool = False):
        """
        The Main Pipeline:

        0. Ensure pre-calibration corrections (Memory -> Blank -> Linearity -> Drift) are up to date
        1. Run Diagnostics (Detect Outliers)
        2. Prepare Anchor Stats for fitting
        3. Fit Strategy (using Anchors from working_value)
        4. Correct Replicates (Row-by-Row)
        5. Aggregate to Summary (Sample-Level) & Compute Pre-Calibration Uncertainties
        6. Propagate Full Uncertainty & Variance Budget (Kragten)
        7. Attach Elemental Composition / Metadata (if active) & Refresh Diagnostics
        """
        self.strategy = strategy
        self.use_method_precision = use_method_precision

        self._recompute_working_values()

        if not self._alerts.empty:
            warnings.warn(
                f"Detected {len(self._alerts)} suspicious data points. Check the .alerts property for details.",
                stacklevel=2,
            )

        valid_data = self.replicates[~self.replicates["excluded"]].copy()

        valid_data["canonical_name"] = valid_data["sample_name"].apply(
            lambda x: self.get_canonical_name(x, self.anchors)
        )
        anchor_rows = valid_data[valid_data["canonical_name"].notna()]

        if anchor_rows.empty:
            raise ValueError("No rows matched the provided Anchor Standards.")

        anchor_stats = anchor_rows.groupby("canonical_name")["working_value"].agg(["mean", "sem", "count"])
        self._anchor_counts = {str(k): int(v) for k, v in anchor_stats["count"].items()}
        prec = self.config.method_precision if self.config.method_precision > 0 else 0.0
        self._anchor_dofs = {}
        for anc_name, row_stats in anchor_stats.iterrows():
            n_k = int(row_stats["count"])
            sem_raw = row_stats["sem"]
            is_emp = (
                (not use_method_precision)
                and n_k >= 2
                and pd.notna(sem_raw)
                and (prec <= 0.0 or float(sem_raw) >= (prec / np.sqrt(n_k)) - 1e-12)
            )
            self._anchor_dofs[str(anc_name)] = float(n_k - 1) if is_emp else float("inf")
        _, anchor_stats["sem"] = self._compute_measurement_uncertainties(anchor_stats, use_method_precision)

        strategy.fit(anchor_stats, self.anchors)

        target_col = self.config.target_column
        norm_col = f"corrected_{target_col}"
        if norm_col in self.replicates.columns:
            self.replicates = self.replicates.drop(columns=[norm_col])

        self.replicates = strategy.apply(self.replicates, "working_value")
        self.replicates = self.replicates.rename(columns={"corrected_working_value": norm_col})

        summary_data = self.replicates[~self.replicates["excluded"]].copy()
        summary_data = summary_data[~self._is_blank_mask(summary_data)].copy()
        summary_data["group_name"] = summary_data["sample_name"].apply(self._get_group_name)

        summary_df = summary_data.groupby("group_name")["working_value"].agg(["mean", "sem", "count"])
        summary_df["sem"], summary_df["u_measurement"] = self._compute_measurement_uncertainties(
            summary_df, use_method_precision
        )

        # Compute pre-calibration uncertainty terms (u_blank, u_linearity, u_drift)
        summary_df = self._compute_precalibration_uncertainties(summary_df, summary_data, anchor_rows, strategy)

        # Propagate full uncertainty & variance budget
        self.summary = strategy.propagate(summary_df, self.config.target_column)

        # Compute Welch-Satterthwaite effective degrees of freedom, coverage factor, & expanded U
        expanded_df = compute_batch_expanded_uncertainty(self)
        self.summary["eff_dof"] = expanded_df["eff_dof"]
        self.summary["coverage_factor"] = expanded_df["coverage_factor"]
        self.summary["expanded_uncertainty"] = expanded_df["expanded_uncertainty"]

        # If elemental calibration was configured, attach elemental % columns
        if self.elemental_calibration_applied and self._elemental_params is not None:
            self._attach_elemental_to_summary()

        # If external sample metadata was registered, attach metadata columns
        if self.metadata is not None:
            self._attach_metadata_to_summary()

        # Refresh Diagnostics (Now including Range & Extrapolation Checks on normalized data)
        self.detect_outliers()
        if not self._alerts.empty:
            warnings.warn(
                "Detected suspicious data points after processing. Check the .alerts property for details.",
                stacklevel=2,
            )

    # --- Reporting ---

    def get_report(self, round_decimals: Optional[int] = 2, include_expanded: bool = True) -> pd.DataFrame:
        """
        Returns the processed sample results table, optionally rounded to `round_decimals`.
        Pass `round_decimals=None` to preserve full floating-point precision, and
        `include_expanded=False` for the legacy v0.1.0 column set.
        """
        if self.summary is None:
            raise RuntimeError("Run .process() before requesting a report.")

        cols = [
            f"corrected_{self.config.target_column}",
            "combined_uncertainty",
        ]
        if include_expanded:
            for exp_col in ("expanded_uncertainty", "coverage_factor", "eff_dof"):
                if exp_col in self.summary.columns:
                    cols.append(exp_col)
        cols.append("count")
        if self.elemental_calibration_applied and self.elemental_info:
            pct_col = self.elemental_info["pct_column"]
            u_pct_col = f"u_{pct_col}"
            if pct_col in self.summary.columns:
                cols.extend([pct_col, u_pct_col])

        for mcol in self._metadata_cols:
            if mcol in self.summary.columns and mcol not in cols:
                cols.append(mcol)

        df_rep = self.summary[cols].copy()
        if round_decimals is not None:
            num_cols = df_rep.select_dtypes(include=[np.number]).columns
            df_rep[num_cols] = df_rep[num_cols].round(round_decimals)
        return df_rep

    @property
    def report(self) -> pd.DataFrame:
        """Returns the final client-ready table."""
        return self.get_report(round_decimals=2)

    def get_uncertainty_budget(self, round_decimals: Optional[int] = 2) -> pd.DataFrame:
        """
        Returns the detailed ISO 17025 uncertainty budget table showing the combined
        1-sigma uncertainty and the percentage variance contribution of each source:
        - pct_measurement (replicate repeatability / method precision)
        - pct_anchors (anchor measurement SEMs + certificate uncertainties)
        - pct_blank (mass-balance blank area & delta uncertainties)
        - pct_linearity (linearity slope uncertainty)
        - pct_drift (drift slope uncertainty)
        """
        if self.summary is None:
            raise RuntimeError("Run .process() before requesting the uncertainty budget.")

        budget_cols = [
            "combined_uncertainty",
            "pct_measurement",
            "pct_anchors",
            "pct_blank",
            "pct_linearity",
            "pct_drift",
        ]
        available = [c for c in budget_cols if c in self.summary.columns]
        budget_df = self.summary[available].copy()
        if round_decimals is not None:
            budget_df = budget_df.round(round_decimals)
        return budget_df

    @property
    def uncertainty_budget(self) -> pd.DataFrame:
        """
        Returns the detailed ISO 17025 uncertainty budget table rounded to 2 decimal places.
        """
        return self.get_uncertainty_budget(round_decimals=2)

    def get_qaqc(self, round_decimals: Optional[int] = 2) -> pd.DataFrame:
        """
        Returns trueness report for the Control standards, including the unsigned ISO Guide 33
        k=2 normalized error (En_Score) accounting for both measurement and certificate uncertainty:
            En_Score = |Bias| / (2 * sqrt(u_combined^2 + u_true^2))

        For signed ISO 13528 proficiency testing scores (z, z', zeta, E_n) with custom or
        Welch-Satterthwaite coverage factors, pass `get_qaqc(round_decimals=None)` to `evaluate_pt_table()`.
        """
        if self.summary is None:
            raise RuntimeError("Run .process() before requesting QAQC.")

        qc_rows = []
        target_col = f"corrected_{self.config.target_column}"
        for sample_name in self.summary.index:
            canonical_name = self.get_canonical_name(sample_name, self.controls)
            if canonical_name:
                std_obj = self.controls[canonical_name]
                row = self.summary.loc[sample_name].copy()
                row["True_Value"] = std_obj.d_true
                row["u_True"] = std_obj.u_true
                bias_val = float(row[target_col] - std_obj.d_true)
                row["Bias"] = bias_val
                u_bias = float(np.sqrt(row["combined_uncertainty"] ** 2 + std_obj.u_true**2))
                if pd.isna(bias_val) or pd.isna(u_bias):
                    en_score = float("nan")
                    within_unc = False
                elif u_bias > 0:
                    en_score = abs(bias_val) / (2.0 * u_bias)
                    within_unc = bool(en_score <= 1.0)
                elif bias_val == 0.0:
                    en_score = 0.0
                    within_unc = True
                else:
                    en_score = float("inf")
                    within_unc = False
                row["En_Score"] = en_score
                row["Within_Unc"] = within_unc
                qc_rows.append(row)

        if not qc_rows:
            return pd.DataFrame()

        df_qc = pd.DataFrame(qc_rows)[
            [
                "True_Value",
                "u_True",
                target_col,
                "combined_uncertainty",
                "Bias",
                "En_Score",
                "Within_Unc",
            ]
        ]
        df_qc.index.name = "group_name"
        if round_decimals is not None:
            num_cols = [
                "True_Value",
                "u_True",
                target_col,
                "combined_uncertainty",
                "Bias",
                "En_Score",
            ]
            df_qc[num_cols] = df_qc[num_cols].round(round_decimals)
        return df_qc

    @property
    def qaqc(self) -> pd.DataFrame:
        """
        Returns trueness report for the Control standards rounded to 2 decimal places.
        """
        return self.get_qaqc(round_decimals=2)

    def save_report(
        self,
        filepath: str,
        round_decimals: Optional[int] = None,
        homogeneity_result: Optional[Any] = None,
        pt_scores: Optional[pd.DataFrame] = None,
    ):
        """
        Exports Results, QAQC, Uncertainty_Budget, Alerts, Replicates, Parameters,
        and optional Homogeneity / PT_Scores tables to an Excel workbook
        (preserving full floating-point precision by default).
        """
        export_batch_to_excel(
            self,
            filepath,
            round_decimals=round_decimals,
            homogeneity_result=homogeneity_result,
            pt_scores=pt_scores,
        )

    def save_html_report(
        self,
        filepath: str,
        offline: bool = False,
        lab_name: Optional[str] = None,
        logo_path: Optional[str] = None,
        notes: Optional[str] = None,
        mc_result: Optional[pd.DataFrame] = None,
        homogeneity_result: Optional[Any] = None,
        pt_scores: Optional[pd.DataFrame] = None,
    ):
        """
        Exports the results, diagnostics, and interactive plots to a standalone HTML file.
        """
        resolved_lab_name = lab_name if lab_name is not None else (self.profile.name if self.profile else None)
        resolved_logo_path = logo_path if logo_path is not None else (self.profile.logo_path if self.profile else None)
        generate_html_report(
            self,
            filepath,
            offline=offline,
            lab_name=resolved_lab_name,
            logo_path=resolved_logo_path,
            notes=notes,
            mc_result=mc_result,
            homogeneity_result=homogeneity_result,
            pt_scores=pt_scores,
        )
