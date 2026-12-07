"""
Unit and integration tests for ReferenceMaterial taxonomy, international-only core
standards, deprecated v0.x shims, and external TOML LabProfile configurations.
"""

import json
import warnings
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

import isotools
from isotools import (
    CARBON_13C,
    INTERNATIONAL_STANDARDS,
    NITROGEN,
    WATER_H,
    WATER_O,
    Batch,
    LabProfile,
    MultiPointLinear,
    ReferenceMaterial,
    SystemConfig,
    SystemProfileOverride,
    get_standard,
)
from isotools import standards as standards_mod
from isotools.standards import DEFAULT_STANDARDS

REPO_ROOT = Path(__file__).resolve().parents[1]
LIH_PROFILE_PATH = REPO_ROOT / "examples" / "profiles" / "lih_profile.toml"
EXAMPLE_PROFILE_PATH = REPO_ROOT / "examples" / "profiles" / "example_lab_profile.toml"
WATER_XLSX = REPO_ROOT / "examples" / "dual_isotope_water" / "synthetic_water_sequence.xlsx"
GOLDEN_SNAPSHOTS_PATH = REPO_ROOT / "tests" / "golden" / "snapshots.json"


def test_reference_material_taxonomy_and_validation() -> None:
    rm = ReferenceMaterial(
        name="LabStd",
        d_true=-12.3,
        u_true=0.15,
        aliases=["LS1"],
        target_column="d13c",
        category=" Working ",
        matrix="sucrose",
        scale="VPDB",
        citation="Internal calibration",
        lot="Lot-A",
    )
    assert rm.category == "working"
    assert rm.matrix == "sucrose"
    assert rm.scale == "VPDB"
    assert rm.citation == "Internal calibration"
    assert rm.lot == "Lot-A"

    with pytest.raises(ValueError, match="Invalid category"):
        ReferenceMaterial("BadCat", 0.0, 0.1, category="custom")


def test_default_standards_are_strictly_international() -> None:
    assert DEFAULT_STANDARDS == INTERNATIONAL_STANDARDS
    assert len(INTERNATIONAL_STANDARDS) > 0
    for std in INTERNATIONAL_STANDARDS:
        assert std.category in {"primary", "secondary"}, f"{std.name} has category={std.category}"
        assert std.scale in {"AIR-N2", "VSMOW-SLAP", "VPDB", "VPDB-LSVEC", "VCDT"}
        assert std.matrix
        assert std.citation

    names = {s.name for s in DEFAULT_STANDARDS}
    for legacy_name in ("Mar_H", "Buenos Aires_H", "Mendoza_H", "Antartida_H", "Benzoic Acid", "Acetanilide_C"):
        assert legacy_name not in names


def test_deprecated_standard_lookup_and_pep562_imports() -> None:
    assert get_standard("Mar_H", target_column="d2h", include_deprecated=False) is None
    assert get_standard("ac benzoico", target_column="d13c", include_deprecated=False) is None
    assert get_standard("Acetanilide", target_column="d15n", include_deprecated=False) is None

    with pytest.warns(DeprecationWarning, match="deprecated"):
        mar_h = get_standard("Mar_H", target_column="d2h", include_deprecated=True)
    assert mar_h is not None and mar_h.name == "Mar_H"

    with pytest.warns(DeprecationWarning, match="deprecated"):
        top_mar_h = isotools.MAR_H
    assert top_mar_h.name == "Mar_H"

    with pytest.warns(DeprecationWarning, match="deprecated"):
        mod_benz = standards_mod.BENZOIC_ACID_C
    assert mod_benz.name == "Benzoic Acid"

    with pytest.raises(AttributeError):
        _ = isotools.DOES_NOT_EXIST_XYZ  # type: ignore[attr-defined]

    with pytest.raises(AttributeError):
        _ = standards_mod.DOES_NOT_EXIST_XYZ  # type: ignore[attr-defined]


def test_load_lih_and_example_toml_profiles() -> None:
    lih = LabProfile.from_toml(LIH_PROFILE_PATH)
    assert lih.name == "Laboratorio de Isotopía Hidrológica (LIH)"
    assert lih.short_name == "LIH"
    assert lih.default_blank_identifier == "bco cap"
    assert lih.logo_path is not None and Path(lih.logo_path).exists()
    assert len(lih.standards) == 11
    assert len(lih.get_standards("d2h")) == 4
    assert lih.get_blank_identifier("d15n") == "bco cap"

    example = LabProfile.from_toml(EXAMPLE_PROFILE_PATH)
    assert example.name == "Example Stable Isotope Laboratory"
    assert example.default_blank_identifier == "Tin_Blank"
    assert len(example.standards) == 2
    assert example.standards[0].lot == "Batch-2025-01"


def test_profile_apply_to_config_is_non_destructive(tmp_path: Path) -> None:
    toml_file = tmp_path / "custom.toml"
    toml_file.write_text(
        """
[lab]
name = "Test Lab"
default_blank_identifier = "TinBlank"

[systems.d15n]
method_precision = 0.09
sample_peak_nr = 5
absolute_range = [-10.0, 30.0]
amplitude_column = "amp_29"
""",
        encoding="utf-8",
    )
    profile = LabProfile.from_toml(toml_file)

    orig_precision = NITROGEN.method_precision
    orig_range = NITROGEN.absolute_range
    orig_amp = NITROGEN.amplitude_column
    orig_filter = NITROGEN.filter_func

    custom_cfg: SystemConfig = profile.apply_to_config(NITROGEN)
    assert custom_cfg is not NITROGEN
    assert custom_cfg.method_precision == pytest.approx(0.09)
    assert custom_cfg.absolute_range == (-10.0, 30.0)
    assert custom_cfg.amplitude_column == "amp_29"

    df = pd.DataFrame({"peak_nr": [2, 5], "d15n": [1.0, 2.0]})
    filtered = custom_cfg.filter_func(df)
    assert list(filtered["peak_nr"]) == [5]

    # Global preset must remain untouched
    assert NITROGEN.method_precision == orig_precision
    assert NITROGEN.absolute_range == orig_range
    assert NITROGEN.amplitude_column == orig_amp
    assert NITROGEN.filter_func is orig_filter


def test_profile_validation_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        LabProfile.from_toml(tmp_path / "missing.toml")

    bad_name = tmp_path / "bad_name.toml"
    bad_name.write_text("[lab]\nshort_name = 'X'\n", encoding="utf-8")
    with pytest.raises(ValueError, match="\\[lab\\]\\.name"):
        LabProfile.from_toml(bad_name)

    bad_std = tmp_path / "bad_std.toml"
    bad_std.write_text('[lab]\nname = "L"\n\n[[standards]]\nname = "S1"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="missing required key"):
        LabProfile.from_toml(bad_std)

    with pytest.raises(ValueError, match="method_precision"):
        SystemProfileOverride(method_precision=-0.1)
    with pytest.raises(ValueError, match="sample_peak_nr"):
        SystemProfileOverride(sample_peak_nr=0)
    with pytest.raises(ValueError, match="absolute_range"):
        SystemProfileOverride(absolute_range=(10.0, 5.0))


def test_batch_with_profile_blank_branding_and_excel_parameters(tmp_path: Path) -> None:
    profile = LabProfile.from_toml(LIH_PROFILE_PATH)
    df = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "bco cap", "Peak Nr": 3, "d 13C/12C": -28.0, "Area 44": 1.5, "Ampl 44": 150},
            {"Row": 2, "Identifier 1": "bco cap", "Peak Nr": 3, "d 13C/12C": -28.2, "Area 44": 1.5, "Ampl 44": 150},
            {
                "Row": 3,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "d 13C/12C": -28.8,
                "Area 44": 40.0,
                "Ampl 44": 2000,
            },
            {
                "Row": 4,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "d 13C/12C": -28.7,
                "Area 44": 41.0,
                "Ampl 44": 2050,
            },
            {"Row": 5, "Identifier 1": "8541", "Peak Nr": 3, "d 13C/12C": -16.1, "Area 44": 42.0, "Ampl 44": 2100},
            {"Row": 6, "Identifier 1": "8541", "Peak Nr": 3, "d 13C/12C": -16.0, "Area 44": 43.0, "Ampl 44": 2150},
            {"Row": 7, "Identifier 1": "SampleA", "Peak Nr": 3, "d 13C/12C": -22.0, "Area 44": 38.0, "Ampl 44": 1900},
            {"Row": 8, "Identifier 1": "SampleA", "Peak Nr": 3, "d 13C/12C": -22.1, "Area 44": 39.0, "Ampl 44": 1950},
        ]
    )
    xlsx_in = tmp_path / "carbon_profile.xlsx"
    df.to_excel(xlsx_in, index=False)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)
        batch = Batch(str(xlsx_in), CARBON_13C, profile=profile)
        batch.set_anchors(["NIST8541", "Benzoic Acid"])
        batch.apply_blank_correction()
        batch.process(MultiPointLinear())

    dep_warnings = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert dep_warnings == []
    assert batch.blank_info is not None and batch.blank_info["identifier"] == "bco cap"

    html_out = tmp_path / "profile_report.html"
    batch.save_html_report(str(html_out))
    html_text = html_out.read_text(encoding="utf-8")
    assert "Laboratorio de Isotopía Hidrológica (LIH)" in html_text
    assert "data:image/jpeg;base64," in html_text

    xlsx_out = tmp_path / "profile_report.xlsx"
    batch.save_report(str(xlsx_out))
    wb = openpyxl.load_workbook(xlsx_out)
    params_rows = {row[0]: row[1] for row in wb["Parameters"].iter_rows(min_row=2, values_only=True)}
    assert params_rows["Lab Profile"] == "Laboratorio de Isotopía Hidrológica (LIH)"


def test_apply_blank_correction_default_fallback_warns_without_profile(tmp_path: Path) -> None:
    df = pd.DataFrame(
        [
            {"Row": 1, "Identifier 1": "bco cap", "Peak Nr": 3, "d 13C/12C": -28.0, "Area 44": 1.5, "Ampl 44": 150},
            {"Row": 2, "Identifier 1": "8541", "Peak Nr": 3, "d 13C/12C": -16.0, "Area 44": 40.0, "Ampl 44": 2000},
        ]
    )
    xlsx_in = tmp_path / "carbon_fallback.xlsx"
    df.to_excel(xlsx_in, index=False)

    batch = Batch(str(xlsx_in), CARBON_13C)
    with pytest.warns(DeprecationWarning, match="bco cap"):
        batch.apply_blank_correction()
    assert batch.blank_info is not None and batch.blank_info["identifier"] == "bco cap"


def test_water_pipelines_with_lih_profile_match_golden_without_deprecation() -> None:
    from tests.golden.test_golden_pipelines import _assert_nested_approx, _extract_snapshot

    with open(GOLDEN_SNAPSHOTS_PATH, encoding="utf-8") as f:
        snapshots = json.load(f)

    profile = LabProfile.from_toml(LIH_PROFILE_PATH)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)

        b_h = Batch(str(WATER_XLSX), WATER_H, sheet_name="2H.wke", profile=profile)
        b_h.set_drift_monitors(["Buenos Aires_H"])
        b_h.apply_drift_correction("Buenos Aires_H")
        b_h.exclude_rows([22, 30])
        b_h.set_anchors(["Mar_H", "Buenos Aires_H", "Mendoza_H", "Antartida_H"])
        b_h.process(MultiPointLinear())

        b_o = Batch(str(WATER_XLSX), WATER_O, sheet_name="18O.wke", profile=profile)
        b_o.set_drift_monitors(["Buenos Aires_O"])
        b_o.apply_drift_correction("Buenos Aires_O")
        b_o.exclude_rows([16])
        b_o.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])
        b_o.process(MultiPointLinear())

    dep_warnings = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert dep_warnings == []

    _assert_nested_approx(_extract_snapshot(b_h), snapshots["water_2h"], "water_2h_profile")
    _assert_nested_approx(_extract_snapshot(b_o), snapshots["water_18o"], "water_18o_profile")


def test_profile_get_blank_identifier_resolves_element_and_name_keys() -> None:
    prof = LabProfile(
        name="ElemKeyLab",
        systems={"n": SystemProfileOverride(method_precision=0.08, blank_identifier="TinBlank")},
    )
    cfg = prof.apply_to_config(NITROGEN)
    assert cfg.method_precision == pytest.approx(0.08)
    assert prof.get_blank_identifier(cfg) == "TinBlank"
