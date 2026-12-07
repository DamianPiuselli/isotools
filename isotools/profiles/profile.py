"""
TOML-based laboratory profile loader and SystemConfig override helpers.
"""

import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from ..config import SystemConfig, make_peak_filter
from ..models import ReferenceMaterial

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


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

    def __post_init__(self) -> None:
        if self.method_precision is not None and self.method_precision < 0:
            raise ValueError(f"method_precision cannot be negative (got {self.method_precision}).")
        if self.sample_peak_nr is not None and self.sample_peak_nr < 1:
            raise ValueError(f"sample_peak_nr must be >= 1 (got {self.sample_peak_nr}).")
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

            systems[str(sys_key).strip().lower()] = SystemProfileOverride(
                method_precision=float(mp_raw) if mp_raw is not None else None,
                sample_peak_nr=int(peak_raw) if peak_raw is not None else None,
                blank_identifier=str(blank_id_raw).strip() if blank_id_raw is not None else None,
                absolute_range=abs_range,
                amplitude_column=str(amp_col_raw).strip() if amp_col_raw is not None else None,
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

        updates: Dict[str, Any] = {}
        if override.method_precision is not None:
            updates["method_precision"] = override.method_precision
        if override.absolute_range is not None:
            updates["absolute_range"] = override.absolute_range
        if override.amplitude_column is not None:
            updates["amplitude_column"] = override.amplitude_column
        if override.sample_peak_nr is not None:
            updates["sample_peak_nr"] = override.sample_peak_nr
            updates["filter_func"] = make_peak_filter(override.sample_peak_nr)

        return replace(config, **updates)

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

    def get_standards(self, target_column: Optional[str] = None) -> List[ReferenceMaterial]:
        """Returns profile working standards, optionally filtered by target_column."""
        if target_column is None:
            return list(self.standards)
        return [s for s in self.standards if not s.target_column or s.target_column == target_column]
