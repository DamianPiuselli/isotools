"""
Smoke tests verifying that every standalone showcase script under `examples/`
executes cleanly into a temporary output directory and generates non-empty reports.
"""

import importlib.util
from pathlib import Path
from typing import Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

SHOWCASE_SCRIPTS = [
    ("dual_isotope_water", REPO_ROOT / "examples" / "dual_isotope_water" / "process_and_report_water.py"),
    ("solid_ea_cn_stoichiometry", REPO_ROOT / "examples" / "solid_ea_cn_stoichiometry" / "run_showcase.py"),
    ("varying_mass_york_and_drift", REPO_ROOT / "examples" / "varying_mass_york_and_drift" / "run_showcase.py"),
    ("sulfur_vcdt_workflow", REPO_ROOT / "examples" / "sulfur_vcdt_workflow" / "run_showcase.py"),
    (
        "longitudinal_qaqc_and_metrology",
        REPO_ROOT / "examples" / "longitudinal_qaqc_and_metrology" / "run_showcase.py",
    ),
]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(f"showcase_{name}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(("name", "script_path"), SHOWCASE_SCRIPTS)
def test_showcase_runs_end_to_end(name: str, script_path: Path, tmp_path: Path):
    assert script_path.exists(), f"Missing showcase script: {script_path}"
    mod = _load_module(name, script_path)
    out_dir = tmp_path / name
    outputs: Dict[str, Path] = mod.run(output_dir=out_dir)

    assert outputs, f"Showcase '{name}' returned no output paths."
    for key, out_path in outputs.items():
        p = Path(out_path)
        assert p.exists(), f"Showcase '{name}' missing output '{key}' at {p}"
        assert p.stat().st_size > 0, f"Showcase '{name}' produced empty output '{key}' at {p}"
