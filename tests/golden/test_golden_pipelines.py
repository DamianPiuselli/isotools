"""Golden numerical regression tests freezing v0.1.0 pipeline outputs."""

import json
from pathlib import Path
from typing import Any, Dict

import pandas as pd
import pytest

from isotools import (
    CARBON_13C,
    NITROGEN,
    WATER_H,
    WATER_O,
    Batch,
    MultiPointLinear,
    TwoPointLinear,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WATER_XLSX = REPO_ROOT / "examples" / "dual_isotope_water" / "synthetic_water_sequence.xlsx"
SNAPSHOTS_PATH = Path(__file__).resolve().parent / "snapshots.json"

BUDGET_COLS = [
    "combined_uncertainty",
    "pct_measurement",
    "pct_anchors",
    "pct_blank",
    "pct_linearity",
    "pct_drift",
    "u_blank",
    "u_linearity",
    "u_drift",
]


def _df_to_records(df: pd.DataFrame) -> Dict[str, Dict[str, Any]]:
    """Converts a DataFrame indexed by group/sample name into JSON-serializable nested dicts."""
    out: Dict[str, Dict[str, Any]] = {}
    for idx, row in df.iterrows():
        rec: Dict[str, Any] = {}
        for col, val in row.items():
            if pd.isna(val):
                rec[str(col)] = None
            elif isinstance(val, (bool,)):
                rec[str(col)] = bool(val)
            elif hasattr(val, "item"):
                rec[str(col)] = val.item()
            else:
                rec[str(col)] = val
        out[str(idx)] = rec
    return out


def _extract_snapshot(batch: Batch) -> Dict[str, Any]:
    """Extracts full-precision report, budget, QAQC, and parameter metrics from a processed Batch."""
    report_df = batch.get_report(round_decimals=None, include_expanded=False)
    budget_cols = [c for c in BUDGET_COLS if c in batch.summary.columns]
    budget_df = batch.summary[budget_cols]
    qaqc_df = batch.get_qaqc(round_decimals=None)

    params: Dict[str, Any] = {
        "strategy_name": type(batch.strategy).__name__,
        "slope": float(batch.strategy.slope),
        "intercept": float(batch.strategy.intercept),
        "r_squared": float(batch.strategy.r_squared),
    }
    if hasattr(batch.strategy, "residual_std_err"):
        params["residual_std_err"] = float(batch.strategy.residual_std_err)
        params["reduced_chi_squared"] = float(batch.strategy.reduced_chi_squared)
        params["lack_of_fit_pvalue"] = float(batch.strategy.lack_of_fit_pvalue)

    if batch.blank_correction_applied and batch.blank_info:
        params["blank_mean_area"] = float(batch.blank_info["mean_area"])
        params["blank_mean_delta"] = float(batch.blank_info["mean_delta"])
    if batch.linearity_correction_applied:
        params["linearity_slope"] = float(batch.linearity_slope)
        params["linearity_std_err"] = float(batch.linearity_std_err)
    if batch.drift_correction_applied:
        params["drift_slope"] = float(batch.drift_slope)
        params["drift_std_err"] = float(batch.drift_std_err)
    if batch.elemental_calibration_applied and batch.elemental_info:
        params["elemental_k_factor"] = float(batch.elemental_info["k_factor"])
        params["elemental_rel_u_k"] = float(batch.elemental_info["rel_u_k"])

    return {
        "report": _df_to_records(report_df),
        "budget": _df_to_records(budget_df),
        "qaqc": _df_to_records(qaqc_df) if not qaqc_df.empty else {},
        "params": params,
    }


def _build_water_2h() -> Batch:
    batch = Batch(str(WATER_XLSX), WATER_H, sheet_name="2H.wke")
    batch.set_drift_monitors(["Buenos Aires_H"])
    batch.apply_drift_correction("Buenos Aires_H")
    batch.exclude_rows([22, 30])
    batch.set_anchors(["Mar_H", "Buenos Aires_H", "Mendoza_H", "Antartida_H"])
    batch.process(MultiPointLinear())
    return batch


def _build_water_18o() -> Batch:
    batch = Batch(str(WATER_XLSX), WATER_O, sheet_name="18O.wke")
    batch.set_drift_monitors(["Buenos Aires_O"])
    batch.apply_drift_correction("Buenos Aires_O")
    batch.exclude_rows([16])
    batch.set_anchors(["Mar_O", "Buenos Aires_O", "Mendoza_O", "Antartida_O"])
    batch.process(MultiPointLinear())
    return batch


def _build_nitrogen_twopoint_elemental(tmp_path: Path) -> Batch:
    df = pd.DataFrame(
        [
            {
                "Row": 1,
                "Identifier 1": "USGS32",
                "Peak Nr": 2,
                "Amount": 0.50,
                "d 15N/14N": 176.50,
                "Ampl 28": 3200,
                "Area 28": 28.80,
            },
            {
                "Row": 2,
                "Identifier 1": "USGS32",
                "Peak Nr": 2,
                "Amount": 0.52,
                "d 15N/14N": 176.70,
                "Ampl 28": 3328,
                "Area 28": 29.95,
            },
            {
                "Row": 3,
                "Identifier 1": "USGS34",
                "Peak Nr": 2,
                "Amount": 0.50,
                "d 15N/14N": -1.70,
                "Ampl 28": 3180,
                "Area 28": 28.75,
            },
            {
                "Row": 4,
                "Identifier 1": "USGS34",
                "Peak Nr": 2,
                "Amount": 0.48,
                "d 15N/14N": -1.90,
                "Ampl 28": 3050,
                "Area 28": 27.60,
            },
            {
                "Row": 5,
                "Identifier 1": "USGS35",
                "Peak Nr": 2,
                "Amount": 0.45,
                "d 15N/14N": 2.68,
                "Ampl 28": 3400,
                "Area 28": 30.80,
            },
            {
                "Row": 6,
                "Identifier 1": "USGS35",
                "Peak Nr": 2,
                "Amount": 0.46,
                "d 15N/14N": 2.74,
                "Ampl 28": 3470,
                "Area 28": 31.48,
            },
            {
                "Row": 7,
                "Identifier 1": "Sample_N1",
                "Peak Nr": 2,
                "Amount": 1.20,
                "d 15N/14N": 12.10,
                "Ampl 28": 3100,
                "Area 28": 27.90,
            },
            {
                "Row": 8,
                "Identifier 1": "Sample_N1",
                "Peak Nr": 2,
                "Amount": 1.25,
                "d 15N/14N": 12.35,
                "Ampl 28": 3230,
                "Area 28": 29.10,
            },
            {
                "Row": 9,
                "Identifier 1": "Sample_N2",
                "Peak Nr": 2,
                "Amount": 1.50,
                "d 15N/14N": 44.20,
                "Ampl 28": 3000,
                "Area 28": 27.00,
            },
        ]
    )
    xlsx_path = tmp_path / "nitrogen_seq.xlsx"
    df.to_excel(xlsx_path, index=False)

    batch = Batch(str(xlsx_path), NITROGEN)
    batch.set_anchors(["USGS32", "USGS34"])
    batch.set_controls(["USGS35"])
    batch.calibrate_elemental_composition()
    batch.process(TwoPointLinear())
    return batch


def _build_carbon_full_canonical(tmp_path: Path) -> Batch:
    df = pd.DataFrame(
        [
            {
                "Row": 1,
                "Identifier 1": "bco cap",
                "Peak Nr": 3,
                "Amount": 0.0,
                "d 13C/12C": -28.10,
                "Ampl 44": 150,
                "Area 44": 1.50,
            },
            {
                "Row": 2,
                "Identifier 1": "bco cap",
                "Peak Nr": 3,
                "Amount": 0.0,
                "d 13C/12C": -27.90,
                "Ampl 44": 155,
                "Area 44": 1.54,
            },
            {
                "Row": 3,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "Amount": 0.10,
                "d 13C/12C": -28.05,
                "Ampl 44": 1000,
                "Area 44": 20.0,
            },
            {
                "Row": 4,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "Amount": 0.25,
                "d 13C/12C": -28.50,
                "Ampl 44": 2500,
                "Area 44": 50.0,
            },
            {
                "Row": 5,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "Amount": 0.45,
                "d 13C/12C": -29.02,
                "Ampl 44": 4500,
                "Area 44": 90.0,
            },
            {
                "Row": 6,
                "Identifier 1": "ac benzoico",
                "Peak Nr": 3,
                "Amount": 0.60,
                "d 13C/12C": -29.40,
                "Ampl 44": 6000,
                "Area 44": 120.0,
            },
            {
                "Row": 7,
                "Identifier 1": "8541",
                "Peak Nr": 3,
                "Amount": 0.15,
                "d 13C/12C": -16.40,
                "Ampl 44": 2200,
                "Area 44": 44.0,
            },
            {
                "Row": 8,
                "Identifier 1": "IAEA-CH-6",
                "Peak Nr": 3,
                "Amount": 0.35,
                "d 13C/12C": -10.95,
                "Ampl 44": 2150,
                "Area 44": 43.0,
            },
            {
                "Row": 9,
                "Identifier 1": "USGS40",
                "Peak Nr": 3,
                "Amount": 0.36,
                "d 13C/12C": -26.45,
                "Ampl 44": 2160,
                "Area 44": 43.2,
            },
            {
                "Row": 10,
                "Identifier 1": "Sample_C1",
                "Peak Nr": 3,
                "Amount": 0.50,
                "d 13C/12C": -22.30,
                "Ampl 44": 2100,
                "Area 44": 42.0,
            },
            {
                "Row": 11,
                "Identifier 1": "8541",
                "Peak Nr": 3,
                "Amount": 0.15,
                "d 13C/12C": -16.12,
                "Ampl 44": 2220,
                "Area 44": 44.4,
            },
            {
                "Row": 12,
                "Identifier 1": "Sample_C1",
                "Peak Nr": 3,
                "Amount": 0.51,
                "d 13C/12C": -22.10,
                "Ampl 44": 2140,
                "Area 44": 42.8,
            },
            {
                "Row": 13,
                "Identifier 1": "Sample_C2",
                "Peak Nr": 3,
                "Amount": 0.48,
                "d 13C/12C": -14.20,
                "Ampl 44": 2050,
                "Area 44": 41.0,
            },
            {
                "Row": 14,
                "Identifier 1": "Sample_C2",
                "Peak Nr": 3,
                "Amount": 0.49,
                "d 13C/12C": -14.05,
                "Ampl 44": 2090,
                "Area 44": 41.8,
            },
            {
                "Row": 15,
                "Identifier 1": "USGS40",
                "Peak Nr": 3,
                "Amount": 0.36,
                "d 13C/12C": -25.95,
                "Ampl 44": 2180,
                "Area 44": 43.6,
            },
            {
                "Row": 16,
                "Identifier 1": "IAEA-CH-6",
                "Peak Nr": 3,
                "Amount": 0.35,
                "d 13C/12C": -10.35,
                "Ampl 44": 2170,
                "Area 44": 43.4,
            },
            {
                "Row": 17,
                "Identifier 1": "8541",
                "Peak Nr": 3,
                "Amount": 0.15,
                "d 13C/12C": -15.70,
                "Ampl 44": 2210,
                "Area 44": 44.2,
            },
        ]
    )
    xlsx_path = tmp_path / "carbon_seq.xlsx"
    df.to_excel(xlsx_path, index=False)

    batch = Batch(str(xlsx_path), CARBON_13C)
    batch.set_anchors(["NIST8541", "IAEA-CH-6"])
    batch.set_controls(["USGS40_C"])
    batch.set_drift_monitors(["NIST8541"])
    batch.apply_blank_correction("bco cap")
    batch.apply_linearity_correction(substance_name="ac benzoico")
    batch.apply_drift_correction("NIST8541")
    batch.calibrate_elemental_composition()
    batch.process(TwoPointLinear())
    return batch


def _assert_nested_approx(actual: Any, expected: Any, path: str = "root") -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict), f"Expected dict at {path}"
        assert set(actual.keys()) == set(expected.keys()), f"Key mismatch at {path}"
        for k in expected:
            _assert_nested_approx(actual[k], expected[k], f"{path}.{k}")
    elif isinstance(expected, bool) or expected is None or isinstance(expected, str):
        assert actual == expected, f"Value mismatch at {path}: {actual!r} != {expected!r}"
    elif isinstance(expected, (int, float)):
        assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12), (
            f"Float mismatch at {path}: {actual!r} != {expected!r}"
        )
    else:
        assert actual == expected, f"Mismatch at {path}"


def generate_snapshots(tmp_path: Path) -> Dict[str, Any]:
    """Generates golden numerical snapshots from the current pipeline."""
    return {
        "water_2h": _extract_snapshot(_build_water_2h()),
        "water_18o": _extract_snapshot(_build_water_18o()),
        "nitrogen_twopoint_elemental": _extract_snapshot(_build_nitrogen_twopoint_elemental(tmp_path)),
        "carbon_full_canonical": _extract_snapshot(_build_carbon_full_canonical(tmp_path)),
    }


@pytest.fixture(scope="module")
def golden_snapshots() -> Dict[str, Any]:
    with open(SNAPSHOTS_PATH, encoding="utf-8") as f:
        return json.load(f)


def test_golden_water_2h(golden_snapshots: Dict[str, Any]) -> None:
    actual = _extract_snapshot(_build_water_2h())
    _assert_nested_approx(actual, golden_snapshots["water_2h"], "water_2h")


def test_golden_water_18o(golden_snapshots: Dict[str, Any]) -> None:
    actual = _extract_snapshot(_build_water_18o())
    _assert_nested_approx(actual, golden_snapshots["water_18o"], "water_18o")


def test_golden_nitrogen_twopoint_elemental(golden_snapshots: Dict[str, Any], tmp_path: Path) -> None:
    actual = _extract_snapshot(_build_nitrogen_twopoint_elemental(tmp_path))
    _assert_nested_approx(actual, golden_snapshots["nitrogen_twopoint_elemental"], "nitrogen_twopoint_elemental")


def test_golden_carbon_full_canonical(golden_snapshots: Dict[str, Any], tmp_path: Path) -> None:
    actual = _extract_snapshot(_build_carbon_full_canonical(tmp_path))
    _assert_nested_approx(actual, golden_snapshots["carbon_full_canonical"], "carbon_full_canonical")
