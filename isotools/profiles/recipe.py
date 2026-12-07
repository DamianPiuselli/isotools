"""
Declarative TOML RunRecipe for reproducible, ISO 17025-auditable CF-IRMS batch processing.
"""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

from ..config import CARBON_13C, CARBONATE_O, NITROGEN, SULFUR_34S, WATER_H, WATER_O, SystemConfig
from ..pipeline.blank import BlankStage, IndirectBlankStage
from ..pipeline.drift import BracketingDriftStage, DriftStage, QuadraticDriftStage
from ..pipeline.linearity import LinearityStage
from ..pipeline.memory import MemoryStage
from ..strategies.abstract import CalibrationStrategy
from ..strategies.normalization import MultiPointLinear, SinglePointOffset, TwoPointLinear
from ..strategies.weighted import WeightedLinear, YorkLinear
from .ingestion import IngestionSpec, build_config_from_ingestion

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

SYSTEM_CONFIGS: Dict[str, SystemConfig] = {
    "d15n": NITROGEN,
    "d13c": CARBON_13C,
    "d2h": WATER_H,
    "d18o": WATER_O,
    "d34s": SULFUR_34S,
}

STRATEGY_REGISTRY: Dict[str, type[CalibrationStrategy]] = {
    "TwoPointLinear": TwoPointLinear,
    "MultiPointLinear": MultiPointLinear,
    "WeightedLinear": WeightedLinear,
    "YorkLinear": YorkLinear,
    "SinglePointOffset": SinglePointOffset,
}

_VALID_BLANK_MODES = ("none", "direct", "indirect")
_VALID_LINEARITY_MODES = ("inferred", "manual")
_VALID_DRIFT_METHODS = ("linear", "bracketing", "quadratic")


def _toml_val(value: Any) -> str:
    """Formats a scalar or flat list as a valid TOML value literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_val(item) for item in value) + "]"
    raise TypeError(f"Unsupported TOML recipe value type: {type(value).__name__}")


@dataclass
class RunRecipe:  # pylint: disable=too-many-instance-attributes
    """
    Serializable record of every analyst processing decision for a CF-IRMS batch.
    Can be exported to TOML, re-imported, and applied deterministically to a Batch.
    """

    system: str = "d15n"
    schema_version: str = "1.0"
    sheet_name: Union[int, str] = 0
    acquisition_date: Optional[str] = None
    excluded_rows: List[int] = field(default_factory=list)
    exclude_first_k: Optional[int] = None

    anchors: List[str] = field(default_factory=list)
    controls: List[str] = field(default_factory=list)
    drift_monitors: List[str] = field(default_factory=list)

    memory_enabled: bool = False
    memory_coefficients: Optional[List[float]] = None
    memory_max_injections: int = 3

    blank_mode: Literal["none", "direct", "indirect"] = "none"
    blank_identifier: Optional[str] = None
    indirect_blank_standards: List[str] = field(default_factory=list)
    blank_area_column: Optional[str] = None

    linearity_enabled: bool = False
    linearity_mode: Literal["inferred", "manual"] = "inferred"
    linearity_substance: Optional[str] = None
    linearity_slope: Optional[float] = None
    linearity_slope_std_err: float = 0.0
    linearity_area_ref: Optional[float] = None
    linearity_area_column: Optional[str] = None

    drift_enabled: bool = False
    drift_method: Literal["linear", "bracketing", "quadratic"] = "linear"
    drift_monitor: Optional[str] = None

    strategy: Literal[
        "TwoPointLinear",
        "MultiPointLinear",
        "WeightedLinear",
        "YorkLinear",
        "SinglePointOffset",
    ] = "TwoPointLinear"
    use_method_precision: bool = False

    elemental_enabled: bool = False
    elemental_area_column: Optional[str] = None

    technique: str = "ea_irms"
    scale: Optional[str] = None
    custom_analyte_name: Optional[str] = None
    custom_target_column: Optional[str] = None
    custom_element_symbol: Optional[str] = None
    header_row: int = 0
    delimiter: Optional[str] = None
    decimal: str = "."
    column_map: Dict[str, str] = field(default_factory=dict)
    peak_filter_mode: Literal["default", "none", "values"] = "default"
    peak_filter_column: Optional[str] = None
    peak_filter_values: List[Union[int, float, str]] = field(default_factory=list)

    notes: str = ""

    def __post_init__(self) -> None:
        self.system = self.system.strip().lower()
        if self.system not in SYSTEM_CONFIGS and self.system != "custom":
            raise ValueError(
                f"Unknown isotope system '{self.system}'. Expected one of {sorted(list(SYSTEM_CONFIGS) + ['custom'])}."
            )
        if self.blank_mode not in _VALID_BLANK_MODES:
            raise ValueError(f"Invalid blank_mode '{self.blank_mode}'. Expected one of {_VALID_BLANK_MODES}.")
        if self.linearity_mode not in _VALID_LINEARITY_MODES:
            raise ValueError(
                f"Invalid linearity_mode '{self.linearity_mode}'. Expected one of {_VALID_LINEARITY_MODES}."
            )
        if self.drift_method not in _VALID_DRIFT_METHODS:
            raise ValueError(f"Invalid drift_method '{self.drift_method}'. Expected one of {_VALID_DRIFT_METHODS}.")
        if self.strategy not in STRATEGY_REGISTRY:
            raise ValueError(f"Unknown strategy '{self.strategy}'. Expected one of {sorted(STRATEGY_REGISTRY)}.")
        if self.peak_filter_mode not in ("default", "none", "values"):
            raise ValueError(
                f"Invalid peak_filter_mode '{self.peak_filter_mode}'. Expected 'default', 'none', or 'values'."
            )
        if self.header_row < 0:
            raise ValueError(f"header_row cannot be negative (got {self.header_row}).")
        if self.exclude_first_k is not None and self.exclude_first_k < 1:
            raise ValueError(f"exclude_first_k must be >= 1 (got {self.exclude_first_k}).")
        if self.memory_max_injections < 1:
            raise ValueError(f"memory_max_injections must be >= 1 (got {self.memory_max_injections}).")
        self.excluded_rows = sorted({int(r) for r in self.excluded_rows})

    def get_system_config(self) -> SystemConfig:
        """Returns the built-in SystemConfig matching `self.system` (or builds custom)."""
        if self.system == "custom":
            return self.build_system_config()
        return SYSTEM_CONFIGS[self.system]

    def build_system_config(self) -> SystemConfig:
        """Builds a complete `SystemConfig` applying technique, scale, column_map, and peak filters."""
        if self.system == "custom":
            base_cfg = SystemConfig(
                name=self.custom_analyte_name or "Custom Isotope",
                target_column=(self.custom_target_column or "d_custom").strip().lower(),
                column_mapping={},
                scale=self.scale or "",
                element_symbol=self.custom_element_symbol or "",
            )
        elif self.system == "d18o" and (self.scale or "").strip().upper() == "VPDB":
            base_cfg = CARBONATE_O
        else:
            base_cfg = SYSTEM_CONFIGS[self.system]

        spec = IngestionSpec(
            technique=self.technique,
            scale=self.scale,
            sheet_name=self.sheet_name,
            header_row=self.header_row,
            delimiter=self.delimiter,
            decimal=self.decimal,
            column_map=dict(self.column_map),
            peak_filter_mode=self.peak_filter_mode,
            peak_filter_column=self.peak_filter_column,
            peak_filter_values=list(self.peak_filter_values),
        )
        return build_config_from_ingestion(
            base_cfg,
            spec,
            custom_name=self.custom_analyte_name if self.system == "custom" else None,
            custom_target_column=self.custom_target_column if self.system == "custom" else None,
            custom_element_symbol=self.custom_element_symbol if self.system == "custom" else None,
        )

    def build_strategy(self) -> CalibrationStrategy:
        """Instantiates the CalibrationStrategy named by `self.strategy`."""
        return STRATEGY_REGISTRY[self.strategy]()

    def to_toml(self) -> str:
        """Serializes this RunRecipe to a deterministic, human-readable TOML document."""
        lines: List[str] = ["[recipe]"]
        lines.append(f"schema_version = {_toml_val(self.schema_version)}")
        lines.append(f"system = {_toml_val(self.system)}")
        lines.append(f"sheet_name = {_toml_val(self.sheet_name)}")
        if self.acquisition_date is not None:
            lines.append(f"acquisition_date = {_toml_val(self.acquisition_date)}")
        if self.notes:
            lines.append(f"notes = {_toml_val(self.notes)}")

        lines.extend(["", "[exclusions]"])
        lines.append(f"excluded_rows = {_toml_val(self.excluded_rows)}")
        if self.exclude_first_k is not None:
            lines.append(f"exclude_first_k = {_toml_val(int(self.exclude_first_k))}")

        lines.extend(["", "[standards]"])
        lines.append(f"anchors = {_toml_val(self.anchors)}")
        lines.append(f"controls = {_toml_val(self.controls)}")
        lines.append(f"drift_monitors = {_toml_val(self.drift_monitors)}")

        lines.extend(["", "[memory]"])
        lines.append(f"enabled = {_toml_val(self.memory_enabled)}")
        lines.append(f"max_injections = {_toml_val(int(self.memory_max_injections))}")
        if self.memory_coefficients is not None:
            lines.append(f"coefficients = {_toml_val([float(c) for c in self.memory_coefficients])}")

        lines.extend(["", "[blank]"])
        lines.append(f"mode = {_toml_val(self.blank_mode)}")
        if self.blank_identifier is not None:
            lines.append(f"identifier = {_toml_val(self.blank_identifier)}")
        if self.indirect_blank_standards:
            lines.append(f"indirect_standards = {_toml_val(self.indirect_blank_standards)}")
        if self.blank_area_column is not None:
            lines.append(f"area_column = {_toml_val(self.blank_area_column)}")

        lines.extend(["", "[linearity]"])
        lines.append(f"enabled = {_toml_val(self.linearity_enabled)}")
        lines.append(f"mode = {_toml_val(self.linearity_mode)}")
        if self.linearity_substance is not None:
            lines.append(f"substance = {_toml_val(self.linearity_substance)}")
        if self.linearity_slope is not None:
            lines.append(f"slope = {_toml_val(float(self.linearity_slope))}")
        if self.linearity_slope_std_err != 0.0:
            lines.append(f"slope_std_err = {_toml_val(float(self.linearity_slope_std_err))}")
        if self.linearity_area_ref is not None:
            lines.append(f"area_ref = {_toml_val(float(self.linearity_area_ref))}")
        if self.linearity_area_column is not None:
            lines.append(f"area_column = {_toml_val(self.linearity_area_column)}")

        lines.extend(["", "[drift]"])
        lines.append(f"enabled = {_toml_val(self.drift_enabled)}")
        lines.append(f"method = {_toml_val(self.drift_method)}")
        if self.drift_monitor is not None:
            lines.append(f"monitor = {_toml_val(self.drift_monitor)}")

        lines.extend(["", "[calibration]"])
        lines.append(f"strategy = {_toml_val(self.strategy)}")
        lines.append(f"use_method_precision = {_toml_val(self.use_method_precision)}")

        lines.extend(["", "[elemental]"])
        lines.append(f"enabled = {_toml_val(self.elemental_enabled)}")
        if self.elemental_area_column is not None:
            lines.append(f"area_column = {_toml_val(self.elemental_area_column)}")

        has_ingestion = (
            self.technique != "ea_irms"
            or self.scale is not None
            or self.custom_analyte_name is not None
            or self.custom_target_column is not None
            or self.custom_element_symbol is not None
            or self.header_row != 0
            or self.delimiter is not None
            or self.decimal != "."
            or bool(self.column_map)
            or self.peak_filter_mode != "default"
            or self.peak_filter_column is not None
            or bool(self.peak_filter_values)
        )
        if has_ingestion:
            lines.extend(["", "[ingestion]"])
            lines.append(f"technique = {_toml_val(self.technique)}")
            if self.scale is not None:
                lines.append(f"scale = {_toml_val(self.scale)}")
            if self.custom_analyte_name is not None:
                lines.append(f"custom_analyte_name = {_toml_val(self.custom_analyte_name)}")
            if self.custom_target_column is not None:
                lines.append(f"custom_target_column = {_toml_val(self.custom_target_column)}")
            if self.custom_element_symbol is not None:
                lines.append(f"custom_element_symbol = {_toml_val(self.custom_element_symbol)}")
            if self.header_row != 0:
                lines.append(f"header_row = {_toml_val(int(self.header_row))}")
            if self.delimiter is not None:
                lines.append(f"delimiter = {_toml_val(self.delimiter)}")
            if self.decimal != ".":
                lines.append(f"decimal = {_toml_val(self.decimal)}")
            if self.peak_filter_mode != "default":
                lines.append(f"peak_filter_mode = {_toml_val(self.peak_filter_mode)}")
            if self.peak_filter_column is not None:
                lines.append(f"peak_filter_column = {_toml_val(self.peak_filter_column)}")
            if self.peak_filter_values:
                lines.append(f"peak_filter_values = {_toml_val(list(self.peak_filter_values))}")
            if self.column_map:
                lines.extend(["", "[ingestion.column_map]"])
                for role, raw_col in self.column_map.items():
                    lines.append(f"{role} = {_toml_val(raw_col)}")

        return "\n".join(lines) + "\n"

    def save_toml(self, filepath: Union[str, Path]) -> None:
        """Writes this RunRecipe to a TOML file."""
        Path(filepath).write_text(self.to_toml(), encoding="utf-8")

    @classmethod
    def from_toml_text(cls, content: str, source_name: str = "<string>") -> "RunRecipe":
        """Parses and validates a RunRecipe from a TOML string."""
        raw: Dict[str, Any] = tomllib.loads(content)
        if not isinstance(raw, dict):
            raise ValueError(f"Recipe '{source_name}' must parse into a TOML table.")

        rec = raw.get("recipe", {})
        exc = raw.get("exclusions", {})
        stds = raw.get("standards", {})
        mem = raw.get("memory", {})
        blk = raw.get("blank", {})
        lin = raw.get("linearity", {})
        drf = raw.get("drift", {})
        cal = raw.get("calibration", {})
        elm = raw.get("elemental", {})
        ing = raw.get("ingestion", {})
        ing_col_map_raw = ing.get("column_map", {}) if isinstance(ing, dict) else {}
        ing_col_map = (
            {str(k).strip(): str(v).strip() for k, v in ing_col_map_raw.items() if str(v).strip()}
            if isinstance(ing_col_map_raw, dict)
            else {}
        )
        pf_vals_raw = ing.get("peak_filter_values", []) if isinstance(ing, dict) else []
        pf_vals = [
            v if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v) for v in (pf_vals_raw or [])
        ]

        coeffs_raw = mem.get("coefficients")
        coeffs = [float(c) for c in coeffs_raw] if coeffs_raw is not None else None
        first_k_raw = exc.get("exclude_first_k")

        return cls(
            system=str(rec.get("system", "d15n")),
            schema_version=str(rec.get("schema_version", "1.0")),
            sheet_name=rec.get("sheet_name", 0),
            acquisition_date=str(rec["acquisition_date"]) if rec.get("acquisition_date") is not None else None,
            notes=str(rec.get("notes", "")),
            excluded_rows=[int(r) for r in exc.get("excluded_rows", [])],
            exclude_first_k=int(first_k_raw) if first_k_raw is not None else None,
            anchors=[str(s) for s in stds.get("anchors", [])],
            controls=[str(s) for s in stds.get("controls", [])],
            drift_monitors=[str(s) for s in stds.get("drift_monitors", [])],
            memory_enabled=bool(mem.get("enabled", False)),
            memory_coefficients=coeffs,
            memory_max_injections=int(mem.get("max_injections", 3)),
            blank_mode=str(blk.get("mode", "none")),  # type: ignore[arg-type]
            blank_identifier=str(blk["identifier"]) if blk.get("identifier") is not None else None,
            indirect_blank_standards=[str(s) for s in blk.get("indirect_standards", [])],
            blank_area_column=str(blk["area_column"]) if blk.get("area_column") is not None else None,
            linearity_enabled=bool(lin.get("enabled", False)),
            linearity_mode=str(lin.get("mode", "inferred")),  # type: ignore[arg-type]
            linearity_substance=str(lin["substance"]) if lin.get("substance") is not None else None,
            linearity_slope=float(lin["slope"]) if lin.get("slope") is not None else None,
            linearity_slope_std_err=float(lin.get("slope_std_err", 0.0)),
            linearity_area_ref=float(lin["area_ref"]) if lin.get("area_ref") is not None else None,
            linearity_area_column=str(lin["area_column"]) if lin.get("area_column") is not None else None,
            drift_enabled=bool(drf.get("enabled", False)),
            drift_method=str(drf.get("method", "linear")),  # type: ignore[arg-type]
            drift_monitor=str(drf["monitor"]) if drf.get("monitor") is not None else None,
            strategy=str(cal.get("strategy", "TwoPointLinear")),  # type: ignore[arg-type]
            use_method_precision=bool(cal.get("use_method_precision", False)),
            elemental_enabled=bool(elm.get("enabled", False)),
            elemental_area_column=str(elm["area_column"]) if elm.get("area_column") is not None else None,
            technique=str(ing.get("technique", "ea_irms")),
            scale=str(ing["scale"]) if ing.get("scale") is not None else None,
            custom_analyte_name=str(ing["custom_analyte_name"]) if ing.get("custom_analyte_name") is not None else None,
            custom_target_column=(
                str(ing["custom_target_column"]) if ing.get("custom_target_column") is not None else None
            ),
            custom_element_symbol=(
                str(ing["custom_element_symbol"]) if ing.get("custom_element_symbol") is not None else None
            ),
            header_row=int(ing.get("header_row", 0)),
            delimiter=str(ing["delimiter"]) if ing.get("delimiter") is not None else None,
            decimal=str(ing.get("decimal", ".")),
            column_map=ing_col_map,
            peak_filter_mode=str(ing.get("peak_filter_mode", "default")),  # type: ignore[arg-type]
            peak_filter_column=str(ing["peak_filter_column"]) if ing.get("peak_filter_column") is not None else None,
            peak_filter_values=pf_vals,
        )

    @classmethod
    def from_toml(cls, filepath: Union[str, Path]) -> "RunRecipe":
        """Loads and validates a RunRecipe from a TOML file."""
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Run recipe TOML file not found: {path}")
        return cls.from_toml_text(path.read_text(encoding="utf-8"), source_name=str(path))

    def apply_to_batch(self, batch: Any, process: bool = True) -> Any:
        """
        Applies this RunRecipe deterministically to an initialized Batch,
        clearing any prior exclusions or stages first.
        """
        for stage_name in list(getattr(batch, "stages", {}).keys()):
            batch.remove_stage(stage_name)
        batch.elemental_calibration_applied = False
        batch.elemental_info = None
        batch._elemental_params = None
        batch.reset_exclusions()

        if self.acquisition_date:
            batch.acquisition_date = self.acquisition_date

        if self.anchors:
            batch.set_anchors(list(self.anchors))
        else:
            batch.anchors = {}
        if self.controls:
            batch.set_controls(list(self.controls))
        else:
            batch.controls = {}
        if self.drift_monitors:
            batch.set_drift_monitors(list(self.drift_monitors))
        else:
            batch.drift_monitors = {}

        if self.exclude_first_k is not None:
            batch.exclude_first_injections(self.exclude_first_k)
        if self.excluded_rows:
            batch.exclude_rows(list(self.excluded_rows))

        if self.memory_enabled:
            batch.apply_memory_correction(
                coefficients=self.memory_coefficients,
                max_injections=self.memory_max_injections,
            )

        if self.blank_mode == "direct":
            batch.apply_blank_correction(
                blank_identifier=self.blank_identifier,
                area_column=self.blank_area_column,
            )
        elif self.blank_mode == "indirect":
            batch.apply_indirect_blank_correction(
                standards=self.indirect_blank_standards,
                area_column=self.blank_area_column,
            )

        if self.linearity_enabled:
            if self.linearity_mode == "manual":
                batch.apply_linearity_correction(
                    slope=self.linearity_slope,
                    area_ref=self.linearity_area_ref,
                    area_column=self.linearity_area_column,
                    slope_std_err=self.linearity_slope_std_err,
                )
            else:
                batch.apply_linearity_correction(
                    substance_name=self.linearity_substance,
                    area_ref=self.linearity_area_ref,
                    area_column=self.linearity_area_column,
                )

        if self.drift_enabled:
            monitor = self.drift_monitor or (self.drift_monitors[0] if self.drift_monitors else "")
            if not monitor:
                raise ValueError(
                    "drift_enabled=True requires `drift_monitor` or at least one entry in `drift_monitors`."
                )
            batch.apply_drift_correction(monitor, method=self.drift_method)

        if self.elemental_enabled:
            batch.calibrate_elemental_composition(area_column=self.elemental_area_column)

        if process and self.anchors:
            batch.process(self.build_strategy(), use_method_precision=self.use_method_precision)

        return batch

    @classmethod
    def from_batch(cls, batch: Any, notes: str = "") -> "RunRecipe":
        """Captures the active configuration and stage parameters of a Batch into a RunRecipe."""
        stages = getattr(batch, "stages", {})

        mem_stage = stages.get("memory")
        memory_enabled = isinstance(mem_stage, MemoryStage)
        memory_coeffs: Optional[List[float]] = None
        memory_max_inj = 3
        if isinstance(mem_stage, MemoryStage):
            memory_coeffs = list(mem_stage.fitted_coefficients) if not mem_stage.is_auto else None
            memory_max_inj = mem_stage.max_injections

        blk_stage = stages.get("blank")
        blank_mode: Literal["none", "direct", "indirect"] = "none"
        blank_identifier: Optional[str] = None
        indirect_stds: List[str] = []
        blank_area_col: Optional[str] = None
        if isinstance(blk_stage, IndirectBlankStage):
            blank_mode = "indirect"
            indirect_stds = list(blk_stage.resolved_standard_names)
            blank_area_col = blk_stage.area_column
        elif isinstance(blk_stage, BlankStage):
            blank_mode = "direct"
            blank_identifier = blk_stage.blank_identifier
            blank_area_col = blk_stage.area_column

        lin_stage = stages.get("linearity")
        linearity_enabled = isinstance(lin_stage, LinearityStage)
        linearity_mode: Literal["inferred", "manual"] = "inferred"
        linearity_sub: Optional[str] = None
        linearity_slope: Optional[float] = None
        linearity_se = 0.0
        linearity_area_ref: Optional[float] = None
        linearity_area_col: Optional[str] = None
        if isinstance(lin_stage, LinearityStage):
            linearity_mode = "manual" if lin_stage.is_direct else "inferred"
            linearity_sub = lin_stage.substance_name
            linearity_slope = lin_stage.slope if lin_stage.is_direct else None
            linearity_se = lin_stage.slope_std_err if lin_stage.is_direct else 0.0
            linearity_area_ref = lin_stage.area_ref
            linearity_area_col = lin_stage.area_column

        drf_stage = stages.get("drift")
        drift_enabled = drf_stage is not None
        drift_method: Literal["linear", "bracketing", "quadratic"] = "linear"
        drift_monitor: Optional[str] = None
        if isinstance(drf_stage, BracketingDriftStage):
            drift_method = "bracketing"
            drift_monitor = drf_stage.resolved_monitor or drf_stage.monitor_name
        elif isinstance(drf_stage, QuadraticDriftStage):
            drift_method = "quadratic"
            drift_monitor = drf_stage.resolved_monitor or drf_stage.monitor_name
        elif isinstance(drf_stage, DriftStage):
            drift_method = "linear"
            drift_monitor = drf_stage.resolved_monitor or drf_stage.monitor_name

        strat_name = type(batch.strategy).__name__ if getattr(batch, "strategy", None) else "TwoPointLinear"
        if strat_name not in STRATEGY_REGISTRY:
            strat_name = "TwoPointLinear"

        elem_params = getattr(batch, "_elemental_params", None) or {}
        return cls(
            system=str(batch.config.target_column).lower(),
            acquisition_date=getattr(batch, "_acquisition_date", None),
            excluded_rows=list(getattr(batch, "excluded_rows_list", [])),
            anchors=list(getattr(batch, "anchors", {}).keys()),
            controls=list(getattr(batch, "controls", {}).keys()),
            drift_monitors=list(getattr(batch, "drift_monitors", {}).keys()),
            memory_enabled=memory_enabled,
            memory_coefficients=memory_coeffs,
            memory_max_injections=memory_max_inj,
            blank_mode=blank_mode,
            blank_identifier=blank_identifier,
            indirect_blank_standards=indirect_stds,
            blank_area_column=blank_area_col,
            linearity_enabled=linearity_enabled,
            linearity_mode=linearity_mode,
            linearity_substance=linearity_sub,
            linearity_slope=linearity_slope,
            linearity_slope_std_err=linearity_se,
            linearity_area_ref=linearity_area_ref,
            linearity_area_column=linearity_area_col,
            drift_enabled=drift_enabled,
            drift_method=drift_method,
            drift_monitor=drift_monitor,
            strategy=strat_name,  # type: ignore[arg-type]
            use_method_precision=bool(getattr(batch, "use_method_precision", False)),
            elemental_enabled=bool(getattr(batch, "elemental_calibration_applied", False)),
            elemental_area_column=elem_params.get("area_column"),
            notes=notes,
        )
