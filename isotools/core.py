"""
Core processing logic for IRMS data batches.
"""
# pylint: disable=too-many-lines
import os
import re
import datetime
from datetime import datetime as dt
import warnings
from typing import Callable, Dict, List, Optional

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from scipy import stats as sp_stats

from .config import SystemConfig
from .utils.readers import IsodatReader
from .utils.kragten import propagate_kragten
from .models import ReferenceMaterial
from .standards import get_standard
from .strategies.abstract import CalibrationStrategy
from .reporting.html import generate_html_report
from .reporting.excel import export_batch_to_excel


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
        self, filepath: str, config: SystemConfig, sheet_name: int | str = 0
    ):
        """
        Initializes a new Batch from an Isodat file.

        Args:
            filepath: Path to the .xls or .xlsx Isodat file.
            config: SystemConfig defining the isotope system.
            sheet_name: Name or index of the Excel sheet to read.
        """
        self.config = config
        self.filepath = filepath

        # 1. Load the Raw Data (Replicates Table)
        reader = IsodatReader(config)
        self.replicates = reader.read(filepath, sheet_name=sheet_name)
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
        self._missing_sample_rows_info: Dict[int, str] = dict(
            self.replicates.attrs.get("missing_sample_rows_info", {})
        )
        self._initial_missing_sample_rows_info: Dict[int, str] = dict(
            self._missing_sample_rows_info
        )

        # 3. Initial Diagnostics
        self.detect_outliers()
        self.initial_alerts: pd.DataFrame = self._alerts.copy()
        if not self._alerts.empty:
            warnings.warn(
                f"Detected {len(self._alerts)} suspicious data points on initial load. "
                "Check the .alerts property for details."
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

    def _check_extrapolation_alerts(self, valid: pd.DataFrame, norm_col: str) -> List[Dict]:
        """Checks if normalized unknown samples fall outside the calibrated true span of anchors."""
        extrap_alerts = []
        if len(self.anchors) < 2 or norm_col not in valid.columns:
            return extrap_alerts

        anchor_trues = [std.d_true for std in self.anchors.values()]
        a_min, a_max = min(anchor_trues), max(anchor_trues)

        for _, row in valid.iterrows():
            sname = row["sample_name"]
            if self.get_canonical_name(sname, self.anchors):
                continue
            val = row[norm_col]
            if pd.notna(val) and (val < a_min or val > a_max):
                extrap_alerts.append(
                    {
                        "row": row.get("row", -1),
                        "sample_name": sname,
                        "reason": (
                            f"Scale Extrapolation: Normalized value ({val:.2f} ‰) is outside "
                            f"the calibrated anchor span [{a_min:.2f}, {a_max:.2f}] ‰."
                        ),
                    }
                )
        return extrap_alerts

    @staticmethod
    def _check_area_anomaly_alerts(
        valid: pd.DataFrame, area_col: str, missing_rows_list: List[int]
    ) -> List[Dict]:
        """Checks for abnormal peak area (>1.5x or <0.5x run median) when sample weight is absent."""
        area_alerts = []
        area_valid = valid[valid[area_col].notna()].copy()
        if area_valid.empty:
            return area_alerts
        median_area = area_valid[area_col].median()
        if median_area <= 0:
            return area_alerts
        bad_area = area_valid[
            (area_valid[area_col] < 0.5 * median_area)
            | (area_valid[area_col] > 1.5 * median_area)
        ]
        for _, row in bad_area.iterrows():
            r_num = row.get("row", -1)
            area_val = row[area_col]
            if area_val > 1.5 * median_area:
                if r_num - 1 in missing_rows_list or r_num - 2 in missing_rows_list:
                    reason = (
                        f"Double Drop Suspected: Unusually high peak area "
                        f"({area_val:.1f} vs median {median_area:.1f}) following missing sample peak."
                    )
                else:
                    reason = (
                        f"Abnormal Peak Area: Area ({area_val:.1f}) > "
                        f"1.5x run median ({median_area:.1f}). Suspected double drop or injection anomaly."
                    )
            else:
                reason = (
                    f"Abnormal Peak Area: Area ({area_val:.1f}) < "
                    f"0.5x run median ({median_area:.1f}). Suspected partial injection or signal loss."
                )
            area_alerts.append(
                {
                    "row": r_num,
                    "sample_name": row["sample_name"],
                    "reason": reason,
                }
            )
        return area_alerts

    def _is_blank_mask(self, df: pd.DataFrame) -> pd.Series:
        """Returns a boolean Series marking rows that match the active blank identifier."""
        if (
            not self.blank_correction_applied
            or not self._blank_params
            or "sample_name" not in df.columns
        ):
            return pd.Series(False, index=df.index)
        blank_id = str(self._blank_params.get("blank_identifier", "")).strip().lower()
        if not blank_id:
            return pd.Series(False, index=df.index)
        return df["sample_name"].astype(str).str.strip().str.lower() == blank_id

    @staticmethod
    def _format_row_id(val) -> str:
        """Formats a row identifier cleanly as an integer string when numeric."""
        try:
            return str(int(val))
        except (TypeError, ValueError):
            return str(val)

    def _detect_precision_alerts(self, valid: pd.DataFrame) -> List[Dict]:
        """Flags groups whose working-value SD exceeds 3x method_precision."""
        if self.config.method_precision <= 0:
            return []
        threshold = 3 * self.config.method_precision
        precision_stats = valid.groupby("_group_name")["working_value"].std().reset_index()
        flagged_samples = precision_stats[precision_stats["working_value"] > threshold][
            "_group_name"
        ]
        prec_alerts = []
        for name in flagged_samples:
            sample_rows = valid[valid["_group_name"] == name]
            val_std = precision_stats[precision_stats["_group_name"] == name][
                "working_value"
            ].values[0]

            flyer_suffix = ""
            if len(sample_rows) >= 3:
                med_val = sample_rows["working_value"].median()
                flyers = sample_rows[(sample_rows["working_value"] - med_val).abs() > threshold]
                if not flyers.empty and "row" in flyers.columns:
                    flyer_parts = [
                        self._format_row_id(r) for r in flyers["row"].dropna().tolist()
                    ]
                    if flyer_parts:
                        flyer_suffix = f" (Suspected flyer: Row {', '.join(flyer_parts)})"

            for _, row in sample_rows.iterrows():
                prec_alerts.append(
                    {
                        "row": row.get("row", -1),
                        "sample_name": name,
                        "reason": (
                            f"High Variance: SD ({val_std:.2f}) > 3x method precision "
                            f"({threshold:.2f}){flyer_suffix}"
                        ),
                    }
                )
        return prec_alerts

    def detect_outliers(self):  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        """
        Runs automatic diagnostics to identify suspicious data points.

        1. Missing Sample Peak / Autosampler Drop Failure Check.
        2. Double Drop / Abnormal Response Factor Check (Area/Amount or Area Anomaly).
        3. Range Check & Anchor Extrapolation Check (on normalized data).
        4. Precision Check (Sample SD > 3x method precision) with Instrument-Precision Flyer Pinpointing.
        5. Amplitude Check: Amplitude < 50% or > 200% of run median.
        6. Single Replicate Check (n=1): Fallback to instrumental method precision.
        """
        alerts = []
        valid = self.replicates[~self.replicates["excluded"]].copy()
        valid = valid[~self._is_blank_mask(valid)].copy()

        # --- 0. Missing Sample Peak Check ---
        missing_info = getattr(
            self,
            "_missing_sample_rows_info",
            self.replicates.attrs.get("missing_sample_rows_info", {}),
        )
        missing_rows_list = sorted(list(missing_info.keys()))
        for r, name in missing_info.items():
            alerts.append(
                {
                    "row": r,
                    "sample_name": name,
                    "reason": (
                        f"Missing Sample Peak: No sample peak detected for Row {r} ({name}). "
                        "Suspected autosampler drop failure."
                    ),
                }
            )

        if valid.empty:
            self._alerts = (
                pd.DataFrame(alerts).drop_duplicates()
                if alerts
                else pd.DataFrame(columns=["row", "sample_name", "reason"])
            )
            return

        valid["_group_name"] = valid["sample_name"].apply(self._get_group_name)

        # --- 0b. Blank Subtraction Singularity Check ---
        if self.blank_correction_applied and "area_net" in valid.columns:
            bad_blank = valid[valid["area_net"].notna() & (valid["area_net"] <= 0)]
            for _, row in bad_blank.iterrows():
                alerts.append(
                    {
                        "row": row.get("row", -1),
                        "sample_name": row["sample_name"],
                        "reason": (
                            "Blank Subtraction Invalid: Raw peak area <= mean blank area "
                            "(net area <= 0). Delta set to NaN."
                        ),
                    }
                )

        # --- 0c. Double Drop / Response Anomaly Check ---
        area_col = self._find_preferred_area_column(valid)
        weighed = pd.DataFrame()
        if "amount" in valid.columns and area_col:
            weighed = valid[
                valid["amount"].notna() & (valid["amount"] > 0) & valid[area_col].notna()
            ].copy()

        if not weighed.empty:
            weighed["response"] = weighed[area_col] / weighed["amount"]
            global_median_resp = weighed["response"].median()
            group_medians = weighed.groupby("_group_name")["response"].median()
            group_counts = weighed.groupby("_group_name")["response"].count()

            for _, row in weighed.iterrows():
                gname = row["_group_name"]
                ref_resp = (
                    float(group_medians[gname])
                    if group_counts[gname] >= 2
                    else float(global_median_resp)
                )
                resp_val = float(row["response"])
                if ref_resp > 0 and resp_val > 1.5 * ref_resp:
                    r_num = row.get("row", -1)
                    if r_num - 1 in missing_rows_list or r_num - 2 in missing_rows_list:
                        reason = (
                            f"Double Drop Suspected: Unusually high response factor "
                            f"({resp_val:.0f} vs median {ref_resp:.0f}) following missing sample peak."
                        )
                    else:
                        reason = (
                            f"Abnormal Area/Amount Ratio: Response factor ({resp_val:.0f}) > "
                            f"1.5x group median ({ref_resp:.0f}). Suspected double drop or weighing error."
                        )

                    alerts.append(
                        {
                            "row": r_num,
                            "sample_name": row["sample_name"],
                            "reason": reason,
                        }
                    )
        elif area_col:
            alerts.extend(
                self._check_area_anomaly_alerts(valid, area_col, missing_rows_list)
            )

        # --- 1. Range Check & Anchor Extrapolation Check (Normalized only) ---
        norm_col = f"corrected_{self.config.target_column}"
        if norm_col in valid.columns:
            r_min, r_max = self.config.absolute_range
            out_of_range = valid[(valid[norm_col] < r_min) | (valid[norm_col] > r_max)]
            for _, row in out_of_range.iterrows():
                sname = row["sample_name"]
                if self.get_canonical_name(sname, self.anchors) or self.get_canonical_name(
                    sname, self.controls
                ):
                    continue
                alerts.append(
                    {
                        "row": row.get("row", -1),
                        "sample_name": sname,
                        "reason": (
                            f"Value {row[norm_col]:.2f} is outside expected range ({r_min}, {r_max})"
                        ),
                    }
                )
            alerts.extend(self._check_extrapolation_alerts(valid, norm_col))

        # --- 1b. Calibration Lack-of-Fit Check (Multi-Point OLS Chi-Squared) ---
        if (
            self.summary is not None
            and self.strategy is not None
            and len(self.anchors) >= 3
            and getattr(self.strategy, "lack_of_fit_pvalue", 1.0) < 0.05
        ):
            alerts.append(
                {
                    "row": -1,
                    "sample_name": "Calibration Curve",
                    "reason": (
                        "Calibration Lack-of-Fit: Multi-point anchor residuals "
                        f"(s_y/x = {self.strategy.residual_std_err:.3f} ‰, "
                        f"reduced χ² = {self.strategy.reduced_chi_squared:.2f}, "
                        f"p = {self.strategy.lack_of_fit_pvalue:.4g}) exceed stated anchor "
                        "uncertainties. Inspect anchors, nonlinearity, or pre-calibration corrections."
                    ),
                }
            )

        # --- 2. Precision Check (Variance) & Small-N Flyer Pinpointing ---
        alerts.extend(self._detect_precision_alerts(valid))

        # --- 3. Amplitude Check ---
        amp_col = self.config.amplitude_column
        if amp_col and amp_col in valid.columns:
            median_amp = valid[amp_col].median()
            bad_amp = valid[
                (valid[amp_col] < 0.5 * median_amp) | (valid[amp_col] > 2.0 * median_amp)
            ]
            for _, row in bad_amp.iterrows():
                alerts.append(
                    {
                        "row": row.get("row", -1),
                        "sample_name": row["sample_name"],
                        "reason": (
                            f"Amplitude Anomaly: {row[amp_col]:.0f} is far from run median ({median_amp:.0f})"
                        ),
                    }
                )

        # --- 4. Single Replicate Check (n=1) ---
        if not getattr(self, "use_method_precision", False):
            prec = self.config.method_precision if self.config.method_precision > 0 else 0.10
            counts = valid.groupby("_group_name")["working_value"].count()
            single_reps = counts[counts == 1].index.tolist()
            for sname in single_reps:
                sample_rows = valid[valid["_group_name"] == sname]
                r_num = sample_rows["row"].iloc[0] if not sample_rows.empty else -1
                alerts.append(
                    {
                        "row": r_num,
                        "sample_name": sname,
                        "reason": (
                            f"Single Replicate (n=1): Defaulted to instrumental method precision "
                            f"(1-σ = {prec:.2f} ‰) for uncertainty propagation."
                        ),
                    }
                )

        self._alerts = (
            pd.DataFrame(alerts).drop_duplicates()
            if alerts
            else pd.DataFrame(columns=["row", "sample_name", "reason"])
        )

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
                "Using calibration anchors as trueness controls causes circular QA/QC validation."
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

    def _resolve_standards(
        self, names: List[str | ReferenceMaterial]
    ) -> Dict[str, ReferenceMaterial]:
        """Helper to look up standard objects from the registry or accept ReferenceMaterial instances."""
        resolved = {}
        for item in names:
            if isinstance(item, ReferenceMaterial):
                resolved[item.name] = item
                continue
            std = get_standard(item, target_column=self.config.target_column)
            if not std:
                raise ValueError(
                    f"Standard '{item}' not found in library. Please define it manually."
                )
            resolved[std.name] = std
        return resolved

    def get_canonical_name(
        self, raw_name: str, registry: Dict[str, ReferenceMaterial]
    ) -> Optional[str]:
        """
        Maps a potentially messy raw sample name to a canonical standard name
        if it matches any aliases in the provided registry.
        """
        for std in registry.values():
            if std.matches(raw_name):
                return std.name
        return None

    # --- Stage 0b: Memory / Carryover Correction ---

    def apply_memory_correction(
        self, coefficients: Optional[List[float]] = None, max_injections: int = 3
    ):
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
                    raise ValueError(
                        f"Memory coefficients must satisfy 0.0 <= m_j < 1.0 (got {c})."
                    )
        def _enable_memory():
            self._memory_params = {
                "coefficients": coefficients,
                "max_injections": max_injections,
            }
            self.memory_correction_applied = True

        self._apply_stage_safely("memory_correction_applied", "_memory_params", _enable_memory)

    def _estimate_memory_coefficients(
        self, all_sorted: pd.DataFrame, max_injections: int = 3
    ) -> List[float]:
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

    def _execute_memory_stage(
        self, coefficients: Optional[List[float]] = None, max_injections: int = 3
    ):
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
            "source": "Auto-Estimated from Sequence Step Transitions"
            if is_auto
            else "Manual Coefficients",
        }

    # --- Stage 1: Blank Correction ---

    def _find_preferred_area_column(self, df: pd.DataFrame) -> Optional[str]:
        """Finds the primary peak area column based on config amplitude suffix or standard names."""
        possible_areas = []
        if self.config.amplitude_column:
            suffix = self.config.amplitude_column.split("_")[-1]
            possible_areas.append(f"area_{suffix}")
        possible_areas.extend(["area_44", "area_28", "area_2", "area_all"])

        for col in possible_areas:
            if col in df.columns:
                return col
        return None

    def apply_blank_correction(
        self, blank_identifier: str = "bco cap", area_column: Optional[str] = None
    ):
        """
        Applies mass-balance blank correction to working values (Stage 1 of CF-IRMS pipeline).

        Formula:
            A_net = A_raw - A_blk
            d_corr = (A_raw * d_raw - A_blk * d_blk) / A_net

        Args:
            blank_identifier: Name (or partial alias) of the blank sample.
            area_column: Specific area column to use. If None, auto-detected.
        """
        def _enable_blank():
            self._blank_params = {
                "blank_identifier": blank_identifier,
                "area_column": area_column,
            }
            self.blank_correction_applied = True

        self._apply_stage_safely("blank_correction_applied", "_blank_params", _enable_blank)

    def _execute_blank_stage(
        self, blank_identifier: str = "bco cap", area_column: Optional[str] = None
    ):
        """Internal execution of Stage 1 (Blank Correction)."""
        valid = self.replicates[~self.replicates["excluded"]].copy()

        blank_mask = (
            valid["sample_name"].str.strip().str.lower() == blank_identifier.strip().lower()
        )
        blank_rows = valid[blank_mask]

        if blank_rows.empty:
            self.blank_correction_applied = False
            self._blank_params = None
            raise ValueError(
                f"No valid rows matching blank identifier '{blank_identifier}' found."
            )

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

        invalid_mask = (
            (~full_blank_mask)
            & (~self.replicates["excluded"])
            & a_net.notna()
            & (a_net <= 0)
        )
        if invalid_mask.any():
            bad_rows = (
                self.replicates.loc[invalid_mask, "row"].tolist()
                if "row" in self.replicates.columns
                else []
            )
            warnings.warn(
                f"Blank subtraction yielded non-positive net peak area (area_net <= 0) "
                f"for row(s) {bad_rows}. Resulting blank-corrected delta set to NaN."
            )

        valid_div = (~full_blank_mask) & a_net.notna() & (a_net > 0)
        d_corr_arr = np.full(len(self.replicates), np.nan, dtype=float)
        d_corr_arr[full_blank_mask.values] = d_raw.values[full_blank_mask.values]
        valid_idx = valid_div.values
        d_corr_arr[valid_idx] = (
            a_raw.values[valid_idx] * d_raw.values[valid_idx] - a_blk * d_blk
        ) / a_net.values[valid_idx]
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
            if any(k in col.lower() for k in ["area", "ampl", "intensity", "signal"])
            and col != "area_net"
        ]
        if candidates:
            area_candidates = [c for c in candidates if "area" in c.lower()]
            if area_candidates:
                return area_candidates[0]
            return candidates[0]

        raise ValueError(
            "Could not auto-detect numeric peak area/amplitude column. Please specify 'area_column'."
        )

    def _detect_area_column(self, area_column: Optional[str] = None) -> str:
        """Backward-compatible alias for detect_area_column."""
        return self.detect_area_column(area_column)

    def match_substance_rows(
        self, valid_data: pd.DataFrame, substance_name: Optional[str]
    ) -> pd.DataFrame:
        """Filters `valid_data` for rows matching `substance_name` via canonical or alias lookup."""
        if not substance_name:
            return valid_data

        combined_reg = {**self.anchors, **self.controls, **self.drift_monitors}
        sub_canonical = self.get_canonical_name(substance_name, combined_reg)
        if sub_canonical:
            std_obj = combined_reg[sub_canonical]
        else:
            std_obj = get_standard(substance_name, target_column=self.config.target_column)
            sub_canonical = std_obj.name if std_obj else substance_name

        mask = (
            valid_data["sample_name"].str.strip().str.lower()
            == sub_canonical.strip().lower()
        )
        if not mask.any() and std_obj:
            mask = valid_data["sample_name"].apply(std_obj.matches)
        if not mask.any():
            mask = valid_data["sample_name"].str.contains(
                substance_name, case=False, na=False, regex=False
            )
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
            return pd.DataFrame(
                columns=["Slope", "Std_Err", "CI_95", "p_value", "R_squared", "n", "Mean_Area"]
            )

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
            return pd.DataFrame(
                columns=["Slope", "Std_Err", "CI_95", "p_value", "R_squared", "n", "Mean_Area"]
            )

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
            raise ValueError(
                "Must provide either a direct 'slope' or a 'substance_name' to infer slope."
            )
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

        self._apply_stage_safely(
            "linearity_correction_applied", "_linearity_params", _enable_linearity
        )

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

        self.replicates["pre_linearity_working_value"] = self.replicates[
            "working_value"
        ].copy()

        std_err = float(slope_std_err)
        ci_95 = None
        p_val = None
        r2 = None

        is_direct = slope is not None
        source_str = (
            "Direct Input (Transferred Slope)" if is_direct else "Inferred from Run Replicates"
        )

        if slope is None:
            stats = self.check_linearity(
                substance_name=substance_name,
                area_column=area_col,
                target_col_override="pre_linearity_working_value",
            )
            if stats.empty:
                raise ValueError(
                    f"Could not calculate linearity slope for substance '{substance_name}'. "
                    "Insufficient data."
                )
            if len(stats) > 1:
                warnings.warn(
                    f"Multiple substances {list(stats.index)} matched '{substance_name}' "
                    f"for linearity regression; using '{stats.index[0]}'."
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

        d_lin = self.replicates["pre_linearity_working_value"] - slope * (
            self.replicates[area_col] - area_ref
        )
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

    def _get_pre_drift_column(self) -> str:
        """
        Returns the column representing the data state immediately prior to drift correction.
        """
        if (
            self.drift_correction_applied
            and "pre_drift_working_value" in self.replicates.columns
        ):
            return "pre_drift_working_value"
        if (
            self.linearity_correction_applied
            and "d_linearity_corrected" in self.replicates.columns
        ):
            return "d_linearity_corrected"
        if self.blank_correction_applied and "d_blank_corrected" in self.replicates.columns:
            return "d_blank_corrected"
        if self.memory_correction_applied and "d_memory_corrected" in self.replicates.columns:
            return "d_memory_corrected"
        return self.config.target_column

    def check_drift(
        self, use_working: bool = False, target_col_override: Optional[str] = None
    ) -> pd.DataFrame:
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
            return pd.DataFrame(
                columns=["Slope", "Std_Err", "CI_95", "p_value", "R_squared", "n"]
            )

        return pd.DataFrame(results).set_index("Standard")

    def plot_drift(self, ax: Optional[plt.Axes] = None, use_working: bool = False):
        """
        Plots target column vs row for all drift monitors with trendlines.
        """
        if not self.drift_monitors:
            raise ValueError("No drift monitors set. Use set_drift_monitors() first.")

        valid_data = self.replicates[~self.replicates["excluded"]].copy()

        valid_data["canonical_name"] = valid_data["sample_name"].apply(
            lambda x: self.get_canonical_name(x, self.drift_monitors)
        )
        drift_data = valid_data[valid_data["canonical_name"].notna()]

        if drift_data.empty:
            raise ValueError("No data found matching the registered drift monitors.")

        if ax is None:
            _, ax = plt.subplots(figsize=(10, 6))

        col_to_use = "working_value" if use_working else self._get_pre_drift_column()

        sns.scatterplot(
            data=drift_data,
            x="row",
            y=col_to_use,
            hue="canonical_name",
            s=60,
            alpha=0.7,
            ax=ax,
            zorder=3,
        )

        stats_df = self.check_drift(use_working=use_working)
        for i, (name, row) in enumerate(stats_df.iterrows()):
            group = drift_data[drift_data["canonical_name"] == name]
            x = group["row"]
            y = group[col_to_use]

            slope = row["Slope"]
            intercept = y.mean() - slope * x.mean()
            x_range = np.array([x.min(), x.max()])
            y_range = slope * x_range + intercept

            ax.plot(x_range, y_range, linestyle="--", alpha=0.8, zorder=2, color="black")

            txt = (
                f"{name}:\n\n"
                f"  y = {slope:.3f}x + {intercept:.3f}\n"
                f"  Slope CI 95%: {slope:.3f} ± {row['CI_95']:.3f}\n"
                f"  R² = {row['R_squared']:.3f}, p = {row['p_value']:.3f}"
            )

            ax.annotate(
                txt,
                xy=(0.02, 0.95 - i * 0.15),
                xycoords="axes fraction",
                fontsize=9,
                bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="black", alpha=0.8),
                verticalalignment="top",
            )

        ax.set_title(f"Analytical Drift: {self.config.name}", fontsize=12, fontweight="bold")
        ax.set_xlabel("Injection (Row)", fontsize=10)
        ax.set_ylabel(
            f"{'Working' if use_working else 'Pre-Drift'} {self.config.target_column}",
            fontsize=10,
        )
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.legend(title="Drift Monitor", loc="lower right")

        return ax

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

        drift_stats = self.check_drift(
            use_working=False, target_col_override="pre_drift_working_value"
        )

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

        d_drift = self.replicates["pre_drift_working_value"] - (
            slope * self.replicates["row"]
        )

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

    def _execute_elemental_stage(  # pylint: disable=too-many-locals
        self,
        standards: Optional[Dict[str, float]] = None,
        area_column: Optional[str] = None,
    ):
        """Internal execution of elemental weight percent calibration."""
        if "amount" not in self.replicates.columns:
            self.elemental_calibration_applied = False
            raise KeyError("Data does not contain 'amount' (sample weight) column.")

        if area_column is None:
            if self.blank_correction_applied and "area_net" in self.replicates.columns:
                area_col = "area_net"
            else:
                area_col = self.detect_area_column()
        else:
            area_col = area_column

        valid = self.replicates[~self.replicates["excluded"]].copy()
        valid = valid[~self._is_blank_mask(valid)].copy()
        weighed = valid[
            valid["amount"].notna()
            & (valid["amount"] > 0)
            & valid[area_col].notna()
            & (valid[area_col] > 0)
        ].copy()

        if weighed.empty:
            self.elemental_calibration_applied = False
            raise ValueError("No valid weighed rows with positive 'amount' and peak area.")

        cal_reg = {**self.anchors, **self.drift_monitors}

        # Resolve known mass fractions and uncertainties for calibration standards only
        def lookup_mass_info(sname: str):
            if standards is not None:
                for k, v in standards.items():
                    if k.strip().lower() == sname.strip().lower():
                        return float(v), 0.0
                    std_k = get_standard(k, target_column=self.config.target_column)
                    if std_k and std_k.matches(sname):
                        return float(v), float(std_k.u_mass_fraction)
                return None, 0.0

            can = self.get_canonical_name(sname, cal_reg)
            if can and cal_reg[can].mass_fraction is not None:
                return (
                    float(cal_reg[can].mass_fraction),
                    float(cal_reg[can].u_mass_fraction),
                )
            return None, 0.0

        mass_info = weighed["sample_name"].apply(lookup_mass_info)
        weighed["known_mass_pct"] = [m[0] for m in mass_info]
        weighed["known_u_mass_pct"] = [m[1] for m in mass_info]
        cal_rows = weighed[weighed["known_mass_pct"].notna()].copy()

        if cal_rows.empty:
            self.elemental_calibration_applied = False
            raise ValueError(
                "No standards with known elemental mass_fraction found in weighed replicates."
            )

        # Elemental mass in standards: M_elem = amount * (mass_pct / 100.0)
        cal_rows["elem_mass"] = cal_rows["amount"] * (cal_rows["known_mass_pct"] / 100.0)

        # Response factor k = sum(area * elem_mass) / sum(area^2) (linear through origin)
        areas_std = cal_rows[area_col].values.astype(float)
        masses_std = cal_rows["elem_mass"].values.astype(float)
        k_factor = float(np.sum(areas_std * masses_std) / np.sum(areas_std**2))

        # Relative standard error of k_factor across calibration replicates + certificate uncertainty
        indiv_k = masses_std / areas_std
        rel_u_rep = (
            float(np.std(indiv_k, ddof=1) / (np.sqrt(len(indiv_k)) * k_factor))
            if len(indiv_k) > 1 and k_factor > 0
            else 0.01
        )
        rel_u_cert = float(
            np.sqrt(
                np.mean(
                    (
                        cal_rows["known_u_mass_pct"].values.astype(float)
                        / cal_rows["known_mass_pct"].values.astype(float)
                    )
                    ** 2
                )
            )
        )
        rel_u_k = float(np.sqrt(rel_u_rep**2 + rel_u_cert**2))

        elem_sym = self.config.element_symbol or "Element"
        pct_col = f"weight_pct_{elem_sym}"

        # Calculate elemental weight percent for all weighed rows
        valid_amt = self.replicates["amount"] > 0
        est_mass = self.replicates[area_col] * k_factor
        self.replicates[pct_col] = np.where(
            valid_amt, (est_mass / self.replicates["amount"]) * 100.0, np.nan
        )

        self.elemental_info = {
            "element_symbol": elem_sym,
            "pct_column": pct_col,
            "area_column": area_col,
            "k_factor": k_factor,
            "rel_u_k": rel_u_k,
            "n_standards": len(cal_rows),
        }

    def _attach_elemental_to_summary(self):
        """Aggregates elemental weight percent into self.summary if elemental calibration is active."""
        if not self.elemental_calibration_applied or not self.elemental_info or self.summary is None:
            return

        pct_col = self.elemental_info["pct_column"]
        u_pct_col = f"u_{pct_col}"
        rel_u_k = self.elemental_info["rel_u_k"]

        if pct_col not in self.replicates.columns:
            return

        summary_data = self.replicates[~self.replicates["excluded"]].copy()
        summary_data = summary_data[~self._is_blank_mask(summary_data)].copy()
        summary_data["group_name"] = summary_data["sample_name"].apply(self._get_group_name)

        elem_agg = summary_data.groupby("group_name")[pct_col].agg(["mean", "sem"])
        self.summary[pct_col] = elem_agg["mean"]
        # Combine replicate SEM and calibration response factor uncertainty in quadrature
        sem_filled = elem_agg["sem"].fillna(0.0)
        u_cal = elem_agg["mean"].abs() * rel_u_k
        self.summary[u_pct_col] = np.sqrt(sem_filled**2 + u_cal**2)

    # --- Stage 4: Calibration & Uncertainty Propagation ---

    def _get_working_value_label(self) -> str:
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

    def plot_calibration(self, ax: Optional[plt.Axes] = None):
        """
        Plots the calibration curve showing all individual anchor replicates
        and the fitted calibration line.
        """
        if self.strategy is None:
            raise RuntimeError("Run .process() before requesting calibration plot.")

        valid_data = self.replicates[~self.replicates["excluded"]].copy()

        valid_data["canonical_name"] = valid_data["sample_name"].apply(
            lambda x: self.get_canonical_name(x, self.anchors)
        )
        anchor_data = valid_data[valid_data["canonical_name"].notna()].copy()

        def get_true_val(canonical_name):
            return self.anchors[canonical_name].d_true

        anchor_data["d_true"] = anchor_data["canonical_name"].apply(get_true_val)

        if anchor_data.empty:
            raise ValueError("No anchors found in data to plot.")

        if ax is None:
            _, ax = plt.subplots(figsize=(8, 6))

        sns.scatterplot(
            data=anchor_data,
            x="d_true",
            y="working_value",
            hue="canonical_name",
            ax=ax,
            s=60,
            alpha=0.8,
            zorder=3,
        )

        t_min, t_max = anchor_data["d_true"].min(), anchor_data["d_true"].max()
        pad = (t_max - t_min) * 0.1 if t_max != t_min else 1.0
        t_line = np.linspace(t_min - pad, t_max + pad, 100)

        m = self.strategy.slope
        b = self.strategy.intercept
        y_line = (t_line * m) + b

        ax.plot(
            t_line,
            y_line,
            color="black",
            linestyle="--",
            label="Calibration Line",
            zorder=2,
        )

        txt = (
            f"Fit Equation (Measured vs True):\n"
            f"  y = {m:.4f}x + {b:.4f}\n"
            f"  R² = {self.strategy.r_squared:.4f}"
        )

        ax.annotate(
            txt,
            xy=(0.05, 0.95),
            xycoords="axes fraction",
            fontsize=10,
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="black", alpha=0.8),
            verticalalignment="top",
        )

        scale_suffix = f" vs. {self.config.scale}" if self.config.scale else ""
        ax.set_title(f"Calibration Curve: {self.config.name}", fontsize=12, fontweight="bold")
        ax.set_xlabel(f"Reference Value (True{scale_suffix})", fontsize=10)
        ax.set_ylabel(self._get_working_value_label(), fontsize=10)
        ax.legend(loc="lower right")
        ax.grid(True, linestyle=":", alpha=0.6)

        return ax

    def _get_group_name(self, raw_name: str) -> str:
        """Maps raw sample names to canonical anchor/control/monitor names, or preserves unknown sample names."""
        for reg in (self.anchors, self.controls, self.drift_monitors):
            can_name = self.get_canonical_name(raw_name, reg)
            if can_name:
                return can_name
        return raw_name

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
        skipped = [
            c
            for c in meta_df.columns
            if c in protected_exact or str(c).startswith(protected_prefixes)
        ]
        if skipped:
            warnings.warn(
                f"Metadata column(s) {skipped} collide with core analytical columns and were skipped."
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
            self.summary = self.summary.drop(
                columns=[c for c in self._metadata_cols if c in self.summary.columns]
            )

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

        mean_anchor_row = (
            float(anchor_rows["row"].mean()) if not anchor_rows.empty else 0.0
        )

        pre_blank_col = (
            "d_memory_corrected"
            if (
                self.memory_correction_applied
                and "d_memory_corrected" in summary_data.columns
            )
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

                        _, u_b = propagate_kragten(
                            blank_model, [a_blk, d_blk], [u_a_blk, u_d_blk]
                        )
            u_blank_map[gname] = float(u_b)

            u_l = 0.0
            if (
                self.linearity_correction_applied
                and self.linearity_std_err
                and self.linearity_info
            ):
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
            if (
                self.memory_correction_applied
                and "d_memory_corrected" in summary_data.columns
            )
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

        row_arr = (
            summary_data["row"].values.astype(float)
            if "row" in summary_data.columns
            else None
        )

        def eval_predictions(
            a_blk_val: float, d_blk_val: float, m_lin_val: float, m_drift_val: float
        ) -> np.ndarray:
            vals = base_vals.copy()
            if has_blank and a_raw_blk is not None:
                a_net_arr = a_raw_blk - a_blk_val
                valid_div = (~np.isnan(a_net_arr)) & (a_net_arr > 0)
                new_vals = np.full_like(vals, np.nan)
                new_vals[valid_div] = (
                    a_raw_blk[valid_div] * vals[valid_div] - a_blk_val * d_blk_val
                ) / a_net_arr[valid_div]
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
            return self._compute_legacy_precalibration_uncertainties(
                summary_data, anchor_rows
            )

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
            var_linearity = np.nan_to_num(
                central_diff(2, float(self.linearity_std_err)) ** 2, nan=0.0
            )

        # 3. Joint Drift Slope Uncertainty
        if self.drift_correction_applied and self.drift_std_err and row_arr is not None:
            var_drift = np.nan_to_num(
                central_diff(3, float(self.drift_std_err)) ** 2, nan=0.0
            )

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
                f"Detected {len(self._alerts)} suspicious data points. "
                "Check the .alerts property for details."
            )

        valid_data = self.replicates[~self.replicates["excluded"]].copy()

        valid_data["canonical_name"] = valid_data["sample_name"].apply(
            lambda x: self.get_canonical_name(x, self.anchors)
        )
        anchor_rows = valid_data[valid_data["canonical_name"].notna()]

        if anchor_rows.empty:
            raise ValueError("No rows matched the provided Anchor Standards.")

        anchor_stats = anchor_rows.groupby("canonical_name")["working_value"].agg(
            ["mean", "sem", "count"]
        )
        _, anchor_stats["sem"] = self._compute_measurement_uncertainties(
            anchor_stats, use_method_precision
        )

        strategy.fit(anchor_stats, self.anchors)

        target_col = self.config.target_column
        norm_col = f"corrected_{target_col}"
        if norm_col in self.replicates.columns:
            self.replicates = self.replicates.drop(columns=[norm_col])

        self.replicates = strategy.apply(self.replicates, "working_value")
        self.replicates = self.replicates.rename(
            columns={"corrected_working_value": norm_col}
        )

        summary_data = self.replicates[~self.replicates["excluded"]].copy()
        summary_data = summary_data[~self._is_blank_mask(summary_data)].copy()
        summary_data["group_name"] = summary_data["sample_name"].apply(self._get_group_name)

        self.summary = summary_data.groupby("group_name")["working_value"].agg(
            ["mean", "sem", "count"]
        )
        self.summary["sem"], self.summary["u_measurement"] = (
            self._compute_measurement_uncertainties(self.summary, use_method_precision)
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
                "Detected suspicious data points after processing. "
                "Check the .alerts property for details."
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
                u_bias = float(
                    np.sqrt(row["combined_uncertainty"] ** 2 + std_obj.u_true**2)
                )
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

    def save_report(self, filepath: str):
        """
        Exports the Results, QAQC, Uncertainty_Budget, and Parameters tables to an Excel file.
        """
        export_batch_to_excel(self, filepath)

    def save_html_report(self, filepath: str, offline: bool = False):
        """
        Exports the results, diagnostics, and interactive plots to a standalone HTML file.
        """
        generate_html_report(self, filepath, offline=offline)
