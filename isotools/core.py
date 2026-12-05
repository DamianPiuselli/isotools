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
from typing import Callable, Dict, List, Optional

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from .config import SystemConfig
from .diagnostics import detect_batch_outliers
from .elemental import attach_elemental_to_summary, execute_elemental_calibration
from .models import ReferenceMaterial
from .plotting import plot_batch_calibration, plot_batch_drift
from .profiles import LabProfile
from .readers import BaseReader, CsvReader, DataFrameReader, IsodatReader
from .reporting.excel import export_batch_to_excel
from .reporting.html import generate_html_report
from .standards import get_standard
from .strategies.abstract import CalibrationStrategy
from .utils.kragten import propagate_kragten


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
            self.replicates = active_reader.read(filepath)
        elif reader is None:
            self.replicates = active_reader.read(filepath, sheet_name=sheet_name)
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

        # Stage 0b: Memory (carryover) correction state
        self.memory_correction_applied: bool = False
        self.memory_coefficients: Optional[List[float]] = None
        self.memory_info: Optional[Dict] = None
        self._memory_params: Optional[Dict] = None

        # Stage 1: Blank correction state
        self.blank_correction_applied: bool = False
        self.blank_info: Optional[Dict] = None
        self._blank_params: Optional[Dict] = None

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
        self.linearity_info: Optional[Dict] = None
        self._linearity_params: Optional[Dict] = None

        # Stage 3: Drift correction state
        self.drift_correction_applied: bool = False
        self.drift_monitor_used: Optional[str] = None
        self.drift_slope: Optional[float] = None
        self.drift_std_err: Optional[float] = None
        self.drift_ci95: Optional[float] = None
        self.drift_p_value: Optional[float] = None
        self.drift_r2: Optional[float] = None
        self.drift_info: Optional[Dict] = None
        self._drift_params: Optional[Dict] = None

        # Stage 4b: Elemental composition calibration state
        self.elemental_calibration_applied: bool = False
        self.elemental_info: Optional[Dict] = None
        self._elemental_params: Optional[Dict] = None

        # External sample metadata state
        self.metadata: Optional[pd.DataFrame] = None
        self._metadata_cols: List[str] = []

        # Processing & diagnostics state
        self.use_method_precision: bool = False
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
        if not self.blank_correction_applied or not self._blank_params or "sample_name" not in df.columns:
            return pd.Series(False, index=df.index)
        blank_id = str(self._blank_params.get("blank_identifier", "")).strip().lower()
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

    def _apply_stage_safely(self, flag_attr: str, params_attr: str, apply_fn: Callable[[], None]):
        """Applies a pre-calibration stage with automatic state rollback on failure."""
        prev_applied = getattr(self, flag_attr)
        prev_params = getattr(self, params_attr)
        apply_fn()
        try:
            self._recompute_working_values()
        except Exception:
            setattr(self, flag_attr, prev_applied)
            setattr(self, params_attr, prev_params)
            self._recompute_working_values()
            raise

    def _clear_inactive_stage_columns(self):
        """Removes stale intermediate columns for any inactive pre-calibration stages."""
        drop_cols = []
        if not self.memory_correction_applied:
            drop_cols.append("d_memory_corrected")
            self.memory_coefficients = None
            self.memory_info = None
        if not self.blank_correction_applied:
            drop_cols.extend(["area_net", "d_blank_corrected"])
            self.blank_info = None
        if not self.linearity_correction_applied:
            drop_cols.extend(["pre_linearity_working_value", "d_linearity_corrected"])
            self.linearity_slope = None
            self.linearity_std_err = None
            self.linearity_ci95 = None
            self.linearity_p_value = None
            self.linearity_r2 = None
            self.linearity_substance_used = None
            self.linearity_area_ref = None
            self.linearity_is_direct = False
            self.linearity_source = None
            self.linearity_info = None
        if not self.drift_correction_applied:
            drop_cols.extend(["pre_drift_working_value", "d_drift_corrected"])
            self.drift_monitor_used = None
            self.drift_slope = None
            self.drift_std_err = None
            self.drift_ci95 = None
            self.drift_p_value = None
            self.drift_r2 = None
            self.drift_info = None

        existing_drop = [c for c in drop_cols if c in self.replicates.columns]
        if existing_drop:
            self.replicates = self.replicates.drop(columns=existing_drop)

    def _recompute_working_values(self):
        """
        Executes all active pre-calibration corrections in the strict CF-IRMS order of operations:
            0. Reset working_value from raw target_column
            0b. Memory / Carryover Correction (Liquid Water)
            1. Blank Correction (Mass Balance)
            2. Linearity Correction (Peak Size / Signal Intensity)
            3. Drift Correction (Temporal / Sequence Position)
            4. Refresh diagnostics and invalidate calibration summary
        """
        self.replicates["working_value"] = self.replicates[self.config.target_column].copy()
        self._clear_inactive_stage_columns()

        # 0b. Stage 0b: Sample-to-Sample Memory Correction
        if self.memory_correction_applied and isinstance(self._memory_params, dict):
            self._execute_memory_stage(**self._memory_params)

        # 1. Stage 1: Mass-Balance Blank Correction
        if self.blank_correction_applied and isinstance(self._blank_params, dict):
            self._execute_blank_stage(**self._blank_params)

        # 2. Stage 2: Signal Intensity / Peak Area Linearity Correction
        if self.linearity_correction_applied and isinstance(self._linearity_params, dict):
            self._execute_linearity_stage(**self._linearity_params)

        # 3. Stage 3: Temporal Sequence Drift Correction
        if self.drift_correction_applied and isinstance(self._drift_params, dict):
            self._execute_drift_stage(**self._drift_params)

        # 3b. Stage 4b: Recompute Elemental Composition if active
        if self.elemental_calibration_applied and self._elemental_params is not None:
            self._execute_elemental_stage(**self._elemental_params)

        # 4. Invalidate calibration summary and refresh outlier diagnostics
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
        self._warn_anchor_control_overlap()

    def set_controls(self, names: List[str | ReferenceMaterial]):
        """Registers standards used to CHECK accuracy (QC), not for fitting."""
        self.controls = self._resolve_standards(names)
        self._warn_anchor_control_overlap()

    def set_drift_monitors(self, names: List[str | ReferenceMaterial]):
        """Registers standards used to monitor analytical DRIFT."""
        self.drift_monitors = self._resolve_standards(names)

    def _resolve_standards(self, names: List[str | ReferenceMaterial]) -> Dict[str, ReferenceMaterial]:
        """Helper to look up standard objects from the registry or accept ReferenceMaterial instances."""
        resolved = {}
        for item in names:
            if isinstance(item, ReferenceMaterial):
                resolved[item.name] = item
                continue
            std = get_standard(
                item,
                target_column=self.config.target_column,
                custom_standards=self.custom_standards,
            )
            if not std:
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

    def apply_memory_correction(self, coefficients: Optional[List[float]] = None, max_injections: int = 3):
        """
        Applies sample-to-sample memory (carryover) correction across contiguous vial blocks
        (Stage 0b of CF-IRMS pipeline, following Gröning 2011/2018 & van Geldern & Barth 2012).

        Formula for injection j (0-indexed within new vial block i) following vial block i-1:
            d_corr = d_meas + (m_j / (1 - m_j)) * (d_meas - d_prev_vial_final)

        Args:
            coefficients: List of memory fractions [m_1, m_2, ...] for the 1st, 2nd, ...
                injections of each new vial block. If None, automatically estimated from
                transitions between consecutive blocks with large isotopic step changes.
            max_injections: Number of initial injections per block to estimate when
                coefficients is None (default 3).
        """
        if coefficients is not None:
            for c in coefficients:
                c_val = float(c)
                if not 0.0 <= c_val < 1.0:
                    raise ValueError(f"Memory coefficients must satisfy 0.0 <= m_j < 1.0 (got {c}).")

        def _enable_memory():
            self._memory_params = {
                "coefficients": coefficients,
                "max_injections": max_injections,
            }
            self.memory_correction_applied = True

        self._apply_stage_safely("memory_correction_applied", "_memory_params", _enable_memory)

    def _estimate_memory_coefficients(self, all_sorted: pd.DataFrame, max_injections: int = 3) -> List[float]:
        """
        Estimates memory coefficients [m_1, m_2, ...] from contiguous vial transitions
        where the step change |d_curr_final - d_prev_final| is significant
        and the block has at least max_injections + 1 replicates.
        """
        block_keys = all_sorted["sample_name"].apply(self._get_group_name)
        block_ids = (block_keys != block_keys.shift()).cumsum()
        blocks = [group for _, group in all_sorted.groupby(block_ids)]
        min_step = max(5.0, 15.0 * self.config.method_precision)

        coeff_samples: List[List[float]] = [[] for _ in range(max_injections)]
        for idx in range(1, len(blocks)):
            prev_blk = blocks[idx - 1]
            curr_blk = blocks[idx]
            if len(curr_blk) <= max_injections:
                continue

            prev_valid = prev_blk[~prev_blk["excluded"]]
            curr_valid = curr_blk[~curr_blk["excluded"]]
            if prev_valid.empty or curr_valid.empty:
                continue

            # Asymptotic true/final value of previous and current blocks (mean of last 2 valid injections)
            prev_final = float(prev_valid["working_value"].iloc[-2:].mean())
            curr_final = float(curr_valid["working_value"].iloc[-2:].mean())
            step = curr_final - prev_final
            if abs(step) < min_step:
                continue

            for j in range(max_injections):
                if bool(curr_blk["excluded"].iloc[j]):
                    continue
                meas_j = float(curr_blk["working_value"].iloc[j])
                # m_j = (curr_final - meas_j) / (curr_final - prev_final)
                m_j = (curr_final - meas_j) / step
                if 0.0 <= m_j < 0.8:
                    coeff_samples[j].append(m_j)

        estimated = []
        for j in range(max_injections):
            if coeff_samples[j]:
                estimated.append(round(float(np.median(coeff_samples[j])), 4))
            else:
                estimated.append(0.0)
        return estimated

    def _execute_memory_stage(self, coefficients: Optional[List[float]] = None, max_injections: int = 3):
        """Internal execution of Stage 0b (Memory Correction) on raw working_value."""
        if self.replicates.empty:
            return

        all_sorted = self.replicates.sort_values("row").copy()

        is_auto = coefficients is None
        if is_auto:
            coeffs = self._estimate_memory_coefficients(all_sorted, max_injections)
        else:
            coeffs = [float(c) for c in coefficients]

        block_keys = all_sorted["sample_name"].apply(self._get_group_name)
        block_ids = (block_keys != block_keys.shift()).cumsum()
        blocks = list(all_sorted.groupby(block_ids))

        d_mem_series = self.replicates["working_value"].copy()
        prev_final: Optional[float] = None

        for _, grp in blocks:
            if prev_final is not None:
                for j, (row_idx, row_data) in enumerate(grp.iterrows()):
                    if j < len(coeffs) and 0.0 < coeffs[j] < 1.0:
                        m_j = coeffs[j]
                        d_meas = float(row_data["working_value"])
                        d_corr = d_meas + (m_j / (1.0 - m_j)) * (d_meas - prev_final)
                        d_mem_series.loc[row_idx] = d_corr

            # Asymptotic final value of this block (mean of trailing corrected valid replicates)
            valid_grp = grp[~grp["excluded"]]
            ref_grp = valid_grp if not valid_grp.empty else grp
            tail_count = min(2, len(ref_grp))
            prev_final = float(d_mem_series.loc[ref_grp.index].iloc[-tail_count:].mean())

        self.replicates["d_memory_corrected"] = d_mem_series
        self.replicates["working_value"] = d_mem_series
        self.memory_coefficients = coeffs
        self.memory_info = {
            "coefficients": coeffs,
            "source": "Auto-Estimated from Sequence Step Transitions" if is_auto else "Manual Coefficients",
        }

    # --- Stage 1: Blank Correction ---

    def find_preferred_area_column(self, df: pd.DataFrame) -> Optional[str]:
        """Finds the primary peak area column based on config amplitude suffix or standard names."""
        possible_areas = []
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

    def apply_blank_correction(self, blank_identifier: Optional[str] = None, area_column: Optional[str] = None):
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
            resolved_blank_id = self.profile.get_blank_identifier(self.config.target_column)
        if resolved_blank_id is None:
            warnings.warn(
                "Calling apply_blank_correction() without 'blank_identifier' (or a LabProfile "
                "blank setting) is deprecated and falls back to 'bco cap' during v0.x; "
                "pass blank_identifier explicitly or configure a LabProfile.",
                DeprecationWarning,
                stacklevel=2,
            )
            resolved_blank_id = "bco cap"

        def _enable_blank():
            self._blank_params = {
                "blank_identifier": resolved_blank_id,
                "area_column": area_column,
            }
            self.blank_correction_applied = True

        self._apply_stage_safely("blank_correction_applied", "_blank_params", _enable_blank)

    def _execute_blank_stage(self, blank_identifier: str = "bco cap", area_column: Optional[str] = None):
        """Internal execution of Stage 1 (Blank Correction)."""
        valid = self.replicates[~self.replicates["excluded"]].copy()

        blank_mask = valid["sample_name"].str.strip().str.lower() == blank_identifier.strip().lower()
        blank_rows = valid[blank_mask]

        if blank_rows.empty:
            self.blank_correction_applied = False
            self._blank_params = None
            raise ValueError(f"No valid rows matching blank identifier '{blank_identifier}' found.")

        if area_column is None:
            area_column = self._find_preferred_area_column(self.replicates)

        if not area_column or area_column not in self.replicates.columns:
            self.blank_correction_applied = False
            self._blank_params = None
            raise KeyError("Could not auto-detect a valid 'area' column for blank correction.")

        n_blk = len(blank_rows)
        a_blk = float(blank_rows[area_column].mean())
        a_blk_std = float(blank_rows[area_column].std()) if n_blk > 1 else 0.0
        a_blk_sem = a_blk_std / np.sqrt(n_blk) if n_blk > 1 else 0.0

        d_blk = float(blank_rows["working_value"].mean())
        d_blk_std = float(blank_rows["working_value"].std()) if n_blk > 1 else 0.0
        d_blk_sem = d_blk_std / np.sqrt(n_blk) if n_blk > 1 else 0.0

        a_raw = self.replicates[area_column]
        d_raw = self.replicates["working_value"]

        a_net = a_raw - a_blk
        full_blank_mask = self._is_blank_mask(self.replicates)

        invalid_mask = (~full_blank_mask) & (~self.replicates["excluded"]) & a_net.notna() & (a_net <= 0)
        if invalid_mask.any():
            bad_rows = self.replicates.loc[invalid_mask, "row"].tolist() if "row" in self.replicates.columns else []
            warnings.warn(
                f"Blank subtraction yielded non-positive net peak area (area_net <= 0) "
                f"for row(s) {bad_rows}. Resulting blank-corrected delta set to NaN.",
                stacklevel=2,
            )

        valid_div = (~full_blank_mask) & a_net.notna() & (a_net > 0)
        d_corr_arr = np.full(len(self.replicates), np.nan, dtype=float)
        d_corr_arr[full_blank_mask.values] = d_raw.values[full_blank_mask.values]
        valid_idx = valid_div.values
        d_corr_arr[valid_idx] = (a_raw.values[valid_idx] * d_raw.values[valid_idx] - a_blk * d_blk) / a_net.values[
            valid_idx
        ]
        d_corr = pd.Series(d_corr_arr, index=self.replicates.index)

        self.replicates["area_net"] = a_net
        self.replicates["d_blank_corrected"] = d_corr
        self.replicates["working_value"] = d_corr

        self.blank_info = {
            "identifier": blank_identifier,
            "area_column": area_column,
            "mean_area": a_blk,
            "std_area": a_blk_std,
            "sem_area": float(a_blk_sem),
            "mean_delta": d_blk,
            "std_delta": d_blk_std,
            "sem_delta": float(d_blk_sem),
            "n": n_blk,
        }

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
    ):
        """
        Applies mass/intensity linearity correction to working_value (Stage 2 of CF-IRMS pipeline).

        Formula:
            working_value = working_value - slope * (area - area_ref)
        """
        if slope is None and not substance_name:
            raise ValueError("Must provide either a direct 'slope' or a 'substance_name' to infer slope.")
        if slope_std_err < 0:
            raise ValueError("slope_std_err cannot be negative.")

        def _enable_linearity():
            self._linearity_params = {
                "slope": slope,
                "substance_name": substance_name,
                "area_ref": area_ref,
                "area_column": area_column,
                "slope_std_err": float(slope_std_err),
            }
            self.linearity_correction_applied = True

        self._apply_stage_safely("linearity_correction_applied", "_linearity_params", _enable_linearity)

    def _execute_linearity_stage(
        self,
        slope: Optional[float] = None,
        substance_name: Optional[str] = None,
        area_ref: Optional[float] = None,
        area_column: Optional[str] = None,
        slope_std_err: float = 0.0,
    ):
        """Internal execution of Stage 2 (Linearity Correction) on post-blank working_value."""
        area_col = self.detect_area_column(area_column)

        self.replicates["pre_linearity_working_value"] = self.replicates["working_value"].copy()

        std_err = float(slope_std_err)
        ci_95 = None
        p_val = None
        r2 = None

        is_direct = slope is not None
        source_str = "Direct Input (Transferred Slope)" if is_direct else "Inferred from Run Replicates"

        if slope is None:
            stats = self.check_linearity(
                substance_name=substance_name,
                area_column=area_col,
                target_col_override="pre_linearity_working_value",
            )
            if stats.empty:
                raise ValueError(
                    f"Could not calculate linearity slope for substance '{substance_name}'. Insufficient data."
                )
            if len(stats) > 1:
                warnings.warn(
                    f"Multiple substances {list(stats.index)} matched '{substance_name}' "
                    f"for linearity regression; using '{stats.index[0]}'.",
                    stacklevel=2,
                )
            matched_name = stats.index[0]
            slope = float(stats.loc[matched_name, "Slope"])
            std_err = float(stats.loc[matched_name, "Std_Err"])
            ci_95 = float(stats.loc[matched_name, "CI_95"])
            p_val = float(stats.loc[matched_name, "p_value"])
            r2 = float(stats.loc[matched_name, "R_squared"])

        valid_mask = ~self.replicates["excluded"]
        non_blank_valid = valid_mask & ~self._is_blank_mask(self.replicates)
        if area_ref is None:
            ref_mask = non_blank_valid if non_blank_valid.any() else valid_mask
            area_ref = float(self.replicates.loc[ref_mask, area_col].median())

        d_lin = self.replicates["pre_linearity_working_value"] - slope * (self.replicates[area_col] - area_ref)
        self.replicates["d_linearity_corrected"] = d_lin
        self.replicates["working_value"] = d_lin

        self.linearity_slope = slope
        self.linearity_std_err = std_err
        self.linearity_ci95 = ci_95
        self.linearity_p_value = p_val
        self.linearity_r2 = r2
        self.linearity_substance_used = substance_name or "Manual Input"
        self.linearity_area_ref = area_ref
        self.linearity_is_direct = is_direct
        self.linearity_source = source_str
        self.linearity_info = {
            "slope": slope,
            "std_err": std_err,
            "ci_95": ci_95,
            "p_value": p_val,
            "r_squared": r2,
            "substance": substance_name or "Manual Input",
            "area_ref": area_ref,
            "area_column": area_col,
            "is_direct": is_direct,
            "source": source_str,
        }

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

    def apply_drift_correction(self, monitor_name: str):
        """
        Applies a linear drift correction to the working data based on the specified
        monitor standard (Stage 3 of CF-IRMS pipeline).

        Args:
            monitor_name: Name or alias of the drift monitor standard.
        """

        def _enable_drift():
            self._drift_params = {"monitor_name": monitor_name}
            self.drift_correction_applied = True

        self._apply_stage_safely("drift_correction_applied", "_drift_params", _enable_drift)

    def _execute_drift_stage(self, monitor_name: str):
        """Internal execution of Stage 3 (Linear Drift Correction) on post-blank/post-linearity working_value."""
        self.replicates["pre_drift_working_value"] = self.replicates["working_value"].copy()

        drift_stats = self.check_drift(use_working=False, target_col_override="pre_drift_working_value")

        resolved_monitor = monitor_name
        if resolved_monitor not in drift_stats.index:
            resolved_monitor = self.get_canonical_name(monitor_name, self.drift_monitors)
            if not resolved_monitor or resolved_monitor not in drift_stats.index:
                raise ValueError(
                    f"Monitor standard '{monitor_name}' not found or has insufficient data for drift analysis."
                )

        slope = float(drift_stats.loc[resolved_monitor, "Slope"])
        std_err = float(drift_stats.loc[resolved_monitor, "Std_Err"])
        ci_95 = float(drift_stats.loc[resolved_monitor, "CI_95"])
        p_val = float(drift_stats.loc[resolved_monitor, "p_value"])
        r2 = float(drift_stats.loc[resolved_monitor, "R_squared"])

        d_drift = self.replicates["pre_drift_working_value"] - (slope * self.replicates["row"])

        self.replicates["d_drift_corrected"] = d_drift
        self.replicates["working_value"] = d_drift

        self.drift_monitor_used = resolved_monitor
        self.drift_slope = slope
        self.drift_std_err = std_err
        self.drift_ci95 = ci_95
        self.drift_p_value = p_val
        self.drift_r2 = r2
        self.drift_info = {
            "monitor": resolved_monitor,
            "slope": slope,
            "std_err": std_err,
            "ci_95": ci_95,
            "p_value": p_val,
            "r_squared": r2,
        }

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
        self, summary_data: pd.DataFrame, anchor_rows: pd.DataFrame
    ) -> pd.DataFrame:
        """
        Fallback independent working-scale pre-calibration uncertainty calculation
        for custom strategies that do not expose predict_from_anchor_means().
        """
        groups = summary_data.groupby("group_name")
        u_blank_map = {}
        u_lin_map = {}
        u_drift_map = {}

        mean_anchor_row = float(anchor_rows["row"].mean()) if not anchor_rows.empty else 0.0

        pre_blank_col = (
            "d_memory_corrected"
            if (self.memory_correction_applied and "d_memory_corrected" in summary_data.columns)
            else self.config.target_column
        )

        for gname, grp in groups:
            u_b = 0.0
            if self.blank_correction_applied and self.blank_info:
                area_col = self.blank_info["area_column"]
                a_blk = self.blank_info["mean_area"]
                u_a_blk = self.blank_info.get("sem_area", 0.0)
                d_blk = self.blank_info["mean_delta"]
                u_d_blk = self.blank_info.get("sem_delta", 0.0)

                if area_col in grp.columns and (u_a_blk > 0 or u_d_blk > 0):
                    a_raw_mean = float(grp[area_col].mean())
                    d_raw_mean = float(grp[pre_blank_col].mean())
                    if a_raw_mean > a_blk:

                        def blank_model(args, a_s=a_raw_mean, d_s=d_raw_mean):
                            ab, db = args
                            return (a_s * d_s - ab * db) / (a_s - ab)

                        _, u_b = propagate_kragten(blank_model, [a_blk, d_blk], [u_a_blk, u_d_blk])
            u_blank_map[gname] = float(u_b)

            u_l = 0.0
            if self.linearity_correction_applied and self.linearity_std_err and self.linearity_info:
                area_col = self.linearity_info["area_column"]
                area_ref = self.linearity_area_ref or 0.0
                if area_col in grp.columns:
                    a_samp = float(grp[area_col].mean())
                    u_l = abs(a_samp - area_ref) * float(self.linearity_std_err)
            u_lin_map[gname] = float(u_l)

            u_d = 0.0
            if self.drift_correction_applied and self.drift_std_err and "row" in grp.columns:
                r_samp = float(grp["row"].mean())
                u_d = abs(r_samp - mean_anchor_row) * float(self.drift_std_err)
            u_drift_map[gname] = float(u_d)

        self.summary["u_blank"] = pd.Series(u_blank_map)
        self.summary["u_linearity"] = pd.Series(u_lin_map)
        self.summary["u_drift"] = pd.Series(u_drift_map)
        return self.summary

    def _build_joint_precal_context(
        self, summary_data: pd.DataFrame, anchor_names: List[str], anchor_trues: np.ndarray
    ) -> tuple[
        Callable[[float, float, float, float], np.ndarray],
        Optional[np.ndarray],
        Optional[np.ndarray],
        Optional[np.ndarray],
    ]:
        """Builds a vectorized end-to-end prediction function for joint Kragten perturbation."""
        group_names_arr = summary_data["group_name"].values
        summary_index = list(self.summary.index)

        pre_blank_col = (
            "d_memory_corrected"
            if (self.memory_correction_applied and "d_memory_corrected" in summary_data.columns)
            else self.config.target_column
        )
        base_vals = summary_data[pre_blank_col].values.astype(float)

        has_blank = bool(self.blank_correction_applied and self.blank_info)
        a_raw_blk = None
        if has_blank:
            blank_area_col = self.blank_info["area_column"]
            if blank_area_col in summary_data.columns:
                a_raw_blk = summary_data[blank_area_col].values.astype(float)

        a_lin_arr = None
        area_ref_val = 0.0
        if self.linearity_correction_applied and self.linearity_info:
            lin_area_col = self.linearity_info["area_column"]
            if lin_area_col in summary_data.columns:
                a_lin_arr = summary_data[lin_area_col].values.astype(float)
            area_ref_val = float(self.linearity_area_ref or 0.0)

        row_arr = summary_data["row"].values.astype(float) if "row" in summary_data.columns else None

        def eval_predictions(a_blk_val: float, d_blk_val: float, m_lin_val: float, m_drift_val: float) -> np.ndarray:
            vals = base_vals.copy()
            if has_blank and a_raw_blk is not None:
                a_net_arr = a_raw_blk - a_blk_val
                valid_div = (~np.isnan(a_net_arr)) & (a_net_arr > 0)
                new_vals = np.full_like(vals, np.nan)
                new_vals[valid_div] = (a_raw_blk[valid_div] * vals[valid_div] - a_blk_val * d_blk_val) / a_net_arr[
                    valid_div
                ]
                vals = new_vals
            if self.linearity_correction_applied and a_lin_arr is not None:
                vals = vals - m_lin_val * (a_lin_arr - area_ref_val)
            if self.drift_correction_applied and row_arr is not None:
                vals = vals - m_drift_val * row_arr

            grouped = pd.Series(vals).groupby(group_names_arr).mean()
            samp_means = grouped.reindex(summary_index).values.astype(float)
            anc_means = grouped.reindex(anchor_names).values.astype(float)
            return self.strategy.predict_from_anchor_means(anc_means, anchor_trues, samp_means)

        return eval_predictions, a_raw_blk, a_lin_arr, row_arr

    def _compute_precalibration_uncertainties(
        self, summary_data: pd.DataFrame, anchor_rows: pd.DataFrame
    ) -> pd.DataFrame:
        """
        Computes sample-level pre-calibration variances (var_blank, var_linearity, var_drift)
        on the calibrated scale by jointly perturbing shared pre-calibration parameters
        across BOTH anchor replicates and sample replicates in the end-to-end Kragten pipeline.
        """
        try:
            anchor_names, _, anchor_trues = self.strategy.get_anchor_arrays()
        except NotImplementedError:
            return self._compute_legacy_precalibration_uncertainties(summary_data, anchor_rows)

        eval_fn, a_raw_blk, a_lin_arr, row_arr = self._build_joint_precal_context(
            summary_data, anchor_names, anchor_trues
        )

        var_blank = np.zeros(len(self.summary), dtype=float)
        var_linearity = np.zeros(len(self.summary), dtype=float)
        var_drift = np.zeros(len(self.summary), dtype=float)

        has_blank = bool(self.blank_correction_applied and self.blank_info)
        a_blk_0 = float(self.blank_info["mean_area"]) if has_blank else 0.0
        d_blk_0 = float(self.blank_info["mean_delta"]) if has_blank else 0.0
        m_lin_0 = float(self.linearity_slope or 0.0) if self.linearity_correction_applied else 0.0
        m_drift_0 = float(self.drift_slope or 0.0) if self.drift_correction_applied else 0.0

        def central_diff(idx: int, step: float) -> np.ndarray:
            p_plus = [a_blk_0, d_blk_0, m_lin_0, m_drift_0]
            p_minus = list(p_plus)
            p_plus[idx] += step
            p_minus[idx] -= step
            return (eval_fn(*p_plus) - eval_fn(*p_minus)) / 2.0

        # 1. Joint Blank Uncertainty (A_blk, d_blk)
        if has_blank and a_raw_blk is not None:
            u_a_blk = float(self.blank_info.get("sem_area", 0.0))
            u_d_blk = float(self.blank_info.get("sem_delta", 0.0))
            pos_margins = a_raw_blk[(~np.isnan(a_raw_blk)) & (a_raw_blk > a_blk_0)] - a_blk_0
            if u_a_blk > 0 and pos_margins.size > 0:
                h_a = min(u_a_blk, 0.25 * float(pos_margins.min()))
                if h_a > 0:
                    dy_a = central_diff(0, h_a) * (u_a_blk / h_a)
                    var_blank += np.nan_to_num(dy_a**2, nan=0.0)
            if u_d_blk > 0:
                var_blank += np.nan_to_num(central_diff(1, u_d_blk) ** 2, nan=0.0)

        # 2. Joint Linearity Slope Uncertainty (invariant to area_ref)
        if self.linearity_correction_applied and self.linearity_std_err and a_lin_arr is not None:
            var_linearity = np.nan_to_num(central_diff(2, float(self.linearity_std_err)) ** 2, nan=0.0)

        # 3. Joint Drift Slope Uncertainty
        if self.drift_correction_applied and self.drift_std_err and row_arr is not None:
            var_drift = np.nan_to_num(central_diff(3, float(self.drift_std_err)) ** 2, nan=0.0)

        self.summary["var_blank"] = var_blank
        self.summary["var_linearity"] = var_linearity
        self.summary["var_drift"] = var_drift
        self.summary["u_blank"] = np.sqrt(var_blank)
        self.summary["u_linearity"] = np.sqrt(var_linearity)
        self.summary["u_drift"] = np.sqrt(var_drift)
        return self.summary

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

        self.summary = summary_data.groupby("group_name")["working_value"].agg(["mean", "sem", "count"])
        self.summary["sem"], self.summary["u_measurement"] = self._compute_measurement_uncertainties(
            self.summary, use_method_precision
        )

        # Compute pre-calibration uncertainty terms (u_blank, u_linearity, u_drift)
        self._compute_precalibration_uncertainties(summary_data, anchor_rows)

        # Propagate full uncertainty & variance budget
        self.summary = strategy.propagate(self.summary, self.config.target_column)

        # If elemental calibration was configured, attach elemental % columns
        if self.elemental_calibration_applied and self._elemental_params is not None:
            self._execute_elemental_stage(**self._elemental_params)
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

    def get_report(self, round_decimals: Optional[int] = 2) -> pd.DataFrame:
        """
        Returns the processed sample results table, optionally rounded to `round_decimals`.
        Pass `round_decimals=None` to preserve full floating-point precision.
        """
        if self.summary is None:
            raise RuntimeError("Run .process() before requesting a report.")

        cols = [
            f"corrected_{self.config.target_column}",
            "combined_uncertainty",
            "count",
        ]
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

    @property
    def uncertainty_budget(self) -> pd.DataFrame:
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
        return self.summary[available].round(2)

    def get_qaqc(self, round_decimals: Optional[int] = 2) -> pd.DataFrame:
        """
        Returns trueness report for the Control standards, including ISO Guide 33
        normalized error (En_Score) accounting for both measurement and certificate uncertainty:
            En_Score = |Bias| / (2 * sqrt(u_combined^2 + u_true^2))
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
                if u_bias > 0:
                    en_score = abs(bias_val) / (2.0 * u_bias)
                elif bias_val == 0.0:
                    en_score = 0.0
                else:
                    en_score = float("inf")
                row["En_Score"] = en_score
                row["Within_Unc"] = bool(en_score <= 1.0)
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

    def save_report(self, filepath: str, round_decimals: Optional[int] = None):
        """
        Exports Results, QAQC, Uncertainty_Budget, Alerts, Replicates, and Parameters
        tables to an Excel workbook (preserving full floating-point precision by default).
        """
        export_batch_to_excel(self, filepath, round_decimals=round_decimals)

    def save_html_report(
        self,
        filepath: str,
        offline: bool = False,
        lab_name: Optional[str] = None,
        logo_path: Optional[str] = None,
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
        )
