"""
TOML-based laboratory profile loader and SystemConfig override helpers.
"""

import json
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from ..config import SystemConfig, make_peak_filter
from ..models import ReferenceMaterial
from ..standards import scales_compatible
from .ingestion import IngestionSpec, build_config_from_ingestion

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def _toml_literal(value: Any) -> str:
    """Formats a Python scalar or list as a TOML literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_literal(item) for item in value) + "]"
    raise TypeError(f"Unsupported TOML value type: {type(value).__name__}")


_VALID_PEAK_FILTER_MODES = ("default", "none", "values")


@dataclass
class SystemProfileOverride:
    """
    Laboratory-specific overrides for a SystemConfig isotope preset.
    """

    method_precision: Optional[float] = None
    sample_peak_nr: Optional[int] = None
    blank_identifier: Optional[str] = None
    absolute_range: Optional[Tuple[float, float]] = None
    amplitude_column: Optional[str] = None
    scale: Optional[str] = None
    technique: Optional[str] = None
    header_row: Optional[int] = None
    delimiter: Optional[str] = None
    decimal: Optional[str] = None
    column_map: Optional[Dict[str, str]] = None
    peak_filter_mode: Optional[Literal["default", "none", "values"]] = None
    peak_filter_column: Optional[str] = None
    peak_filter_values: Optional[List[Union[int, float, str]]] = None

    def __post_init__(self) -> None:
        if self.method_precision is not None and self.method_precision < 0:
            raise ValueError(f"method_precision cannot be negative (got {self.method_precision}).")
        if self.sample_peak_nr is not None and self.sample_peak_nr < 1:
            raise ValueError(f"sample_peak_nr must be >= 1 (got {self.sample_peak_nr}).")
        if self.header_row is not None and self.header_row < 0:
            raise ValueError(f"header_row cannot be negative (got {self.header_row}).")
        if self.peak_filter_mode is not None and self.peak_filter_mode not in _VALID_PEAK_FILTER_MODES:
            raise ValueError(
                f"Invalid peak_filter_mode '{self.peak_filter_mode}'. Expected one of {_VALID_PEAK_FILTER_MODES}."
            )
        if self.absolute_range is not None:
            if len(self.absolute_range) != 2 or self.absolute_range[0] >= self.absolute_range[1]:
                raise ValueError(
                    f"absolute_range must be a (min, max) tuple with min < max (got {self.absolute_range})."
                )


@dataclass
class LabProfile:
    """
    External laboratory configuration loaded from a TOML profile.

    Encapsulates lab branding, working reference materials, blank identifiers,
    and per-system instrument overrides (method precision, peak numbers, ranges).
    """

    name: str
    short_name: Optional[str] = None
    logo_path: Optional[str] = None
    default_blank_identifier: Optional[str] = None
    standards: List[ReferenceMaterial] = field(default_factory=list)
    systems: Dict[str, SystemProfileOverride] = field(default_factory=dict)
    source_path: Optional[Path] = None

    @classmethod
    def _from_dict(
        cls,
        raw: Dict[str, Any],
        source_label: str,
        base_dir: Optional[Path] = None,
        source_path: Optional[Path] = None,
    ) -> "LabProfile":
        """Validates and constructs a LabProfile from a parsed TOML dictionary."""
        lab_section = raw.get("lab")
        if not isinstance(lab_section, dict) or not str(lab_section.get("name", "")).strip():
            raise ValueError(f"Lab profile '{source_label}' must define a non-empty [lab].name string.")

        name = str(lab_section["name"]).strip()
        short_name_raw = lab_section.get("short_name")
        short_name = str(short_name_raw).strip() if short_name_raw is not None else None

        default_blank_raw = lab_section.get("default_blank_identifier")
        default_blank_identifier = str(default_blank_raw).strip() if default_blank_raw is not None else None

        logo_path: Optional[str] = None
        logo_raw = lab_section.get("logo_path")
        if logo_raw is not None and str(logo_raw).strip():
            logo_candidate = Path(str(logo_raw).strip())
            if not logo_candidate.is_absolute() and base_dir is not None:
                logo_candidate = (base_dir / logo_candidate).resolve()
            logo_path = str(logo_candidate)

        systems: Dict[str, SystemProfileOverride] = {}
        systems_section = raw.get("systems", {})
        if not isinstance(systems_section, dict):
            raise ValueError(f"Lab profile '{source_label}' [systems] section must be a table.")

        for sys_key, sys_cfg in systems_section.items():
            if not isinstance(sys_cfg, dict):
                raise ValueError(f"System override '[systems.{sys_key}]' must be a table.")
            abs_range_raw = sys_cfg.get("absolute_range")
            abs_range: Optional[Tuple[float, float]] = None
            if abs_range_raw is not None:
                if not isinstance(abs_range_raw, (list, tuple)) or len(abs_range_raw) != 2:
                    raise ValueError(
                        f"System '[systems.{sys_key}].absolute_range' must be a 2-element list [min, max]."
                    )
                abs_range = (float(abs_range_raw[0]), float(abs_range_raw[1]))

            blank_id_raw = sys_cfg.get("blank_identifier")
            amp_col_raw = sys_cfg.get("amplitude_column")
            mp_raw = sys_cfg.get("method_precision")
            peak_raw = sys_cfg.get("sample_peak_nr")
            scale_raw = sys_cfg.get("scale")
            tech_raw = sys_cfg.get("technique")
            hdr_raw = sys_cfg.get("header_row")
            delim_raw = sys_cfg.get("delimiter")
            dec_raw = sys_cfg.get("decimal")
            col_map_raw = sys_cfg.get("column_map")
            pf_mode_raw = sys_cfg.get("peak_filter_mode")
            pf_col_raw = sys_cfg.get("peak_filter_column")
            pf_vals_raw = sys_cfg.get("peak_filter_values")

            col_map: Optional[Dict[str, str]] = None
            if col_map_raw is not None:
                if not isinstance(col_map_raw, dict):
                    raise ValueError(f"System '[systems.{sys_key}].column_map' must be a table.")
                col_map = {str(k).strip(): str(v).strip() for k, v in col_map_raw.items() if str(v).strip()}

            pf_vals: Optional[List[Union[int, float, str]]] = None
            if pf_vals_raw is not None:
                if not isinstance(pf_vals_raw, (list, tuple)):
                    raise ValueError(f"System '[systems.{sys_key}].peak_filter_values' must be a list.")
                pf_vals = [
                    v if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v) for v in pf_vals_raw
                ]

            systems[str(sys_key).strip().lower()] = SystemProfileOverride(
                method_precision=float(mp_raw) if mp_raw is not None else None,
                sample_peak_nr=int(peak_raw) if peak_raw is not None else None,
                blank_identifier=str(blank_id_raw).strip() if blank_id_raw is not None else None,
                absolute_range=abs_range,
                amplitude_column=str(amp_col_raw).strip() if amp_col_raw is not None else None,
                scale=str(scale_raw).strip() if scale_raw is not None else None,
                technique=str(tech_raw).strip().lower() if tech_raw is not None else None,
                header_row=int(hdr_raw) if hdr_raw is not None else None,
                delimiter=str(delim_raw) if delim_raw is not None else None,
                decimal=str(dec_raw) if dec_raw is not None else None,
                column_map=col_map,
                peak_filter_mode=str(pf_mode_raw).strip().lower() if pf_mode_raw is not None else None,  # type: ignore[arg-type]
                peak_filter_column=str(pf_col_raw).strip() if pf_col_raw is not None else None,
                peak_filter_values=pf_vals,
            )

        standards: List[ReferenceMaterial] = []
        standards_section = raw.get("standards", [])
        if not isinstance(standards_section, list):
            raise ValueError(f"Lab profile '{source_label}' [[standards]] entries must form an array of tables.")

        for idx, std_cfg in enumerate(standards_section):
            if not isinstance(std_cfg, dict):
                raise ValueError(f"Standard entry #{idx} in '{source_label}' must be a table.")
            for required_key in ("name", "d_true", "u_true"):
                if required_key not in std_cfg:
                    raise ValueError(
                        f"Standard entry #{idx} in '{source_label}' missing required key '{required_key}'."
                    )

            aliases_raw = std_cfg.get("aliases", [])
            aliases = [str(a) for a in aliases_raw] if aliases_raw else []
            mass_frac_raw = std_cfg.get("mass_fraction")
            u_mass_frac_raw = std_cfg.get("u_mass_fraction", 0.0)
            category_raw = std_cfg.get("category", "working")

            standards.append(
                ReferenceMaterial(
                    name=str(std_cfg["name"]),
                    d_true=float(std_cfg["d_true"]),
                    u_true=float(std_cfg["u_true"]),
                    aliases=aliases,
                    target_column=str(std_cfg.get("target_column", "")),
                    mass_fraction=float(mass_frac_raw) if mass_frac_raw is not None else None,
                    u_mass_fraction=float(u_mass_frac_raw),
                    category=str(category_raw) if category_raw is not None else "working",
                    matrix=str(std_cfg["matrix"]) if std_cfg.get("matrix") is not None else None,
                    scale=str(std_cfg["scale"]) if std_cfg.get("scale") is not None else None,
                    citation=str(std_cfg["citation"]) if std_cfg.get("citation") is not None else None,
                    lot=str(std_cfg["lot"]) if std_cfg.get("lot") is not None else None,
                )
            )

        return cls(
            name=name,
            short_name=short_name,
            logo_path=logo_path,
            default_blank_identifier=default_blank_identifier,
            standards=standards,
            systems=systems,
            source_path=source_path,
        )

    @classmethod
    def from_toml_text(cls, content: str, source_name: str = "<string>") -> "LabProfile":
        """Loads and validates a LabProfile directly from a TOML string."""
        raw: Dict[str, Any] = tomllib.loads(content)
        return cls._from_dict(raw, source_label=source_name, base_dir=None, source_path=None)

    @classmethod
    def from_toml(cls, filepath: Union[str, Path]) -> "LabProfile":
        """
        Loads and validates a LabProfile from a TOML file.
        Relative `logo_path` entries are resolved relative to the TOML file's directory.
        """
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Lab profile TOML file not found: {path}")

        with path.open("rb") as f:
            raw: Dict[str, Any] = tomllib.load(f)

        resolved = path.resolve()
        return cls._from_dict(raw, source_label=str(path), base_dir=resolved.parent, source_path=resolved)

    def _resolve_system_override(self, config: SystemConfig) -> Optional[SystemProfileOverride]:
        """Looks up a SystemProfileOverride matching config target_column, name, or element_symbol."""
        candidates = [
            config.target_column.strip().lower(),
            config.name.strip().lower(),
            config.element_symbol.strip().lower(),
        ]
        for key in candidates:
            if key and key in self.systems:
                return self.systems[key]
        return None

    def apply_to_config(self, config: SystemConfig) -> SystemConfig:
        """
        Returns a new SystemConfig with laboratory profile overrides applied.
        Never mutates the input SystemConfig preset.
        """
        override = self._resolve_system_override(config)
        if override is None:
            return replace(config)

        base_cfg = replace(config)
        if override.column_map is not None or override.peak_filter_mode is not None:
            spec = IngestionSpec(
                technique=override.technique or "ea_irms",
                scale=override.scale,
                header_row=override.header_row if override.header_row is not None else 0,
                delimiter=override.delimiter,
                decimal=override.decimal or ".",
                column_map=dict(override.column_map or {}),
                peak_filter_mode=override.peak_filter_mode or "default",
                peak_filter_column=override.peak_filter_column,
                peak_filter_values=list(override.peak_filter_values or []),
            )
            base_cfg = build_config_from_ingestion(
                base_cfg,
                spec,
                method_precision=override.method_precision,
                absolute_range=override.absolute_range,
            )

        updates: Dict[str, Any] = {}
        if override.method_precision is not None:
            updates["method_precision"] = override.method_precision
        if override.absolute_range is not None:
            updates["absolute_range"] = override.absolute_range
        if override.amplitude_column is not None:
            updates["amplitude_column"] = override.amplitude_column
        if override.scale is not None:
            updates["scale"] = override.scale
        if override.sample_peak_nr is not None and override.peak_filter_mode in (None, "default"):
            updates["sample_peak_nr"] = override.sample_peak_nr
            updates["filter_func"] = make_peak_filter(override.sample_peak_nr)

        return replace(base_cfg, **updates) if updates else base_cfg

    def get_blank_identifier(self, target_column: Optional[Union[str, SystemConfig]] = None) -> Optional[str]:
        """Returns system-specific blank identifier if configured, else default_blank_identifier."""
        if isinstance(target_column, SystemConfig):
            override = self._resolve_system_override(target_column)
            if override is not None and override.blank_identifier:
                return override.blank_identifier
        elif isinstance(target_column, str) and target_column.strip():
            override = self.systems.get(target_column.strip().lower())
            if override is not None and override.blank_identifier:
                return override.blank_identifier
        return self.default_blank_identifier

    def get_standards(
        self,
        target_column: Optional[str] = None,
        scale: Optional[str] = None,
    ) -> List[ReferenceMaterial]:
        """Returns profile working standards, optionally filtered by target_column and/or scale."""
        return [
            s
            for s in self.standards
            if (target_column is None or not s.target_column or s.target_column == target_column)
            and scales_compatible(s.scale, scale)
        ]

    def to_toml(self) -> str:
        """Serializes this LabProfile to a human-readable TOML document."""
        lines: List[str] = ["[lab]"]
        lines.append(f"name = {_toml_literal(self.name)}")
        if self.short_name:
            lines.append(f"short_name = {_toml_literal(self.short_name)}")
        if self.default_blank_identifier:
            lines.append(f"default_blank_identifier = {_toml_literal(self.default_blank_identifier)}")
        if self.logo_path:
            lines.append(f"logo_path = {_toml_literal(self.logo_path)}")

        for sys_key, ov in self.systems.items():
            lines.extend(["", f"[systems.{sys_key}]"])
            if ov.technique is not None:
                lines.append(f"technique = {_toml_literal(ov.technique)}")
            if ov.scale is not None:
                lines.append(f"scale = {_toml_literal(ov.scale)}")
            if ov.method_precision is not None:
                lines.append(f"method_precision = {_toml_literal(float(ov.method_precision))}")
            if ov.sample_peak_nr is not None:
                lines.append(f"sample_peak_nr = {_toml_literal(int(ov.sample_peak_nr))}")
            if ov.blank_identifier is not None:
                lines.append(f"blank_identifier = {_toml_literal(ov.blank_identifier)}")
            if ov.absolute_range is not None:
                lines.append(
                    f"absolute_range = {_toml_literal([float(ov.absolute_range[0]), float(ov.absolute_range[1])])}"
                )
            if ov.amplitude_column is not None:
                lines.append(f"amplitude_column = {_toml_literal(ov.amplitude_column)}")
            if ov.header_row is not None and ov.header_row != 0:
                lines.append(f"header_row = {_toml_literal(int(ov.header_row))}")
            if ov.delimiter is not None:
                lines.append(f"delimiter = {_toml_literal(ov.delimiter)}")
            if ov.decimal is not None and ov.decimal != ".":
                lines.append(f"decimal = {_toml_literal(ov.decimal)}")
            if ov.peak_filter_mode is not None and ov.peak_filter_mode != "default":
                lines.append(f"peak_filter_mode = {_toml_literal(ov.peak_filter_mode)}")
            if ov.peak_filter_column is not None:
                lines.append(f"peak_filter_column = {_toml_literal(ov.peak_filter_column)}")
            if ov.peak_filter_values:
                lines.append(f"peak_filter_values = {_toml_literal(list(ov.peak_filter_values))}")
            if ov.column_map:
                lines.extend(["", f"[systems.{sys_key}.column_map]"])
                for role, raw_col in ov.column_map.items():
                    lines.append(f"{role} = {_toml_literal(raw_col)}")

        for std in self.standards:
            lines.extend(["", "[[standards]]"])
            lines.append(f"name = {_toml_literal(std.name)}")
            lines.append(f"d_true = {_toml_literal(float(std.d_true))}")
            lines.append(f"u_true = {_toml_literal(float(std.u_true))}")
            if std.aliases:
                lines.append(f"aliases = {_toml_literal(list(std.aliases))}")
            if std.target_column:
                lines.append(f"target_column = {_toml_literal(std.target_column)}")
            if std.mass_fraction is not None:
                lines.append(f"mass_fraction = {_toml_literal(float(std.mass_fraction))}")
            if std.u_mass_fraction != 0.0:
                lines.append(f"u_mass_fraction = {_toml_literal(float(std.u_mass_fraction))}")
            if std.category:
                lines.append(f"category = {_toml_literal(std.category)}")
            if std.matrix:
                lines.append(f"matrix = {_toml_literal(std.matrix)}")
            if std.scale:
                lines.append(f"scale = {_toml_literal(std.scale)}")
            if std.citation:
                lines.append(f"citation = {_toml_literal(std.citation)}")
            if std.lot:
                lines.append(f"lot = {_toml_literal(std.lot)}")

        return "\n".join(lines) + "\n"

    def save_toml(self, filepath: Union[str, Path]) -> None:
        """Writes this LabProfile to a TOML file."""
        Path(filepath).write_text(self.to_toml(), encoding="utf-8")
