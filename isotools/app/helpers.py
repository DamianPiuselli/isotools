"""
Pure-Python workbench helpers for the interactive IRMS app (zero Streamlit dependency).
Provides in-memory I/O, contextual analyst action cues, Plotly diagnostics, and demos.
"""

import importlib.resources
import io
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import stats as sp_stats

from ..config import SystemConfig
from ..core import Batch
from ..models import ReferenceMaterial
from ..pipeline.blank import BlankStage
from ..pipeline.memory import MemoryStage
from ..profiles.profile import LabProfile
from ..profiles.recipe import RunRecipe
from ..standards import DEFAULT_STANDARDS, get_standard, scales_compatible

SYSTEM_LABELS: Dict[str, str] = {
    "d15n": "Nitrogen (δ15N)",
    "d13c": "Carbon (δ13C)",
    "d2h": "Hydrogen (δ2H)",
    "d18o": "Oxygen (δ18O)",
    "d34s": "Sulfur (δ34S)",
    "custom": "Custom Analyte…",
}


def list_excel_sheets(data: bytes, filename: str) -> List[str]:
    """Returns worksheet names for .xls/.xlsx payloads, or [] for CSV/TSV."""
    suffix = Path(filename).suffix.lower()
    if suffix not in {".xlsx", ".xls", ".xlsm"}:
        return []
    xl = pd.ExcelFile(io.BytesIO(data))
    return [str(s) for s in xl.sheet_names]


def load_batch_from_bytes(
    data: bytes,
    filename: str,
    config: SystemConfig,
    sheet_name: Union[int, str] = 0,
    profile: Optional[LabProfile] = None,
    *,
    header_row: int = 0,
    delimiter: Optional[str] = None,
    decimal: str = ".",
    custom_standards: Optional[List[ReferenceMaterial]] = None,
) -> Batch:
    """Loads a Batch from raw uploaded file bytes while preserving the original filename."""
    safe_name = Path(filename).name or "sequence.csv"
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / safe_name
        tmp_path.write_bytes(data)
        batch = Batch(
            str(tmp_path),
            config,
            sheet_name=sheet_name,
            custom_standards=custom_standards,
            profile=profile,
            header_row=header_row,
            delimiter=delimiter,
            decimal=decimal,
        )
    batch.filepath = safe_name
    return batch


def detect_known_standards(batch: Batch) -> List[str]:
    """
    Scans `batch.replicates['sample_name']` and returns deduplicated canonical names
    matching certified international RMs (on a compatible scale) or profile/custom standards.
    """
    if "sample_name" not in batch.replicates.columns:
        return []
    active_scale = batch.config.scale.strip() if getattr(batch.config, "scale", "") else None
    found: List[str] = []
    seen: set[str] = set()
    for raw_name in batch.replicates["sample_name"].dropna().astype(str).unique():
        std = get_standard(
            raw_name,
            target_column=batch.config.target_column,
            custom_standards=batch.custom_standards,
            include_deprecated=False,
            scale=active_scale,
        )
        if std is not None and std.name not in seen:
            seen.add(std.name)
            found.append(std.name)
    return sorted(found)


def build_demo_sequence_bytes(
    demo_key: Literal["nitrogen_ea", "water_o18", "carbonate_gasbench"] = "nitrogen_ea",
) -> Tuple[str, bytes, RunRecipe]:
    """
    Builds a realistic in-memory demo sequence CSV plus a suggested RunRecipe
    so analysts can explore alerts, action cues, and uncertainty budgets immediately.
    """
    if demo_key == "nitrogen_ea":
        # EA-IRMS d15N with empty-capsule Tin_Blank, consecutive linearity block (IAEA-600),
        # spaced drift monitor (USGS40), %N calibration, and 1 replicate flyer (row 13)
        b_area, b_delta = 0.45, -3.5
        drift_slope = 0.055
        lin_slope, a_ref = 0.050, 16.0
        k_n = 0.0020  # mg N / (V s)
        rows_spec = [
            ("Tin_Blank", b_delta, 0.0, b_area),
            ("Tin_Blank", b_delta, 0.0, b_area + 0.02),
            ("Tin_Blank", b_delta, 0.0, b_area - 0.02),
            ("USGS40", -4.52, 0.25, 0.0952),
            ("USGS40", -4.52, 0.26, 0.0952),
            ("IAEA-600", 1.00, 0.05, 0.2885),
            ("IAEA-600", 1.00, 0.10, 0.2885),
            ("IAEA-600", 1.00, 0.15, 0.2885),
            ("IAEA-600", 1.00, 0.20, 0.2885),
            ("USGS41a", 47.55, 0.25, 0.0952),
            ("Soil_Forest_01", 3.40, 2.10, 0.0035),
            ("Soil_Forest_01", 3.40, 2.15, 0.0035),
            ("Soil_Forest_01", 3.40, 2.05, 0.0035),  # row 13: deliberate flyer
            ("USGS40", -4.52, 0.25, 0.0952),
            ("USGS41a", 47.55, 0.24, 0.0952),
            ("Soil_Estuary_02", 8.85, 2.60, 0.0024),
            ("Soil_Estuary_02", 8.85, 2.55, 0.0024),
            ("Soil_Estuary_02", 8.85, 2.65, 0.0024),
            ("USGS40", -4.52, 0.25, 0.0952),
        ]
        records: List[Dict[str, Any]] = []
        for idx, (sname, d_true, amt, mass_frac) in enumerate(rows_spec, start=1):
            if sname == "Tin_Blank":
                a_raw = mass_frac
                d_meas = d_true
            else:
                a_net = (amt * mass_frac) / k_n
                a_raw = a_net + b_area
                d_pre = 1.01 * d_true - 0.6 + drift_slope * idx + lin_slope * (a_raw - a_ref)
                d_meas = (a_net * d_pre + b_area * b_delta) / a_raw
                if idx == 13:
                    d_meas += 2.2  # Deliberate flyer on Soil_Forest_01 rep 3 for triage demo
            records.append(
                {
                    "Row": idx,
                    "Identifier 1": sname,
                    "Peak Nr": 2,
                    "Amount": amt,
                    "d 15N/14N": round(d_meas, 4),
                    "Area 28": round(a_raw, 4),
                    "Ampl 28": round(a_raw * 110.0, 1),
                }
            )
        csv_bytes = pd.DataFrame(records).to_csv(index=False).encode("utf-8")
        recipe = RunRecipe(
            system="d15n",
            excluded_rows=[13],
            anchors=["USGS40_N", "USGS41a_N"],
            controls=["IAEA-600_N"],
            drift_monitors=["USGS40_N"],
            blank_mode="direct",
            blank_identifier="Tin_Blank",
            linearity_enabled=True,
            linearity_mode="inferred",
            linearity_substance="IAEA-600_N",
            drift_enabled=True,
            drift_method="linear",
            drift_monitor="USGS40_N",
            strategy="TwoPointLinear",
            elemental_enabled=True,
            notes="Demo EA-IRMS 15N run (row 13 replicate flyer excluded).",
        )
        return "demo_nitrogen_ea.csv", csv_bytes, recipe

    if demo_key == "water_o18":
        # Water d18O with 5-injection blocks, 5% memory carryover, and mild linear drift
        blocks = [
            ("VSMOW2", 0.0, 5),
            ("SLAP2", -55.5, 5),
            ("GISP", -24.76, 5),
            ("River_Sample_A", -7.80, 5),
            ("Glacier_Sample_B", -18.40, 5),
            ("VSMOW2", 0.0, 5),
        ]
        m1 = 0.055
        drift_slope = 0.015
        records = []
        row_idx = 0
        prev_true: Optional[float] = None
        for name, d_true, count in blocks:
            for j in range(count):
                row_idx += 1
                d_eff = d_true if (prev_true is None or j > 0) else ((1.0 - m1) * d_true + m1 * prev_true)
                d_meas = 1.015 * d_eff + 0.4 + drift_slope * row_idx
                records.append(
                    {
                        "Row": row_idx,
                        "Identifier 1": name,
                        "Peak Nr": 4,
                        "d 18O/16O": round(d_meas, 4),
                        "Area 28": 45.0,
                        "Ampl 28": 4050.0,
                    }
                )
            prev_true = d_true
        csv_bytes = pd.DataFrame(records).to_csv(index=False).encode("utf-8")
        recipe = RunRecipe(
            system="d18o",
            technique="tcea_irms",
            scale="VSMOW-SLAP",
            exclude_first_k=1,
            anchors=["VSMOW2_O", "SLAP2_O"],
            controls=["GISP_O"],
            drift_monitors=["VSMOW2_O"],
            memory_enabled=False,
            drift_enabled=True,
            drift_method="linear",
            drift_monitor="VSMOW2_O",
            strategy="TwoPointLinear",
            notes="Demo Water 18O sequence (first injection excluded per vial).",
        )
        return "demo_water_o18.csv", csv_bytes, recipe

    if demo_key == "carbonate_gasbench":
        # GasBench-II carbonate d18O vs. VPDB with 2 preamble lines, non-Isodat headers,
        # no Row column, 5 peaks per vial (target Peak == 5), and mild linear drift.
        vials = [
            ("NBS19", -2.20),
            ("NBS18", -23.20),
            ("IAEA-603", -2.37),
            ("Calcite_Core_A", -6.45),
            ("Calcite_Core_A", -6.50),
            ("NBS19", -2.20),
            ("Calcite_Core_B", -14.80),
            ("Calcite_Core_B", -14.75),
            ("NBS18", -23.20),
            ("NBS19", -2.20),
        ]
        records = []
        drift_slope = 0.025
        for vial_idx, (sname, d_true) in enumerate(vials, start=1):
            for peak in (1, 2, 3, 4, 5):
                # Peaks 1..4 represent ref gas pulses / flush peaks; Peak 5 is sample CO2
                if peak < 5:
                    d_raw = -0.10 if peak <= 3 else d_true * 0.85
                    amp = 4200.0
                    area = 38.0
                else:
                    d_raw = 0.985 * d_true - 1.15 + drift_slope * vial_idx
                    amp = 3150.0 + (vial_idx % 3) * 80.0
                    area = 29.5 + (vial_idx % 3) * 0.7
                records.append(
                    {
                        "Sample ID": sname,
                        "Peak": peak,
                        "d18O_raw": round(d_raw, 4),
                        "Total Area": round(area, 3),
                        "Signal_44": round(amp, 1),
                    }
                )
        preamble = "Instrument: GasBench-II Carbonate Sequence\nAcid Bath: 70C\n"
        csv_body = pd.DataFrame(records).to_csv(index=False)
        csv_bytes = (preamble + csv_body).encode("utf-8")
        recipe = RunRecipe(
            system="d18o",
            technique="gasbench",
            scale="VPDB",
            header_row=2,
            column_map={
                "sample_name": "Sample ID",
                "peak_nr": "Peak",
                "raw_delta": "d18O_raw",
                "area": "Total Area",
                "amplitude": "Signal_44",
            },
            peak_filter_mode="values",
            peak_filter_column="Peak",
            peak_filter_values=[5],
            anchors=["NBS19_O", "NBS18_O"],
            controls=["IAEA-603_O"],
            drift_monitors=["NBS19_O"],
            drift_enabled=True,
            drift_method="linear",
            drift_monitor="NBS19_O",
            strategy="TwoPointLinear",
            notes="Demo GasBench-II Carbonate d18O vs VPDB (preamble=2, Peak=5).",
        )
        return "demo_carbonate_gasbench.csv", csv_bytes, recipe

    raise ValueError(f"Unknown demo_key '{demo_key}'.")


def _resolve_monitor_series(batch: Batch, monitor_name: str, y_col: str) -> pd.DataFrame:
    """Returns non-excluded rows matching `monitor_name` via registry aliases or exact string match."""
    valid = batch.replicates[~batch.replicates["excluded"]].copy()
    reg = {**batch.anchors, **batch.controls, **batch.drift_monitors}
    can = batch.get_canonical_name(monitor_name, reg)
    if can and can in reg:
        mask = valid["sample_name"].apply(reg[can].matches)
    else:
        std_obj = get_standard(
            monitor_name,
            target_column=batch.config.target_column,
            custom_standards=batch.custom_standards,
        )
        if std_obj is not None:
            mask = valid["sample_name"].apply(std_obj.matches)
        else:
            mask = valid["sample_name"].astype(str).str.strip().str.lower() == monitor_name.strip().lower()
    return valid[mask].dropna(subset=["row", y_col]).sort_values("row").copy()


def evaluate_memory_cue(batch: Batch, max_injections: int = 3) -> Dict[str, Any]:
    """Evaluates whether contiguous sample transitions show meaningful memory carryover."""
    if batch.replicates.empty:
        return {
            "status": "unavailable",
            "headline": "No replicates loaded.",
            "details": "",
            "coefficients": [],
        }
    stage = MemoryStage(coefficients=None, max_injections=max_injections).fit(batch)
    coeffs = list(stage.fitted_coefficients)
    m1 = coeffs[0] if coeffs else 0.0
    if m1 >= 0.005:
        return {
            "status": "recommended",
            "headline": f"Carryover detected (m₁ = {m1 * 100:.2f}%). Memory correction or first-k exclusion recommended.",
            "details": f"Estimated coefficients: {[round(c, 4) for c in coeffs]}",
            "coefficients": coeffs,
        }
    return {
        "status": "optional",
        "headline": f"Minimal carryover estimated (m₁ = {m1 * 100:.2f}%).",
        "details": "Safe to leave Memory Correction off unless liquid-water carryover is expected.",
        "coefficients": coeffs,
    }


def evaluate_blank_cue(
    batch: Batch,
    blank_identifier: Optional[str],
    area_column: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluates blank peak-area ratio and maximum delta shift vs. method precision."""
    if not blank_identifier or not blank_identifier.strip():
        return {
            "status": "unavailable",
            "headline": "Enter a blank identifier (or switch to Indirect Blank) to evaluate blank impact.",
            "details": "",
        }
    valid = batch.replicates[~batch.replicates["excluded"]].copy()
    stage = BlankStage(blank_identifier=blank_identifier, area_column=area_column)
    blank_mask = stage.is_blank_mask(valid)
    blank_rows = valid[blank_mask]
    if blank_rows.empty:
        return {
            "status": "unavailable",
            "headline": f"No valid rows matching blank identifier '{blank_identifier}'.",
            "details": "",
        }
    area_col = area_column or batch.find_preferred_area_column(batch.replicates)
    if not area_col or area_col not in valid.columns:
        return {
            "status": "unavailable",
            "headline": "No peak area column available for blank evaluation.",
            "details": "",
        }

    a_blk = float(blank_rows[area_col].mean())
    d_blk = float(blank_rows["working_value"].mean())
    samples = valid[~blank_mask].dropna(subset=[area_col, "working_value"])
    samples = samples[samples[area_col] > a_blk]
    if samples.empty or a_blk <= 0:
        return {
            "status": "optional",
            "headline": f"Mean blank area = {a_blk:.3f}, delta = {d_blk:.2f} ‰ (n={len(blank_rows)}).",
            "details": "No larger sample peaks available to estimate shift.",
        }

    min_area = float(samples[area_col].min())
    area_ratio = a_blk / min_area
    shifts = np.abs(
        ((samples[area_col] * samples["working_value"] - a_blk * d_blk) / (samples[area_col] - a_blk))
        - samples["working_value"]
    )
    max_shift = float(shifts.max())
    prec = max(float(batch.config.method_precision), 0.05)

    if max_shift >= 0.5 * prec or area_ratio >= 0.01:
        return {
            "status": "recommended",
            "headline": (
                f"Blank shift up to {max_shift:.3f} ‰ ({area_ratio * 100:.1f}% of smallest sample area). "
                "Direct blank subtraction recommended."
            ),
            "details": f"n={len(blank_rows)}, A_blk={a_blk:.3f}, δ_blk={d_blk:.2f} ‰ (threshold 0.5σ = {0.5 * prec:.3f} ‰).",
            "mean_area": a_blk,
            "mean_delta": d_blk,
            "area_ratio": area_ratio,
            "max_shift": max_shift,
        }
    return {
        "status": "optional",
        "headline": f"Small blank effect (max shift {max_shift:.3f} ‰ < 0.5σ, area ratio {area_ratio * 100:.2f}%).",
        "details": f"n={len(blank_rows)}, A_blk={a_blk:.3f}, δ_blk={d_blk:.2f} ‰.",
        "mean_area": a_blk,
        "mean_delta": d_blk,
        "area_ratio": area_ratio,
        "max_shift": max_shift,
    }


def evaluate_linearity_cue(
    batch: Batch,
    substance_name: Optional[str],
    area_column: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluates whether peak-area linearity is statistically and practically significant."""
    if not substance_name:
        return {
            "status": "unavailable",
            "headline": "Select a substance with varying peak areas to test linearity.",
            "details": "",
        }
    try:
        area_col = batch.detect_area_column(area_column)
        pre_col = (
            "pre_linearity_working_value"
            if (batch.linearity_correction_applied and "pre_linearity_working_value" in batch.replicates.columns)
            else "working_value"
        )
        stats_df = batch.check_linearity(
            substance_name=substance_name, area_column=area_col, target_col_override=pre_col
        )
    except ValueError as exc:
        return {"status": "unavailable", "headline": str(exc), "details": ""}

    if stats_df.empty:
        return {
            "status": "unavailable",
            "headline": f"Need ≥ 3 replicates with varying '{area_col}' for '{substance_name}'.",
            "details": "",
        }

    row_s = stats_df.iloc[0]
    slope = float(row_s["Slope"])
    p_val = float(row_s["p_value"])
    r2 = float(row_s["R_squared"])

    valid = batch.replicates[~batch.replicates["excluded"]]
    valid = valid[~batch.is_blank_mask(valid)]
    area_vals = pd.to_numeric(valid[area_col], errors="coerce").dropna()
    span = float(area_vals.max() - area_vals.min()) if not area_vals.empty else 0.0
    span_shift = abs(slope * span)
    prec = max(float(batch.config.method_precision), 0.05)

    if p_val < 0.05 and span_shift >= prec:
        return {
            "status": "recommended",
            "headline": f"Significant linearity (p = {p_val:.4g}, span shift = {span_shift:.3f} ‰ ≥ σ = {prec:.2f} ‰).",
            "details": f"Slope = {slope:.5f} ‰/unit, R² = {r2:.3f}, n = {int(row_s['n'])}.",
            "slope": slope,
            "p_value": p_val,
            "r_squared": r2,
            "span_shift": span_shift,
        }
    return {
        "status": "optional",
        "headline": f"Linearity not decisive (p = {p_val:.4g}, span shift = {span_shift:.3f} ‰ vs σ = {prec:.2f} ‰).",
        "details": f"Slope = {slope:.5f} ‰/unit, R² = {r2:.3f}, n = {int(row_s['n'])}.",
        "slope": slope,
        "p_value": p_val,
        "r_squared": r2,
        "span_shift": span_shift,
    }


def evaluate_drift_cue(batch: Batch, monitor_name: Optional[str]) -> Dict[str, Any]:
    """Evaluates whether temporal drift along sequence rows exceeds method precision."""
    if not monitor_name:
        return {
            "status": "unavailable",
            "headline": "Select a repeated monitor standard to evaluate sequence drift.",
            "details": "",
        }
    y_col = batch.get_pre_drift_column()
    mon_df = _resolve_monitor_series(batch, monitor_name, y_col)
    if len(mon_df) < 3 or mon_df["row"].nunique() < 2:
        return {
            "status": "unavailable",
            "headline": f"Need ≥ 3 valid injections across ≥ 2 rows for monitor '{monitor_name}'.",
            "details": "",
        }

    slope, _, r_value, p_value, _ = sp_stats.linregress(mon_df["row"].to_numpy(float), mon_df[y_col].to_numpy(float))
    valid_rows = batch.replicates[~batch.replicates["excluded"]]["row"].dropna()
    row_span = float(valid_rows.max() - valid_rows.min()) if not valid_rows.empty else 0.0
    total_drift = abs(float(slope) * row_span)
    prec = max(float(batch.config.method_precision), 0.05)

    if float(p_value) < 0.05 and total_drift >= prec:
        return {
            "status": "recommended",
            "headline": (
                f"Significant drift detected (p = {p_value:.4g}, total run drift = {total_drift:.3f} ‰ ≥ σ = {prec:.2f} ‰)."
            ),
            "details": f"Linear slope = {slope:.4f} ‰/row, R² = {r_value**2:.3f}, n = {len(mon_df)}.",
            "slope": float(slope),
            "p_value": float(p_value),
            "r_squared": float(r_value**2),
            "total_drift": total_drift,
        }
    return {
        "status": "optional",
        "headline": f"Minimal drift (p = {p_value:.4g}, total run drift = {total_drift:.3f} ‰ vs σ = {prec:.2f} ‰).",
        "details": f"Linear slope = {slope:.4f} ‰/row, R² = {r_value**2:.3f}, n = {len(mon_df)}.",
        "slope": float(slope),
        "p_value": float(p_value),
        "r_squared": float(r_value**2),
        "total_drift": total_drift,
    }


def _apply_workbench_plot_style(
    fig: go.Figure,
    title: str,
    height: int = 380,
    **extra: Any,
) -> go.Figure:
    """Applies consistent transparent, theme-aware styling to workbench Plotly figures."""
    grid_color = "rgba(148, 163, 184, 0.25)"
    fig.update_layout(
        title=dict(text=title, font=dict(size=15)),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(
            family='system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
            size=12,
        ),
        margin=dict(l=54, r=24, t=58, b=46),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1.0,
            bgcolor="rgba(0,0,0,0)",
        ),
        height=height,
        **extra,
    )
    fig.update_xaxes(showgrid=True, gridcolor=grid_color, zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor=grid_color, zeroline=False)
    return fig


def build_amplitude_triage_figure(batch: Batch) -> go.Figure:
    """Builds an interactive Plotly signal-amplitude / area triage scatter plot."""
    df = batch.replicates.copy()
    signal_col = batch.config.amplitude_column
    if not signal_col or signal_col not in df.columns:
        signal_col = batch.find_preferred_area_column(df) or ""

    fig = go.Figure()
    if df.empty or not signal_col or signal_col not in df.columns or "row" not in df.columns:
        return _apply_workbench_plot_style(fig, "Signal Triage (no amplitude or area column found)", height=320)

    valid = df[~df["excluded"]]
    excluded = df[df["excluded"]]

    if not valid.empty:
        fig.add_trace(
            go.Scatter(
                x=valid["row"].tolist(),
                y=valid[signal_col].tolist(),
                mode="markers",
                name="Included",
                marker=dict(size=9, color="#2563EB"),
                text=valid["sample_name"].tolist(),
                hovertemplate="<b>%{text}</b><br>Row: %{x}<br>Signal: %{y:.1f}<extra></extra>",
            )
        )
    if not excluded.empty:
        fig.add_trace(
            go.Scatter(
                x=excluded["row"].tolist(),
                y=excluded[signal_col].tolist(),
                mode="markers",
                name="Excluded",
                marker=dict(size=10, color="#EF4444", symbol="x"),
                text=excluded["sample_name"].tolist(),
                hovertemplate="<b>%{text} (Excluded)</b><br>Row: %{x}<br>Signal: %{y:.1f}<extra></extra>",
            )
        )

    med_val = pd.to_numeric(valid[signal_col], errors="coerce").median() if not valid.empty else np.nan
    if pd.notna(med_val) and med_val > 0:
        fig.add_hline(y=float(med_val), line_dash="solid", line_color="#64748B", annotation_text="Median")
        fig.add_hline(y=float(0.5 * med_val), line_dash="dot", line_color="#F59E0B", annotation_text="0.5×")
        fig.add_hline(y=float(2.0 * med_val), line_dash="dot", line_color="#F59E0B", annotation_text="2.0×")

    return _apply_workbench_plot_style(
        fig,
        f"Injection Signal Triage ({signal_col} vs. Row)",
        height=360,
        xaxis_title="Row",
        yaxis_title=signal_col,
    )


def build_linearity_figure(
    batch: Batch,
    substance_name: Optional[str] = None,
    area_column: Optional[str] = None,
) -> go.Figure:
    """Builds an interactive Plotly linearity preview (delta vs. area/intensity)."""
    fig = go.Figure()
    try:
        area_col = batch.detect_area_column(area_column)
    except ValueError:
        return _apply_workbench_plot_style(fig, "Linearity Preview (no area column found)", height=340)

    valid = batch.replicates[~batch.replicates["excluded"]].copy()
    valid = valid[~batch.is_blank_mask(valid)].copy()
    sub = batch.match_substance_rows(valid, substance_name) if substance_name else valid
    y_col = (
        "pre_linearity_working_value"
        if (batch.linearity_correction_applied and "pre_linearity_working_value" in sub.columns)
        else "working_value"
    )
    sub = sub.dropna(subset=[area_col, y_col])
    if sub.empty:
        return _apply_workbench_plot_style(fig, "Linearity Preview (no matching replicates)", height=340)

    palette = ["#2563EB", "#0EA5E9", "#10B981", "#6366F1"]
    for idx, (sname, grp) in enumerate(sub.groupby("sample_name")):
        fig.add_trace(
            go.Scatter(
                x=grp[area_col].tolist(),
                y=grp[y_col].tolist(),
                mode="markers",
                name=str(sname),
                marker=dict(size=9, color=palette[idx % len(palette)]),
                text=grp["row"].tolist(),
                hovertemplate="Row %{text}<br>Area: %{x:.3f}<br>δ: %{y:.3f} ‰<extra></extra>",
            )
        )

    if len(sub) >= 3 and sub[area_col].nunique() >= 2:
        slope, intercept, r_val, p_val, _ = sp_stats.linregress(
            sub[area_col].to_numpy(float), sub[y_col].to_numpy(float)
        )
        x_line = np.linspace(float(sub[area_col].min()), float(sub[area_col].max()), 50)
        fig.add_trace(
            go.Scatter(
                x=x_line.tolist(),
                y=(slope * x_line + intercept).tolist(),
                mode="lines",
                name=f"OLS (slope={slope:.5f}, p={p_val:.3g}, R²={r_val**2:.3f})",
                line=dict(color="#F59E0B", dash="dash", width=2),
            )
        )

    return _apply_workbench_plot_style(
        fig,
        f"Linearity Preview ({batch.config.target_column} vs. {area_col})",
        height=380,
        xaxis_title=area_col,
        yaxis_title=f"Pre-Linearity {batch.config.target_column} (‰)",
    )


def build_drift_figure(
    batch: Batch,
    monitor_name: Optional[str] = None,
    method: str = "linear",
) -> go.Figure:
    """Builds an interactive Plotly drift preview for linear, bracketing, or quadratic models."""
    fig = go.Figure()
    y_col = batch.get_pre_drift_column()
    valid = batch.replicates[~batch.replicates["excluded"]].dropna(subset=["row", y_col]).copy()
    if valid.empty:
        return _apply_workbench_plot_style(fig, "Drift Preview (no valid rows)", height=340)

    fig.add_trace(
        go.Scatter(
            x=valid["row"].tolist(),
            y=valid[y_col].tolist(),
            mode="markers",
            name="All Valid Injections",
            marker=dict(size=7, color="#94A3B8", opacity=0.75),
            text=valid["sample_name"].tolist(),
            hovertemplate="<b>%{text}</b><br>Row: %{x}<br>δ: %{y:.3f} ‰<extra></extra>",
        )
    )

    if monitor_name:
        mon_df = _resolve_monitor_series(batch, monitor_name, y_col)
        if not mon_df.empty:
            fig.add_trace(
                go.Scatter(
                    x=mon_df["row"].tolist(),
                    y=mon_df[y_col].tolist(),
                    mode="markers",
                    name=f"Monitor: {monitor_name}",
                    marker=dict(size=10, color="#2563EB", line=dict(width=1, color="#94A3B8")),
                    text=mon_df["sample_name"].tolist(),
                )
            )
            r_vals = mon_df["row"].to_numpy(float)
            y_vals = mon_df[y_col].to_numpy(float)
            norm_m = method.strip().lower()
            if norm_m == "quadratic" and len(mon_df) >= 4 and mon_df["row"].nunique() >= 3:
                r_ref = float(np.mean(r_vals))
                dr = r_vals - r_ref
                x_mat = np.column_stack([np.ones_like(dr), dr, dr**2])
                c0, c1, c2 = np.linalg.lstsq(x_mat, y_vals, rcond=None)[0]
                x_grid = np.linspace(float(r_vals.min()), float(r_vals.max()), 80)
                y_grid = c0 + c1 * (x_grid - r_ref) + c2 * ((x_grid - r_ref) ** 2)
                fig.add_trace(
                    go.Scatter(
                        x=x_grid.tolist(),
                        y=y_grid.tolist(),
                        mode="lines",
                        name="Quadratic Preview",
                        line=dict(color="#DC2626", dash="dash", width=2),
                    )
                )
            elif norm_m == "bracketing":
                all_s = batch.replicates.sort_values("row").copy()
                is_m = all_s["row"].isin(set(mon_df["row"].tolist()))
                blk_ids = (is_m & (~is_m.shift(fill_value=False))).cumsum()
                mon_b = all_s[is_m & (~all_s["excluded"])].copy()
                mon_b["_b"] = blk_ids[is_m & (~all_s["excluded"])]
                b_rows = [float(g["row"].mean()) for _, g in mon_b.groupby("_b", sort=True)]
                b_means = [float(g[y_col].mean()) for _, g in mon_b.groupby("_b", sort=True)]
                if len(b_rows) >= 2:
                    fig.add_trace(
                        go.Scatter(
                            x=b_rows,
                            y=b_means,
                            mode="lines+markers",
                            name=f"Bracketing ({len(b_rows)} blocks)",
                            line=dict(color="#DC2626", dash="dash", width=2),
                            marker=dict(size=9, symbol="diamond"),
                        )
                    )
            elif len(mon_df) >= 3 and mon_df["row"].nunique() >= 2:
                slope, intercept, r_val, _, _ = sp_stats.linregress(r_vals, y_vals)
                x_grid = np.array([float(r_vals.min()), float(r_vals.max())])
                fig.add_trace(
                    go.Scatter(
                        x=x_grid.tolist(),
                        y=(slope * x_grid + intercept).tolist(),
                        mode="lines",
                        name=f"Linear Preview (R²={r_val**2:.3f})",
                        line=dict(color="#DC2626", dash="dash", width=2),
                    )
                )

    return _apply_workbench_plot_style(
        fig,
        f"Temporal Drift Preview ({method.title()})",
        height=380,
        xaxis_title="Row",
        yaxis_title=f"Pre-Drift {batch.config.target_column} (‰)",
    )


def build_calibration_figure(batch: Batch) -> go.Figure:
    """Builds an interactive Plotly calibration curve from a processed Batch."""
    fig = go.Figure()
    if batch.strategy is None:
        return _apply_workbench_plot_style(fig, "Calibration Curve (run calibration first)", height=360)

    valid = batch.replicates[~batch.replicates["excluded"]].copy()
    valid["canonical_name"] = valid["sample_name"].apply(lambda x: batch.get_canonical_name(x, batch.anchors))
    anc = valid[valid["canonical_name"].notna()].copy()
    if anc.empty:
        return _apply_workbench_plot_style(fig, "Calibration Curve (no anchor rows)", height=360)

    palette = ["#2563EB", "#0EA5E9", "#10B981", "#6366F1"]
    if type(batch.strategy).__name__ == "SinglePointOffset" or anc["canonical_name"].nunique() == 1:
        for idx, (name, grp) in enumerate(anc.groupby("canonical_name")):
            fig.add_trace(
                go.Scatter(
                    x=grp["row"].tolist(),
                    y=grp["working_value"].tolist(),
                    mode="markers+lines",
                    name=str(name),
                    marker=dict(size=9, color=palette[idx % len(palette)]),
                )
            )
            fig.add_hline(y=float(batch.anchors[str(name)].d_true), line_dash="dash", line_color="#10B981")
        return _apply_workbench_plot_style(
            fig,
            "Single-Point Offset Calibration",
            height=400,
            xaxis_title="Row",
            yaxis_title=batch.get_working_value_label(),
        )

    anc["d_true"] = anc["canonical_name"].apply(lambda x: batch.anchors[x].d_true)
    for idx, (name, grp) in enumerate(anc.groupby("canonical_name")):
        fig.add_trace(
            go.Scatter(
                x=grp["d_true"].tolist(),
                y=grp["working_value"].tolist(),
                mode="markers",
                name=str(name),
                marker=dict(size=10, color=palette[idx % len(palette)]),
            )
        )
    t_min, t_max = float(anc["d_true"].min()), float(anc["d_true"].max())
    pad = (t_max - t_min) * 0.08 if t_max != t_min else 1.0
    t_line = np.linspace(t_min - pad, t_max + pad, 60)
    y_line = batch.strategy.slope * t_line + batch.strategy.intercept
    fig.add_trace(
        go.Scatter(
            x=t_line.tolist(),
            y=y_line.tolist(),
            mode="lines",
            name=f"Fit: y={batch.strategy.slope:.4f}x + {batch.strategy.intercept:.3f} (R²={batch.strategy.r_squared:.4f})",
            line=dict(color="#F59E0B", width=2.5),
        )
    )
    return _apply_workbench_plot_style(
        fig,
        f"Scale Calibration ({type(batch.strategy).__name__})",
        height=400,
        xaxis_title=f"Certified Value (‰ vs. {batch.config.scale})",
        yaxis_title=batch.get_working_value_label(),
    )


def build_uncertainty_budget_figure(batch: Batch) -> go.Figure:
    """Builds a horizontal 100% stacked bar chart of ISO 17025 variance contributions."""
    fig = go.Figure()
    if batch.summary is None:
        return _apply_workbench_plot_style(fig, "Uncertainty Budget (process batch first)", height=340)

    budget = batch.get_uncertainty_budget(round_decimals=None)
    samples = [str(idx) for idx in budget.index]
    components = [
        ("pct_measurement", "Measurement", "#2563EB"),
        ("pct_anchors", "Anchors", "#10B981"),
        ("pct_blank", "Blank", "#F59E0B"),
        ("pct_linearity", "Linearity", "#6366F1"),
        ("pct_drift", "Drift", "#EF4444"),
    ]
    for col, label, color in components:
        if col in budget.columns:
            fig.add_trace(
                go.Bar(
                    y=samples,
                    x=budget[col].tolist(),
                    name=label,
                    orientation="h",
                    marker=dict(color=color),
                )
            )
    return _apply_workbench_plot_style(
        fig,
        "ISO 17025 Uncertainty Budget (% Variance Contribution)",
        height=max(320, 42 * len(samples) + 120),
        barmode="stack",
        xaxis_title="Variance Contribution (%)",
        yaxis_title="Sample / Group",
        xaxis=dict(range=[0, 100]),
    )


def export_excel_bytes(batch: Batch, round_decimals: Optional[int] = None) -> bytes:
    """Exports a processed Batch to an ISO 17025 Excel workbook in memory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = Path(tmpdir) / "report.xlsx"
        batch.save_report(str(out_path), round_decimals=round_decimals)
        return out_path.read_bytes()


def export_html_bytes(
    batch: Batch,
    offline: bool = True,
    lab_name: Optional[str] = None,
    logo_path: Optional[str] = None,
    include_default_logo: bool = False,
    notes: Optional[str] = None,
    mc_result: Optional[pd.DataFrame] = None,
) -> bytes:
    """Exports a Batch to a standalone HTML report in memory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        resolved_logo = logo_path
        if resolved_logo is None and include_default_logo and not (batch.profile and batch.profile.logo_path):
            try:
                raw_png = importlib.resources.files("isotools.app").joinpath("assets/isologo_lih.png").read_bytes()
                logo_file = tmp_root / "isologo_lih.png"
                logo_file.write_bytes(raw_png)
                resolved_logo = str(logo_file)
            except Exception:
                resolved_logo = None
        out_path = tmp_root / "report.html"
        batch.save_html_report(
            str(out_path),
            offline=offline,
            lab_name=lab_name,
            logo_path=resolved_logo,
            notes=notes,
            mc_result=mc_result,
        )
        return out_path.read_bytes()


def list_compatible_standard_names(
    target_column: str,
    scale: Optional[str] = None,
    custom_standards: Optional[List[ReferenceMaterial]] = None,
) -> List[str]:
    """Returns sorted canonical names of RMs compatible with `target_column` and `scale`."""
    names: List[str] = []
    seen: set[str] = set()
    for std in list(custom_standards or []) + list(DEFAULT_STANDARDS):
        if (not std.target_column or std.target_column == target_column) and scales_compatible(std.scale, scale):
            if std.name not in seen:
                seen.add(std.name)
                names.append(std.name)
    return sorted(names)


def _find_custom_rm(
    name: str,
    target_column: str,
    scale: Optional[str],
    custom_standards: Optional[List[ReferenceMaterial]],
) -> Optional[ReferenceMaterial]:
    for std in custom_standards or []:
        if std.matches(name) and (not std.target_column or std.target_column == target_column):
            if scales_compatible(std.scale, scale):
                return std
    return None


def build_selected_rm_editor_df(
    selected_names: Sequence[str],
    target_column: str,
    scale: Optional[str] = None,
    custom_standards: Optional[List[ReferenceMaterial]] = None,
) -> Tuple[pd.DataFrame, List[str]]:
    """
    Builds an editable Reference Material summary table for all selected Anchors, Controls,
    and Drift Monitors, reporting resolved values and identifying any unrecognized names.
    """
    cols = ["name", "status", "alias_of", "d_true", "u_true", "scale", "mass_fraction", "u_mass_fraction"]
    unique_names = list(dict.fromkeys(str(n).strip() for n in selected_names if str(n).strip()))
    if not unique_names:
        return pd.DataFrame(columns=cols), []

    rows: List[Dict[str, Any]] = []
    missing_names: List[str] = []
    for name in unique_names:
        custom_hit = _find_custom_rm(name, target_column=target_column, scale=scale, custom_standards=custom_standards)
        builtin_hit = (
            get_standard(
                name,
                target_column=target_column,
                custom_standards=None,
                include_deprecated=False,
                scale=scale,
            )
            if custom_hit is None
            else None
        )
        std = custom_hit or builtin_hit
        if std is not None:
            status = "Custom / Edited" if custom_hit is not None else f"Built-in ({std.name})"
            rows.append(
                {
                    "name": name,
                    "status": status,
                    "alias_of": "",
                    "d_true": float(std.d_true),
                    "u_true": float(std.u_true),
                    "scale": std.scale or (scale or ""),
                    "mass_fraction": float(std.mass_fraction) if std.mass_fraction is not None else np.nan,
                    "u_mass_fraction": float(std.u_mass_fraction),
                }
            )
        else:
            missing_names.append(name)
            rows.append(
                {
                    "name": name,
                    "status": "Missing",
                    "alias_of": "",
                    "d_true": np.nan,
                    "u_true": np.nan,
                    "scale": scale or "",
                    "mass_fraction": np.nan,
                    "u_mass_fraction": 0.0,
                }
            )

    return pd.DataFrame(rows, columns=cols), missing_names


def _floats_equal(a: Any, b: Any) -> bool:
    a_na = a is None or pd.isna(a)
    b_na = b is None or pd.isna(b)
    if a_na and b_na:
        return True
    if a_na or b_na:
        return False
    return abs(float(a) - float(b)) <= 1e-12


def apply_rm_editor_edits(
    edited_df: pd.DataFrame,
    original_df: pd.DataFrame,
    existing_custom_df: pd.DataFrame,
    target_column: str,
    default_scale: str = "",
    custom_standards: Optional[List[ReferenceMaterial]] = None,
) -> pd.DataFrame:
    """
    Persists newly defined, alias-mapped, or overridden Reference Materials from Tab 3
    into the session `custom_standards_df` store while preserving matching aliases.
    """
    std_cols = ["name", "d_true", "u_true", "scale", "aliases", "mass_fraction", "u_mass_fraction"]
    out_df = (
        existing_custom_df.copy()
        if existing_custom_df is not None and not existing_custom_df.empty
        else pd.DataFrame(columns=std_cols)
    )
    for c in std_cols:
        if c not in out_df.columns:
            out_df[c] = np.nan if c in ("d_true", "u_true", "mass_fraction", "u_mass_fraction") else ""
    out_df = out_df[std_cols].copy()

    orig_by_name: Dict[str, pd.Series] = {}
    if original_df is not None and not original_df.empty:
        for _, r in original_df.iterrows():
            orig_by_name[str(r.get("name", "")).strip().lower()] = r

    def _merge_aliases(name: str, extra_aliases: Sequence[str], existing_row_aliases: str) -> str:
        merged: List[str] = []
        seen: set[str] = {name.strip().lower()}
        raw_pieces: List[str] = []
        if existing_row_aliases.strip():
            raw_pieces.extend(p.strip() for p in existing_row_aliases.split(",") if p.strip())
        raw_pieces.extend(a.strip() for a in extra_aliases if str(a).strip())
        for piece in raw_pieces:
            if piece.lower() not in seen:
                seen.add(piece.lower())
                merged.append(piece)
        return ", ".join(merged)

    def _upsert(record: Dict[str, Any]) -> None:
        key = str(record["name"]).strip().lower()
        existing_idx = [idx for idx, r in out_df.iterrows() if str(r.get("name", "")).strip().lower() == key]
        if existing_idx:
            target_idx = existing_idx[0]
            for col_k, col_v in record.items():
                out_df.at[target_idx, col_k] = col_v
        else:
            out_df.loc[len(out_df)] = record

    for _, row in edited_df.iterrows():
        name = str(row.get("name", "")).strip()
        if not name:
            continue
        orig = orig_by_name.get(name.lower())
        existing_rows = out_df[out_df["name"].astype(str).str.strip().str.lower() == name.lower()]
        existing_aliases = (
            str(existing_rows.iloc[0]["aliases"])
            if not existing_rows.empty and pd.notna(existing_rows.iloc[0]["aliases"])
            else ""
        )

        alias_of_raw = row.get("alias_of")
        alias_of = str(alias_of_raw).strip() if pd.notna(alias_of_raw) else ""

        row_d = row.get("d_true")
        row_u = row.get("u_true")
        row_scale = (
            str(row.get("scale")).strip()
            if pd.notna(row.get("scale")) and str(row.get("scale")).strip()
            else default_scale
        )
        row_mf = row.get("mass_fraction")
        row_umf = row.get("u_mass_fraction")

        if alias_of:
            base_std = get_standard(
                alias_of,
                target_column=target_column,
                custom_standards=custom_standards,
                include_deprecated=False,
                scale=default_scale or None,
            )
            if base_std is not None:
                d_val = (
                    float(row_d)
                    if pd.notna(row_d) and orig is not None and not _floats_equal(row_d, orig.get("d_true"))
                    else float(base_std.d_true)
                )
                u_val = (
                    max(0.0, float(row_u))
                    if pd.notna(row_u) and orig is not None and not _floats_equal(row_u, orig.get("u_true"))
                    else float(base_std.u_true)
                )
                mf_val = (
                    float(row_mf)
                    if pd.notna(row_mf) and orig is not None and not _floats_equal(row_mf, orig.get("mass_fraction"))
                    else (float(base_std.mass_fraction) if base_std.mass_fraction is not None else np.nan)
                )
                umf_val = (
                    max(0.0, float(row_umf))
                    if pd.notna(row_umf)
                    and orig is not None
                    and not _floats_equal(row_umf, orig.get("u_mass_fraction"))
                    else float(base_std.u_mass_fraction)
                )
                aliases_str = _merge_aliases(name, [base_std.name, *base_std.aliases], existing_aliases)
                _upsert(
                    {
                        "name": name,
                        "d_true": d_val,
                        "u_true": u_val,
                        "scale": base_std.scale or row_scale,
                        "aliases": aliases_str,
                        "mass_fraction": mf_val,
                        "u_mass_fraction": umf_val,
                    }
                )
                continue

        if pd.isna(row_d) or pd.isna(row_u):
            continue

        orig_status = str(orig.get("status", "")) if orig is not None else "Missing"
        orig_scale = str(orig.get("scale", "")) if orig is not None and pd.notna(orig.get("scale")) else ""
        changed = (
            orig is None
            or orig_status == "Missing"
            or not _floats_equal(row_d, orig.get("d_true"))
            or not _floats_equal(row_u, orig.get("u_true"))
            or row_scale != orig_scale
            or not _floats_equal(row_mf, orig.get("mass_fraction"))
            or not _floats_equal(row_umf, orig.get("u_mass_fraction"))
        )
        if not changed:
            continue

        builtin = get_standard(
            name,
            target_column=target_column,
            custom_standards=None,
            include_deprecated=False,
            scale=default_scale or None,
        )
        extra_aliases: List[str] = [builtin.name, *builtin.aliases] if builtin is not None else []
        aliases_str = _merge_aliases(name, extra_aliases, existing_aliases)
        _upsert(
            {
                "name": name,
                "d_true": float(row_d),
                "u_true": max(0.0, float(row_u)),
                "scale": row_scale,
                "aliases": aliases_str,
                "mass_fraction": float(row_mf) if pd.notna(row_mf) else np.nan,
                "u_mass_fraction": max(0.0, float(row_umf)) if pd.notna(row_umf) else 0.0,
            }
        )

    return out_df
