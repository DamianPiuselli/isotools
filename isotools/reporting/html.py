"""
HTML reporting module using Plotly and Jinja2.
Generates standalone, ISO/IEC 17025 & FIRMS 3rd Edition aligned single- and dual-isotope reports.
"""

import base64
import html
import io
import os
from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image
from plotly.offline import get_plotlyjs
from scipy import stats as sp_stats

from ..pipeline.drift import BracketingDriftStage, QuadraticDriftStage

_PLOT_PALETTE: Tuple[str, ...] = (
    "#1D4ED8",  # Cobalt
    "#059669",  # Emerald
    "#7C3AED",  # Violet
    "#D97706",  # Amber
    "#0284C7",  # Sky
    "#DC2626",  # Crimson
    "#64748B",  # Slate
)

_BUDGET_COMPONENTS: Tuple[Tuple[str, str, str], ...] = (
    ("pct_measurement", "Measurement", "#1D4ED8"),
    ("pct_anchors", "Anchors", "#059669"),
    ("pct_blank", "Blank", "#D97706"),
    ("pct_linearity", "Linearity", "#7C3AED"),
    ("pct_drift", "Drift", "#DC2626"),
)


def _get_logo_base64(logo_path: Optional[str] = None) -> Optional[str]:
    """Loads and encodes a custom laboratory logo as a base64 Data URI."""
    if not logo_path or not os.path.exists(logo_path):
        return None
    try:
        img: Image.Image = Image.open(logo_path)
        fmt = (img.format or "JPEG").upper()
        img.thumbnail((350, 140))
        buf = io.BytesIO()
        if fmt == "PNG":
            img.save(buf, format="PNG")
            mime = "image/png"
        else:
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            img.save(buf, format="JPEG", quality=92)
            mime = "image/jpeg"
        b64_str = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f"data:{mime};base64,{b64_str}"
    except OSError:
        try:
            with open(logo_path, "rb") as f:
                b64_str = base64.b64encode(f.read()).decode("utf-8")
            ext = os.path.splitext(logo_path)[1].lower()
            mime = "image/png" if ext == ".png" else "image/jpeg"
            return f"data:{mime};base64,{b64_str}"
        except OSError:
            return None


def _get_working_y_label(batch: Any) -> str:
    """Returns a descriptive y-axis label reflecting active pre-calibration corrections."""
    if hasattr(batch, "get_working_value_label"):
        return str(batch.get_working_value_label())
    active = []
    if getattr(batch, "memory_correction_applied", False):
        active.append("Memory")
    if getattr(batch, "blank_correction_applied", False):
        active.append("Blank")
    if getattr(batch, "linearity_correction_applied", False):
        active.append("Linearity")
    if getattr(batch, "drift_correction_applied", False):
        active.append("Drift")
    if active:
        return f"Measured {batch.config.target_column} ({'/'.join(active)}-Corrected)"
    return f"Measured {batch.config.target_column} (Raw)"


def _apply_report_plot_style(
    fig: go.Figure,
    title: str,
    height: int = 390,
    **extra: Any,
) -> go.Figure:
    """Applies cohesive Cobalt/Navy transparent styling compatible with Light and Dark HTML themes."""
    grid_color = "rgba(148, 163, 184, 0.25)"
    fig.update_layout(
        template="plotly_white",
        autosize=True,
        title=dict(text=title, font=dict(size=15)),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(
            family='system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
            size=12,
            color="#0F172A",
        ),
        margin=dict(l=58, r=28, t=64, b=66),
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.18,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(0,0,0,0)",
        ),
        hovermode="closest",
        height=height,
        **extra,
    )
    fig.update_xaxes(showgrid=True, gridcolor=grid_color, linecolor=grid_color, zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor=grid_color, linecolor=grid_color, zeroline=False)
    return fig


def _fig_to_html(fig: go.Figure) -> str:
    return pio.to_html(
        fig,
        config={"responsive": True},
        full_html=False,
        include_plotlyjs=False,
        post_script=None,
    )


def _create_signal_triage_plot(batch: Any) -> Optional[str]:
    """Generates an interactive Plotly signal-amplitude / area triage scatter plot."""
    df = getattr(batch, "replicates", pd.DataFrame())
    if df.empty or "row" not in df.columns:
        return None
    signal_col = getattr(batch.config, "amplitude_column", "") or ""
    if not signal_col or signal_col not in df.columns:
        if hasattr(batch, "find_preferred_area_column"):
            signal_col = batch.find_preferred_area_column(df) or ""
    if not signal_col or signal_col not in df.columns:
        return None

    valid = df[~df["excluded"]]
    excluded = df[df["excluded"]]
    fig = go.Figure()

    if not valid.empty:
        fig.add_trace(
            go.Scatter(
                x=valid["row"].tolist(),
                y=valid[signal_col].tolist(),
                mode="markers",
                name="Included",
                marker=dict(size=9, color="#1D4ED8", line=dict(width=1, color="rgba(255,255,255,0.7)")),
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
                marker=dict(size=10, color="#DC2626", symbol="x"),
                text=excluded["sample_name"].tolist(),
                hovertemplate="<b>%{text} (Excluded)</b><br>Row: %{x}<br>Signal: %{y:.1f}<extra></extra>",
            )
        )

    med_val = pd.to_numeric(valid[signal_col], errors="coerce").median() if not valid.empty else np.nan
    if pd.notna(med_val) and med_val > 0:
        fig.add_hline(y=float(med_val), line_dash="solid", line_color="#64748B", annotation_text="Median")
        fig.add_hline(y=float(0.5 * med_val), line_dash="dot", line_color="#D97706", annotation_text="0.5×")
        fig.add_hline(y=float(2.0 * med_val), line_dash="dot", line_color="#D97706", annotation_text="2.0×")

    _apply_report_plot_style(
        fig,
        f"Signal Intensity Triage ({signal_col} vs. Row)",
        height=390,
        xaxis_title="Injection (Row)",
        yaxis_title=signal_col,
    )
    return _fig_to_html(fig)


def _create_drift_plot(batch: Any) -> str:  # pylint: disable=too-many-locals,too-many-branches
    """Generates an interactive Plotly drift plot."""
    valid_data = batch.replicates[~batch.replicates["excluded"]].copy()
    if valid_data.empty:
        return "<p>No data available for drift plot.</p>"

    if getattr(batch, "drift_correction_applied", False) and "pre_drift_working_value" in valid_data.columns:
        y_col = "pre_drift_working_value"
    elif getattr(batch, "linearity_correction_applied", False) and "d_linearity_corrected" in valid_data.columns:
        y_col = "d_linearity_corrected"
    elif getattr(batch, "blank_correction_applied", False) and "d_blank_corrected" in valid_data.columns:
        y_col = "d_blank_corrected"
    elif getattr(batch, "memory_correction_applied", False) and "d_memory_corrected" in valid_data.columns:
        y_col = "d_memory_corrected"
    else:
        y_col = batch.config.target_column

    if (
        getattr(batch, "linearity_correction_applied", False)
        or getattr(batch, "blank_correction_applied", False)
        or getattr(batch, "memory_correction_applied", False)
    ):
        y_axis_label = f"Pre-Drift {batch.config.target_column} (‰)"
    else:
        y_axis_label = f"Raw {batch.config.target_column} (‰)"

    valid_data["canonical_name"] = valid_data["sample_name"].apply(
        lambda x: batch.get_canonical_name(x, batch.drift_monitors)
    )

    fig = go.Figure()

    unknowns = valid_data[valid_data["canonical_name"].isna()]
    if not unknowns.empty:
        fig.add_trace(
            go.Scatter(
                x=unknowns["row"].tolist(),
                y=unknowns[y_col].tolist(),
                mode="markers",
                name="Samples/Others",
                marker=dict(color="#94A3B8", size=7, opacity=0.65),
                text=unknowns["sample_name"].tolist(),
                hovertemplate="<b>%{text}</b><br>Row: %{x}<br>Value: %{y:.3f} ‰<extra></extra>",
            )
        )

    monitors = valid_data[valid_data["canonical_name"].notna()]
    for idx, (name, group) in enumerate(monitors.groupby("canonical_name")):
        fig.add_trace(
            go.Scatter(
                x=group["row"].tolist(),
                y=group[y_col].tolist(),
                mode="markers",
                name=f"Monitor: {name}",
                marker=dict(
                    size=10,
                    color=_PLOT_PALETTE[idx % len(_PLOT_PALETTE)],
                    line=dict(width=1, color="#0F172A"),
                ),
                text=group["sample_name"].tolist(),
                hovertemplate="<b>%{text}</b><br>Row: %{x}<br>Value: %{y:.3f} ‰<extra></extra>",
            )
        )

    drift_stage = batch.stages.get("drift") if hasattr(batch, "stages") else None
    if isinstance(drift_stage, QuadraticDriftStage) and not monitors.empty:
        x_q = np.linspace(float(monitors["row"].min()), float(monitors["row"].max()), 100)
        dr = x_q - drift_stage.r_ref
        y_q = drift_stage.c0 + drift_stage.c1 * dr + drift_stage.c2 * (dr**2)
        mon_name = drift_stage.resolved_monitor or drift_stage.monitor_name
        fig.add_trace(
            go.Scatter(
                x=x_q.tolist(),
                y=y_q.tolist(),
                mode="lines",
                name=f"{mon_name} Quadratic Fit",
                line=dict(color="#DC2626", dash="dash", width=2.2),
                hoverinfo="skip",
            )
        )
        eq_text = (
            f"<b>{html.escape(str(mon_name))} (Quadratic)</b><br>"
            f"y = {drift_stage.c0:.3f} + {drift_stage.c1:.4f}(r − {drift_stage.r_ref:.1f}) "
            f"+ {drift_stage.c2:.5f}(r − {drift_stage.r_ref:.1f})²<br>"
            f"R² = {drift_stage.r_squared:.4f}"
        )
        fig.add_annotation(
            xref="paper",
            yref="paper",
            x=0.02,
            y=0.98,
            text=eq_text,
            showarrow=False,
            align="left",
            bgcolor="rgba(255, 255, 255, 0.90)",
            bordercolor="#CBD5E1",
            borderwidth=1,
            font=dict(size=10, color="#0F172A"),
        )
    elif isinstance(drift_stage, BracketingDriftStage) and len(drift_stage.block_rows) >= 2:
        mon_name = drift_stage.resolved_monitor or drift_stage.monitor_name
        fig.add_trace(
            go.Scatter(
                x=drift_stage.block_rows.tolist(),
                y=drift_stage.block_means.tolist(),
                mode="lines+markers",
                name=f"{mon_name} Bracketing",
                line=dict(color="#DC2626", dash="dash", width=2.2),
                marker=dict(size=9, symbol="diamond", color="#DC2626"),
                hoverinfo="skip",
            )
        )
        fig.add_annotation(
            xref="paper",
            yref="paper",
            x=0.02,
            y=0.98,
            text=f"<b>{html.escape(str(mon_name))}</b>: Piecewise Bracketing ({len(drift_stage.block_rows)} blocks)",
            showarrow=False,
            align="left",
            bgcolor="rgba(255, 255, 255, 0.90)",
            bordercolor="#CBD5E1",
            borderwidth=1,
            font=dict(size=10, color="#0F172A"),
        )
    elif batch.drift_monitors:
        stats_df = batch.check_drift(use_working=False)
        for i, (name, stats) in enumerate(stats_df.iterrows()):
            monitor_rows = monitors[monitors["canonical_name"] == name]["row"]
            if monitor_rows.empty:
                continue

            x_min, x_max = monitor_rows.min(), monitor_rows.max()
            group = monitors[monitors["canonical_name"] == name]
            m = stats["Slope"]
            b = group[y_col].mean() - m * group["row"].mean()

            x_line = [float(x_min), float(x_max)]
            y_line = [float(m * x_min + b), float(m * x_max + b)]

            fig.add_trace(
                go.Scatter(
                    x=x_line,
                    y=y_line,
                    mode="lines",
                    name=f"{name} Trend",
                    line=dict(color="#DC2626", dash="dash", width=2.2),
                    hoverinfo="skip",
                )
            )

            eq_text = f"<b>{html.escape(str(name))}</b>: y = {m:.4f}x + {b:.4f}<br>R² = {stats['R_squared']:.4f}"
            fig.add_annotation(
                xref="paper",
                yref="paper",
                x=0.02,
                y=0.98 - (i * 0.11),
                text=eq_text,
                showarrow=False,
                align="left",
                bgcolor="rgba(255, 255, 255, 0.90)",
                bordercolor="#CBD5E1",
                borderwidth=1,
                font=dict(size=10, color="#0F172A"),
            )

    x_min, x_max = float(valid_data["row"].min()), float(valid_data["row"].max())
    y_min = float(valid_data[y_col].min())
    y_max = float(valid_data[y_col].max())
    y_pad = (y_max - y_min) * 0.08 if y_max != y_min else 1.0

    _apply_report_plot_style(
        fig,
        f"Drift Analysis ({batch.config.name} vs. Row)",
        height=400,
        xaxis_title="Injection (Row)",
        yaxis_title=y_axis_label,
        xaxis=dict(range=[x_min - 1, x_max + 1], autorange=False),
        yaxis=dict(range=[y_min - y_pad, y_max + y_pad], autorange=False),
    )
    return _fig_to_html(fig)


def _create_calibration_plot(batch: Any) -> str:  # pylint: disable=too-many-locals
    """Generates an interactive Plotly calibration plot."""
    if batch.strategy is None:
        return "<p>Process batch before generating calibration plot.</p>"

    valid_data = batch.replicates[~batch.replicates["excluded"]].copy()
    valid_data["canonical_name"] = valid_data["sample_name"].apply(lambda x: batch.get_canonical_name(x, batch.anchors))
    anchor_data = valid_data[valid_data["canonical_name"].notna()].copy()

    if anchor_data.empty:
        return "<p>No anchor data found.</p>"

    scale_str = getattr(batch.config, "scale", "")
    scale_suffix = f" vs. {scale_str}" if scale_str else ""

    if batch.strategy.__class__.__name__ == "SinglePointOffset" or anchor_data["canonical_name"].nunique() == 1:
        fig = go.Figure()
        anchor_names = anchor_data["canonical_name"].unique().tolist()

        for name in anchor_names:
            group = anchor_data[anchor_data["canonical_name"] == name]
            std_obj = batch.anchors[name]
            d_true = std_obj.d_true
            mean_meas = float(group["working_value"].mean())
            std_meas = float(group["working_value"].std()) if len(group) > 1 else 0.0

            fig.add_trace(
                go.Scatter(
                    x=group["row"].tolist(),
                    y=group["working_value"].tolist(),
                    mode="markers+lines",
                    name=f"{name} Measured Replicates",
                    marker=dict(size=10, color="#1D4ED8", line=dict(width=1, color="#0F172A")),
                    line=dict(color="#93C5FD", width=1.5, dash="dot"),
                    text=group["sample_name"].tolist(),
                    hovertemplate="<b>Row %{x} (%{text})</b><br>Measured Working δ: %{y:.3f} ‰<extra></extra>",
                )
            )

            x_min, x_max = float(valid_data["row"].min()), float(valid_data["row"].max())
            x_pad = (x_max - x_min) * 0.05 if x_max != x_min else 1.0

            fig.add_shape(
                type="line",
                x0=x_min - x_pad,
                x1=x_max + x_pad,
                y0=d_true,
                y1=d_true,
                line=dict(color="#059669", width=2, dash="dash"),
            )
            fig.add_shape(
                type="line",
                x0=x_min - x_pad,
                x1=x_max + x_pad,
                y0=mean_meas,
                y1=mean_meas,
                line=dict(color="#1D4ED8", width=1.5, dash="dashdot"),
            )

            offset_val = getattr(batch.strategy, "offset", mean_meas - d_true)
            eq_text = (
                f"<b>Single-Point Offset Normalization</b><br>"
                f"<b>Anchor:</b> {html.escape(str(name))}<br>"
                f"<b>Certified (δ<sub>true</sub>):</b> {d_true:.2f} ‰{html.escape(scale_suffix)}<br>"
                f"<b>Mean Measured:</b> {mean_meas:.3f} ± {std_meas:.3f} ‰<br>"
                f"<b>Offset (Δδ):</b> {offset_val:+.3f} ‰"
            )
            fig.add_annotation(
                xref="paper",
                yref="paper",
                x=0.02,
                y=0.96,
                text=eq_text,
                showarrow=False,
                align="left",
                bgcolor="rgba(255, 255, 255, 0.90)",
                bordercolor="#CBD5E1",
                borderwidth=1,
                font=dict(size=10, color="#0F172A"),
            )

        _apply_report_plot_style(
            fig,
            f"Single-Point Offset Normalization ({batch.config.name})",
            height=400,
            xaxis_title="Injection Sequence (Row)",
            yaxis_title=f"Pre-Calibration δ ({batch.config.target_column})",
        )
        return _fig_to_html(fig)

    anchor_data["d_true"] = anchor_data["canonical_name"].apply(lambda x: batch.anchors[x].d_true)
    fig = go.Figure()

    for idx, (name, group) in enumerate(anchor_data.groupby("canonical_name")):
        fig.add_trace(
            go.Scatter(
                x=group["d_true"].tolist(),
                y=group["working_value"].tolist(),
                mode="markers",
                name=name,
                marker=dict(
                    size=10,
                    color=_PLOT_PALETTE[idx % len(_PLOT_PALETTE)],
                    line=dict(width=1, color="#0F172A"),
                ),
                text=group["sample_name"].tolist(),
                hovertemplate="<b>%{text}</b><br>True: %{x:.3f} ‰<br>Measured: %{y:.3f} ‰<extra></extra>",
            )
        )

    t_min, t_max = anchor_data["d_true"].min(), anchor_data["d_true"].max()
    pad = (t_max - t_min) * 0.1 if t_max != t_min else 1.0
    t_line = np.linspace(t_min - pad, t_max + pad, 100).tolist()

    m = batch.strategy.slope
    b = batch.strategy.intercept
    y_line = [float(m * t + b) for t in t_line]

    fig.add_trace(
        go.Scatter(
            x=t_line,
            y=y_line,
            mode="lines",
            name=f"{batch.strategy.__class__.__name__} Fit",
            line=dict(color="#D97706", width=2.4),
            hoverinfo="skip",
        )
    )

    eq_text = (
        f"<b>{batch.strategy.__class__.__name__}</b><br>y = {m:.4f}x + {b:.4f}<br>R² = {batch.strategy.r_squared:.4f}"
    )
    fig.add_annotation(
        xref="paper",
        yref="paper",
        x=0.04,
        y=0.96,
        text=eq_text,
        showarrow=False,
        align="left",
        bgcolor="rgba(255, 255, 255, 0.90)",
        bordercolor="#CBD5E1",
        borderwidth=1,
        font=dict(size=10, color="#0F172A"),
    )

    x_min, x_max = float(anchor_data["d_true"].min()), float(anchor_data["d_true"].max())
    y_min = float(anchor_data["working_value"].min())
    y_max = float(anchor_data["working_value"].max())
    x_pad = (x_max - x_min) * 0.08 if x_max != x_min else 1.0
    y_pad = (y_max - y_min) * 0.08 if y_max != y_min else 1.0

    _apply_report_plot_style(
        fig,
        f"Calibration Curve: {batch.config.name}",
        height=400,
        xaxis_title=f"Reference Value (True ‰{scale_suffix})",
        yaxis_title=_get_working_y_label(batch),
        xaxis=dict(range=[x_min - x_pad, x_max + x_pad], autorange=False),
        yaxis=dict(range=[y_min - y_pad, y_max + y_pad], autorange=False),
    )
    return _fig_to_html(fig)


def _match_linearity_substance(batch: Any, valid_data: pd.DataFrame, substance: Optional[str]) -> pd.DataFrame:
    """Helper to filter replicates matching the linearity reference substance."""
    if not substance:
        return valid_data
    if hasattr(batch, "match_substance_rows"):
        return batch.match_substance_rows(valid_data, substance)
    mask = valid_data["sample_name"].str.contains(substance, case=False, na=False, regex=False)
    return valid_data[mask] if mask.any() else pd.DataFrame()


def _create_linearity_plot(batch: Any) -> str:  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Generates an interactive Plotly linearity plot (Delta vs Signal Area/Amplitude)."""
    if not getattr(batch, "linearity_correction_applied", False) and not getattr(batch, "linearity_info", None):
        return "<p>No linearity correction applied.</p>"

    lin_info = getattr(batch, "linearity_info", None)
    area_col = lin_info.get("area_column") if isinstance(lin_info, dict) else None
    if not area_col or area_col not in batch.replicates.columns:
        try:
            area_col = batch.detect_area_column()
        except ValueError:
            return "<p>Area column not available for linearity plot.</p>"

    valid_data = batch.replicates[~batch.replicates["excluded"]].copy()
    if valid_data.empty:
        return "<p>No valid data for linearity plot.</p>"

    fig = go.Figure()
    is_direct = getattr(batch, "linearity_is_direct", False)
    substance = getattr(batch, "linearity_substance_used", None)
    if is_direct and (not substance or substance == "Manual Input"):
        blank_mask = (
            batch.is_blank_mask(valid_data)
            if hasattr(batch, "is_blank_mask")
            else pd.Series(False, index=valid_data.index)
        )
        sub_data = valid_data[~blank_mask]
    else:
        sub_data = _match_linearity_substance(batch, valid_data, substance)

    if not sub_data.empty:
        if "pre_linearity_working_value" in sub_data.columns:
            y_col = "pre_linearity_working_value"
            y_label = "Blank-Corrected δ (‰)" if batch.blank_correction_applied else "Pre-Linearity δ (‰)"
        elif "working_value" in sub_data.columns:
            y_col = "working_value"
            y_label = "Working δ (‰)"
        else:
            y_col = batch.config.target_column
            y_label = f"Raw {batch.config.target_column} (‰)"

        for idx, (name, group) in enumerate(sub_data.groupby("sample_name")):
            fig.add_trace(
                go.Scatter(
                    x=group[area_col].tolist(),
                    y=group[y_col].tolist(),
                    mode="markers",
                    name=name,
                    marker=dict(
                        size=10,
                        color=_PLOT_PALETTE[idx % len(_PLOT_PALETTE)],
                        line=dict(width=1, color="#0F172A"),
                    ),
                    text=group["row"].tolist(),
                    hovertemplate="<b>Row %{text}</b><br>Area: %{x:.3f}<br>δ: %{y:.3f} ‰<extra></extra>",
                )
            )

        x_vals = pd.to_numeric(sub_data[area_col], errors="coerce").dropna().tolist()
        y_vals = pd.to_numeric(sub_data[y_col], errors="coerce").dropna().tolist()
    else:
        x_vals, y_vals = [], []
        y_label = "δ (‰)"

    slope = getattr(batch, "linearity_slope", None)
    ci_95 = getattr(batch, "linearity_ci95", None)
    r2 = getattr(batch, "linearity_r2", None)
    is_direct = getattr(batch, "linearity_is_direct", False)
    area_ref = getattr(batch, "linearity_area_ref", "N/A")

    if slope is not None and len(x_vals) >= 2:
        x_min, x_max = float(min(x_vals)), float(max(x_vals))
        y_mean = float(np.mean(y_vals))
        x_mean = float(np.mean(x_vals))
        intercept = y_mean - slope * x_mean

        x_line = [x_min, x_max]
        y_line = [slope * x_min + intercept, slope * x_max + intercept]

        fig.add_trace(
            go.Scatter(
                x=x_line,
                y=y_line,
                mode="lines",
                name=f"Linearity Slope ({slope:.5f})",
                line=dict(color="#D97706", dash="dash", width=2.2),
                hoverinfo="skip",
            )
        )

        if is_direct:
            eq_text = (
                f"<b>Linearity Slope:</b> {slope:.5f} ‰/unit<br>"
                f"<b>Source:</b> Direct Input (Transferred Slope)<br>"
                f"<b>Ref Area (A<sub>ref</sub>):</b> {area_ref}"
            )
        else:
            ci_str = f"± {ci_95:.5f}" if ci_95 is not None else "N/A"
            r2_str = f"{r2:.4f}" if r2 is not None else "N/A"
            eq_text = (
                f"<b>Slope:</b> {slope:.5f} ‰/unit<br>"
                f"<b>95% CI:</b> {ci_str}<br>"
                f"<b>R²:</b> {r2_str}<br>"
                f"<b>Ref Area (A<sub>ref</sub>):</b> {area_ref}"
            )

        fig.add_annotation(
            xref="paper",
            yref="paper",
            x=0.02,
            y=0.95,
            text=eq_text,
            showarrow=False,
            align="left",
            bgcolor="rgba(255, 255, 255, 0.90)",
            bordercolor="#CBD5E1",
            borderwidth=1,
            font=dict(size=10, color="#0F172A"),
        )
    elif slope is not None and is_direct:
        eq_text = (
            f"<b>Linearity Correction Applied</b><br>"
            f"<b>Slope:</b> {slope:.5f} ‰/unit<br>"
            f"<b>Source:</b> Direct Input (Transferred Slope)<br>"
            f"<b>Ref Area (A<sub>ref</sub>):</b> {area_ref}"
        )
        fig.add_annotation(
            xref="paper",
            yref="paper",
            x=0.02,
            y=0.95,
            text=eq_text,
            showarrow=False,
            align="left",
            bgcolor="rgba(255, 255, 255, 0.90)",
            bordercolor="#CBD5E1",
            borderwidth=1,
            font=dict(size=10, color="#0F172A"),
        )

    extra_layout: Dict[str, Any] = {}
    if x_vals and y_vals:
        x_min, x_max = float(min(x_vals)), float(max(x_vals))
        y_min, y_max = float(min(y_vals)), float(max(y_vals))
        x_pad = (x_max - x_min) * 0.08 if x_max != x_min else 1.0
        y_pad = (y_max - y_min) * 0.08 if y_max != y_min else 1.0
        extra_layout["xaxis"] = dict(range=[x_min - x_pad, x_max + x_pad], autorange=False)
        extra_layout["yaxis"] = dict(range=[y_min - y_pad, y_max + y_pad], autorange=False)

    _apply_report_plot_style(
        fig,
        f"Linearity Dependence ({batch.config.name} vs. {area_col})",
        height=400,
        xaxis_title=f"Signal Intensity / Peak Area ({area_col})",
        yaxis_title=y_label,
        **extra_layout,
    )
    return _fig_to_html(fig)


def _create_uncertainty_budget_plot(batch: Any) -> Optional[str]:
    """Generates a horizontal 100% stacked Plotly bar chart of ISO 17025 variance contributions."""
    if getattr(batch, "summary", None) is None:
        return None
    budget = (
        batch.get_uncertainty_budget(round_decimals=None)
        if hasattr(batch, "get_uncertainty_budget")
        else batch.uncertainty_budget
    )
    if budget.empty:
        return None

    samples = [str(idx) for idx in budget.index]
    fig = go.Figure()
    for col, label, color in _BUDGET_COMPONENTS:
        if col in budget.columns:
            fig.add_trace(
                go.Bar(
                    y=samples,
                    x=budget[col].tolist(),
                    name=label,
                    orientation="h",
                    marker=dict(color=color),
                    hovertemplate=f"<b>%{{y}}</b><br>{label}: %{{x:.1f}}%<extra></extra>",
                )
            )

    height = max(320, min(680, 38 * len(samples) + 140))
    _apply_report_plot_style(
        fig,
        f"Uncertainty Variance Contribution — {batch.config.name}",
        height=height,
        barmode="stack",
        xaxis_title="Variance Contribution (%)",
        yaxis_title="Sample / Group",
        xaxis=dict(range=[0, 100]),
    )
    return _fig_to_html(fig)


def _format_results_for_html(df: pd.DataFrame) -> pd.DataFrame:
    """Replaces infinite effective degrees-of-freedom values with '∞' for clean HTML display."""
    out = df.copy()
    for col in out.columns:
        if col == "eff_dof" or str(col).startswith("eff_dof_"):
            out[col] = out[col].apply(
                lambda v: (
                    "∞"
                    if pd.notna(v) and np.isinf(float(v))
                    else (round(float(v), 1) if pd.notna(v) and isinstance(v, (int, float, np.number)) else v)
                )
            )
    return out


def _fmt_cell(val: Any, decimals: Optional[int] = None) -> str:
    """Formats a scalar table cell safely with HTML escaping."""
    if val is None or (isinstance(val, (float, np.floating)) and np.isnan(val)):
        return "—"
    if isinstance(val, str):
        return html.escape(val) if val else "—"
    try:
        if pd.isna(val):
            return "—"
    except (TypeError, ValueError):
        pass
    if isinstance(val, (bool, np.bool_)):
        return "True" if bool(val) else "False"
    if isinstance(val, (int, np.integer)):
        return str(int(val))
    if isinstance(val, (float, np.floating)):
        fval = float(val)
        if np.isinf(fval):
            return "∞"
        if decimals is not None:
            return f"{fval:.{decimals}f}"
        return str(fval)
    return html.escape(str(val))


def _render_html_table(
    headers: Sequence[Tuple[str, str, Optional[str], Optional[str], bool]],
    rows: Sequence[Sequence[Tuple[str, bool, bool]]],
    row_classes: Optional[Sequence[str]] = None,
) -> str:
    """
    Renders a styled semantic HTML table.
    Each header tuple is `(raw_col, display_label, tooltip, fixed_style, is_numeric)`.
    Each cell tuple is `(content_or_html, is_raw_html, is_numeric)`.
    Notice: `"Sample Identifier"` and plain metadata columns intentionally emit clean `<th>Label</th>`
    without extra attributes for backward-compatible HTML markup.
    """
    parts: List[str] = ['<table class="table"><thead><tr>']
    for raw_col, label, tip, fixed_style, is_num in headers:
        if raw_col in ("__sample__", "__meta__"):
            parts.append(f"<th>{html.escape(label)}</th>")
        else:
            attrs: List[str] = []
            if is_num:
                attrs.append('class="num"')
            if raw_col:
                attrs.append(f'data-col="{html.escape(raw_col)}"')
            if tip:
                attrs.append(f'title="{html.escape(tip)}"')
            if fixed_style:
                attrs.append(f'style="{html.escape(fixed_style)}"')
            attr_str = (" " + " ".join(attrs)) if attrs else ""
            parts.append(f"<th{attr_str}>{html.escape(label)}</th>")
    parts.append("</tr></thead><tbody>")

    for r_idx, row_cells in enumerate(rows):
        r_cls = row_classes[r_idx] if row_classes and r_idx < len(row_classes) else ""
        tr_open = f'<tr class="{html.escape(r_cls)}">' if r_cls else "<tr>"
        parts.append(tr_open)
        for content, is_raw_html, is_num in row_cells:
            td_open = '<td class="num">' if is_num else "<td>"
            body = content if is_raw_html else html.escape(content)
            parts.append(f"{td_open}{body}</td>")
        parts.append("</tr>")

    parts.append("</tbody></table>")
    return "".join(parts)


def _column_meta_for(col: str, target_col: str) -> Tuple[str, Optional[str], Optional[int], bool, bool]:
    """
    Returns `(display_label, tooltip, decimals, is_numeric, is_known_metric)` for known result columns.
    Unknown columns (e.g. attached user metadata) return `is_known_metric=False` so headers stay exact.
    """
    if col == f"corrected_{target_col}":
        return (
            f"Calibrated {target_col} (‰)",
            "Scale-normalized mean δ value in per mil (‰).",
            3,
            True,
            True,
        )
    known: Dict[str, Tuple[str, str, Optional[int], bool]] = {
        "combined_uncertainty": (
            "u_c (k=1, ‰)",
            "Combined standard uncertainty (1σ, k=1) via joint Kragten propagation.",
            3,
            True,
        ),
        "expanded_uncertainty": (
            "Expanded U (95%, ‰)",
            "95% expanded uncertainty U = k × u_c via Welch-Satterthwaite effective DoF.",
            3,
            True,
        ),
        "coverage_factor": (
            "k",
            "Student-t coverage factor at 95% confidence for the effective degrees of freedom.",
            2,
            True,
        ),
        "eff_dof": (
            "Eff. DoF (ν_eff)",
            "Welch-Satterthwaite effective degrees of freedom (∞ indicates pure Type B / large-N normal).",
            None,
            True,
        ),
        "count": ("n", "Number of included replicate injections.", None, True),
        "d_excess": ("d-excess (‰)", "Deuterium excess: δ2H − 8 × δ18O (‰).", 2, True),
        "u_d_excess": ("u(d-excess) (‰)", "Propagated 1σ uncertainty on d-excess (‰).", 2, True),
        "CN_mass_ratio": ("C/N (mass)", "Elemental C/N mass ratio (%C / %N).", 2, True),
        "CN_atomic_ratio": ("C/N (atomic)", "Molar atomic C/N ratio ((%C / %N) × 14.0067 / 12.011).", 2, True),
        "u_CN_atomic_ratio": ("u(C/N atomic)", "Propagated 1σ uncertainty on atomic C/N ratio.", 2, True),
    }
    if col in known:
        lbl, tip, dec, is_num = known[col]
        return (lbl, tip, dec, is_num, True)
    if col.startswith("weight_pct_"):
        el = col.replace("weight_pct_", "")
        return (f"%{el} (wt%)", f"Calibrated elemental weight percent %{el} (0–100 scale).", 2, True, True)
    if col.startswith("u_weight_pct_"):
        el = col.replace("u_weight_pct_", "")
        return (f"u(%{el}) (1σ)", f"Combined 1σ uncertainty on %{el} (wt%).", 2, True, True)
    return (col, None, None, False, False)


def _build_results_table_html(batch: Any) -> str:
    """Formats a processed Batch's calibrated results table with tooltips and clean formatting."""
    if getattr(batch, "summary", None) is None:
        return "<p><i>Batch not yet processed. Run .process() to see results.</i></p>"

    raw_rep = batch.get_report(round_decimals=3) if hasattr(batch, "get_report") else batch.report
    results_df = _format_results_for_html(raw_rep).reset_index()
    results_df.rename(columns={"group_name": "Sample Identifier", "index": "Sample Identifier"}, inplace=True)

    target_col = batch.config.target_column
    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = []
    col_specs: List[Tuple[str, Optional[int], bool]] = []
    for col in results_df.columns:
        col_s = str(col)
        if col_s == "Sample Identifier":
            headers.append(("__sample__", "Sample Identifier", None, None, False))
            col_specs.append((col_s, None, False))
        else:
            lbl, tip, dec, is_num, is_known = _column_meta_for(col_s, target_col)
            if is_known:
                headers.append((col_s, lbl, tip, None, is_num))
                col_specs.append((col_s, dec, is_num))
            else:
                # Preserve exact plain <th>{col}</th> for metadata columns (e.g. <th>Site</th>)
                is_num_meta = pd.api.types.is_numeric_dtype(results_df[col])
                headers.append(("__meta__", col_s, None, None, is_num_meta))
                col_specs.append((col_s, None, is_num_meta))

    rows: List[List[Tuple[str, bool, bool]]] = []
    for _, row in results_df.iterrows():
        cells: List[Tuple[str, bool, bool]] = []
        for col_s, dec, is_num in col_specs:
            val = row[col_s]
            if col_s == "Sample Identifier":
                cells.append((f"<strong>{html.escape(str(val))}</strong>", True, False))
            elif col_s == "eff_dof":
                cells.append((_fmt_cell(val, None), False, True))
            else:
                cells.append((_fmt_cell(val, dec), False, is_num))
        rows.append(cells)

    return _render_html_table(headers, rows)


def _format_qaqc_table_html(batch: Any, include_units: bool = False) -> Optional[str]:
    """Formats a processed Batch's QA/QC table as HTML with Pass/Fail pills, or returns None."""
    if getattr(batch, "summary", None) is None or batch.qaqc.empty:
        return None
    df_qc = batch.get_qaqc(round_decimals=3).copy() if hasattr(batch, "get_qaqc") else batch.qaqc.copy()
    df_qc = df_qc.reset_index()
    df_qc.rename(columns={"group_name": "Sample Identifier", "index": "Sample Identifier"}, inplace=True)

    tcol = batch.config.target_column
    has_within = "Within_Unc" in df_qc.columns

    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = [
        ("__sample__", "Sample Identifier", None, None, False),
    ]
    if has_within:
        headers.append(
            (
                "Status",
                "Status",
                "Pass when |E_n| ≤ 1.0 (measured agrees with certified within combined k=2 uncertainty).",
                None,
                False,
            )
        )

    col_meta: Dict[str, Tuple[str, str, int]] = {
        "True_Value": ("True Value (‰)" if include_units else "Certified (‰)", "Certified reference δ value (‰).", 3),
        "u_True": ("u_cert (1σ, ‰)", "Certified 1σ (k=1) standard uncertainty (‰).", 3),
        f"corrected_{tcol}": (
            f"Measured {tcol} (‰)" if include_units else "Measured (‰)",
            "Calibrated control mean (‰).",
            3,
        ),
        "combined_uncertainty": ("u_c (1σ, ‰)", "Combined 1σ standard uncertainty (‰).", 3),
        "Bias": ("Bias (‰)", "Measured minus certified value (‰).", 3),
        "En_Score": ("|E_n|", "ISO Guide 33 normalized error: |Bias| / (2 × √(u_c² + u_cert²)). Pass ≤ 1.0.", 3),
    }

    display_cols: List[str] = []
    for col in df_qc.columns:
        col_s = str(col)
        if col_s in ("Sample Identifier", "Within_Unc"):
            continue
        display_cols.append(col_s)
        if col_s in col_meta:
            lbl, tip, _ = col_meta[col_s]
            headers.append((col_s, lbl, tip, None, True))
        else:
            headers.append((col_s, col_s, None, None, pd.api.types.is_numeric_dtype(df_qc[col])))

    rows: List[List[Tuple[str, bool, bool]]] = []
    for _, row in df_qc.iterrows():
        cells: List[Tuple[str, bool, bool]] = [
            (f"<strong>{html.escape(str(row['Sample Identifier']))}</strong>", True, False)
        ]
        if has_within:
            passed = bool(row["Within_Unc"])
            badge_cls = "badge-success" if passed else "badge-danger"
            badge_lbl = "Pass" if passed else "Fail"
            cells.append((f'<span class="badge {badge_cls}">{badge_lbl}</span>', True, False))
        for col_s in display_cols:
            dec = col_meta[col_s][2] if col_s in col_meta else None
            is_num = col_s in col_meta or pd.api.types.is_numeric_dtype(df_qc[col_s])
            cells.append((_fmt_cell(row[col_s], dec), False, is_num))
        rows.append(cells)

    return _render_html_table(headers, rows)


def _build_budget_table_html(batch: Any) -> Optional[str]:
    """Formats the ISO 17025 uncertainty budget with inline percentage progress bars."""
    if getattr(batch, "summary", None) is None:
        return None
    budget_df = (
        batch.get_uncertainty_budget(round_decimals=2).reset_index()
        if hasattr(batch, "get_uncertainty_budget")
        else batch.uncertainty_budget.copy().reset_index()
    )
    if budget_df.empty:
        return None
    budget_df.rename(columns={"group_name": "Sample Identifier", "index": "Sample Identifier"}, inplace=True)

    comp_lookup = {col: (label, color) for col, label, color in _BUDGET_COMPONENTS}
    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = [
        ("__sample__", "Sample Identifier", None, None, False),
    ]
    data_cols: List[str] = []
    for col in budget_df.columns:
        col_s = str(col)
        if col_s == "Sample Identifier":
            continue
        data_cols.append(col_s)
        if col_s == "combined_uncertainty":
            headers.append((col_s, "u_c (k=1, ‰)", "Combined 1σ standard uncertainty (‰).", None, True))
        elif col_s in comp_lookup:
            lbl, _ = comp_lookup[col_s]
            headers.append((col_s, f"{lbl} (%)", f"Share of combined variance from {lbl.lower()}.", None, True))
        else:
            headers.append((col_s, col_s, None, None, True))

    rows: List[List[Tuple[str, bool, bool]]] = []
    for _, row in budget_df.iterrows():
        cells: List[Tuple[str, bool, bool]] = [
            (f"<strong>{html.escape(str(row['Sample Identifier']))}</strong>", True, False)
        ]
        for col_s in data_cols:
            val = row[col_s]
            if col_s in comp_lookup and pd.notna(val):
                pct = max(0.0, min(100.0, float(val)))
                _, color = comp_lookup[col_s]
                bar_html = (
                    '<div class="bar-cell">'
                    f'<div class="bar-track"><div class="bar-fill" style="width: {pct:.1f}%; background: {color};"></div></div>'
                    f'<span class="bar-val">{pct:.1f}%</span>'
                    "</div>"
                )
                cells.append((bar_html, True, False))
            else:
                cells.append((_fmt_cell(val, 3 if col_s == "combined_uncertainty" else 2), False, True))
        rows.append(cells)

    return _render_html_table(headers, rows)


def _build_standards_reference_table_html(batch: Any) -> Optional[str]:
    """Builds an ISO 17025 traceability table of registered Anchors, Controls, and Drift Monitors."""
    reg_maps = (
        ("Anchor", getattr(batch, "anchors", {})),
        ("QC Control", getattr(batch, "controls", {})),
        ("Drift Monitor", getattr(batch, "drift_monitors", {})),
    )
    roles_by_name: Dict[str, List[str]] = {}
    std_by_name: Dict[str, Any] = {}
    for role_lbl, reg in reg_maps:
        for cname, std_obj in reg.items():
            roles_by_name.setdefault(cname, []).append(role_lbl)
            std_by_name.setdefault(cname, std_obj)

    if not std_by_name:
        return None

    df = getattr(batch, "replicates", pd.DataFrame())
    valid = df[~df["excluded"]] if not df.empty and "excluded" in df.columns else df
    val_col = "working_value" if not valid.empty and "working_value" in valid.columns else batch.config.target_column

    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = [
        ("material", "Material", "Canonical reference material name.", None, False),
        ("roles", "Role(s)", "Assigned calibration or QA/QC roles in this sequence.", None, False),
        ("scale", "Scale", "International reference scale.", None, False),
        ("d_true", "Certified δ (‰)", "Assigned certified value in per mil (‰).", None, True),
        ("u_true", "u_cert (1σ, ‰)", "Certified 1σ (k=1) standard uncertainty.", None, True),
        ("n_valid", "n (valid)", "Number of included injections matching this standard.", None, True),
        ("working_mean", "Working Mean (‰)", "Mean pre-calibration working value across valid injections.", None, True),
        ("working_sd", "Working SD (‰)", "Sample standard deviation across valid injections.", None, True),
    ]

    rows: List[List[Tuple[str, bool, bool]]] = []
    for cname, std_obj in std_by_name.items():
        if not valid.empty and "sample_name" in valid.columns:
            matched = valid[valid["sample_name"].apply(std_obj.matches)]
            vals = (
                pd.to_numeric(matched[val_col], errors="coerce").dropna()
                if val_col in matched.columns
                else pd.Series(dtype=float)
            )
        else:
            vals = pd.Series(dtype=float)
        n_v = int(len(vals))
        w_mean = float(vals.mean()) if n_v > 0 else np.nan
        w_sd = float(vals.std(ddof=1)) if n_v > 1 else np.nan

        role_badges = " ".join(
            f'<span class="badge {"badge-info" if r == "Anchor" else ("badge-success" if r == "QC Control" else "badge-neutral")}">{html.escape(r)}</span>'
            for r in roles_by_name[cname]
        )
        rows.append(
            [
                (f"<strong>{html.escape(str(cname))}</strong>", True, False),
                (role_badges, True, False),
                (std_obj.scale or getattr(batch.config, "scale", "") or "—", False, False),
                (_fmt_cell(float(std_obj.d_true), 3), False, True),
                (_fmt_cell(float(std_obj.u_true), 3), False, True),
                (str(n_v), False, True),
                (_fmt_cell(w_mean, 3), False, True),
                (_fmt_cell(w_sd, 3), False, True),
            ]
        )

    return _render_html_table(headers, rows)


def _build_replicates_table_html(batch: Any) -> Optional[str]:
    """Builds an injection-level replicates and exclusions audit table."""
    df = getattr(batch, "replicates", pd.DataFrame())
    if df.empty:
        return None

    target_col = batch.config.target_column
    amp_col = getattr(batch.config, "amplitude_column", "") or ""
    area_col = batch.find_preferred_area_column(df) if hasattr(batch, "find_preferred_area_column") else None

    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = [
        ("status", "Status", "Whether injection was included or excluded from calibration.", None, False),
    ]
    if "row" in df.columns:
        headers.append(("row", "Row", "Sequential injection row number.", None, True))
    headers.append(("__sample__", "Sample Identifier", None, None, False))
    if target_col in df.columns:
        headers.append((target_col, f"Raw {target_col} (‰)", "Raw machine delta prior to pre-calibration.", None, True))
    if "working_value" in df.columns:
        headers.append(
            ("working_value", "Working δ (‰)", "Pre-calibration corrected delta used for scale fit.", None, True)
        )
    if amp_col and amp_col in df.columns:
        headers.append((amp_col, f"Signal ({amp_col})", "Peak amplitude / intensity.", None, True))
    if area_col and area_col in df.columns and area_col != amp_col:
        headers.append((area_col, f"Area ({area_col})", "Integrated peak area.", None, True))
    if "amount" in df.columns and df["amount"].notna().any():
        headers.append(("amount", "Amount", "Sample mass / amount.", None, True))

    rows: List[List[Tuple[str, bool, bool]]] = []
    row_classes: List[str] = []
    sorted_df = df.sort_values("row") if "row" in df.columns else df
    for _, r in sorted_df.iterrows():
        is_excl = bool(r.get("excluded", False))
        row_classes.append("row-excluded" if is_excl else "")
        badge = (
            '<span class="badge badge-danger">Excluded</span>'
            if is_excl
            else '<span class="badge badge-success">Included</span>'
        )
        cells: List[Tuple[str, bool, bool]] = [(badge, True, False)]
        if "row" in df.columns:
            cells.append((_fmt_cell(r.get("row")), False, True))
        cells.append((html.escape(str(r.get("sample_name", ""))), True, False))
        if target_col in df.columns:
            cells.append((_fmt_cell(r.get(target_col), 3), False, True))
        if "working_value" in df.columns:
            cells.append((_fmt_cell(r.get("working_value"), 3), False, True))
        if amp_col and amp_col in df.columns:
            cells.append((_fmt_cell(r.get(amp_col), 1), False, True))
        if area_col and area_col in df.columns and area_col != amp_col:
            cells.append((_fmt_cell(r.get(area_col), 2), False, True))
        if "amount" in df.columns and df["amount"].notna().any():
            cells.append((_fmt_cell(r.get("amount"), 3), False, True))
        rows.append(cells)

    return _render_html_table(headers, rows, row_classes=row_classes)


def _build_mc_section_context(batch: Any, mc_result: Optional[pd.DataFrame]) -> Optional[Dict[str, Any]]:
    """Prepares GUM-S1 Monte Carlo agreement summary and HTML table when provided."""
    if mc_result is None or not isinstance(mc_result, pd.DataFrame) or mc_result.empty:
        return None

    mc_df = mc_result.copy()
    agreement: Optional[Dict[str, Any]] = None
    if getattr(batch, "summary", None) is not None and "mc_std" in mc_df.columns:
        rep = batch.get_report(round_decimals=None) if hasattr(batch, "get_report") else batch.report
        if "combined_uncertainty" in rep.columns:
            joined = rep[["combined_uncertainty"]].join(mc_df[["mc_std"]], how="inner").dropna()
            if not joined.empty:
                abs_diff = (joined["mc_std"] - joined["combined_uncertainty"]).abs()
                denom = joined["combined_uncertainty"].replace(0.0, np.nan)
                rel_pct = (abs_diff / denom * 100.0).dropna()
                agreement = {
                    "n_groups": int(len(joined)),
                    "median_abs_diff": float(abs_diff.median()),
                    "max_abs_diff": float(abs_diff.max()),
                    "max_rel_pct": float(rel_pct.max()) if not rel_pct.empty else 0.0,
                }

    disp = mc_df.reset_index()
    disp.rename(columns={"group_name": "Sample Identifier", "index": "Sample Identifier"}, inplace=True)
    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = []
    col_labels = {
        "mc_mean": ("MC Mean (‰)", "Monte Carlo ensemble mean across simulation trials."),
        "mc_std": ("MC u_c (1σ, ‰)", "Monte Carlo standard deviation (k=1 equivalent to Kragten u_c)."),
        "mc_ci_low": ("95% CI Low (‰)", "Lower 2.5% empirical quantile."),
        "mc_ci_high": ("95% CI High (‰)", "Upper 97.5% empirical quantile."),
        "mc_half_width": ("MC Half-Width (‰)", "Half of the 95% Monte Carlo coverage interval."),
    }
    for col in disp.columns:
        col_s = str(col)
        if col_s == "Sample Identifier":
            headers.append(("__sample__", "Sample Identifier", None, None, False))
        elif col_s in col_labels:
            lbl, tip = col_labels[col_s]
            headers.append((col_s, lbl, tip, None, True))
        else:
            headers.append((col_s, col_s, None, None, pd.api.types.is_numeric_dtype(disp[col])))

    rows: List[List[Tuple[str, bool, bool]]] = []
    for _, row in disp.iterrows():
        cells: List[Tuple[str, bool, bool]] = []
        for col in disp.columns:
            col_s = str(col)
            if col_s == "Sample Identifier":
                cells.append((f"<strong>{html.escape(str(row[col]))}</strong>", True, False))
            else:
                is_num = col_s in col_labels or pd.api.types.is_numeric_dtype(disp[col])
                cells.append((_fmt_cell(row[col], 4 if is_num else None), False, is_num))
        rows.append(cells)

    return {"agreement": agreement, "table_html": _render_html_table(headers, rows)}


def _build_homogeneity_context(homogeneity_result: Any) -> Optional[Dict[str, Any]]:
    """Extracts structured metrics from an ISO 13528 / Guide 35 HomogeneityResult."""
    if homogeneity_result is None:
        return None
    if is_dataclass(homogeneity_result) and not isinstance(homogeneity_result, type):
        data = asdict(homogeneity_result)
    elif isinstance(homogeneity_result, dict):
        data = dict(homogeneity_result)
    else:
        return None
    return data


def _build_pt_scores_table_html(pt_scores: Optional[pd.DataFrame]) -> Optional[str]:
    """Formats an ISO 13528 PT scoring table as styled HTML."""
    if pt_scores is None or not isinstance(pt_scores, pd.DataFrame) or pt_scores.empty:
        return None
    disp = pt_scores.copy().reset_index()
    if "index" in disp.columns and "sample_name" not in disp.columns:
        disp.rename(columns={"index": "Sample Identifier"}, inplace=True)
    elif "sample_name" in disp.columns:
        disp.rename(columns={"sample_name": "Sample Identifier"}, inplace=True)
    elif "group_name" in disp.columns:
        disp.rename(columns={"group_name": "Sample Identifier"}, inplace=True)

    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = []
    for col in disp.columns:
        col_s = str(col)
        if col_s == "Sample Identifier":
            headers.append(("__sample__", "Sample Identifier", None, None, False))
        else:
            is_num = pd.api.types.is_numeric_dtype(disp[col])
            headers.append((col_s, col_s, None, None, is_num))

    rows: List[List[Tuple[str, bool, bool]]] = []
    for _, row in disp.iterrows():
        cells: List[Tuple[str, bool, bool]] = []
        for col in disp.columns:
            col_s = str(col)
            val = row[col]
            if col_s == "Sample Identifier":
                cells.append((f"<strong>{html.escape(str(val))}</strong>", True, False))
            elif "classification" in col_s.lower() and pd.notna(val):
                txt = str(val).strip()
                low = txt.lower()
                cls = (
                    "badge-success"
                    if low == "satisfactory"
                    else ("badge-warning" if low == "questionable" else "badge-danger")
                )
                cells.append((f'<span class="badge {cls}">{html.escape(txt.title())}</span>', True, False))
            else:
                is_num = pd.api.types.is_numeric_dtype(disp[col])
                cells.append((_fmt_cell(val, 3 if is_num else None), False, is_num))
        rows.append(cells)

    return _render_html_table(headers, rows)


def _extract_iso_info(batch: Any) -> Dict[str, Any]:
    """Extracts batch lineage metadata and summary KPIs for HTML template rendering."""
    lin_applied = getattr(batch, "linearity_correction_applied", False)
    df = getattr(batch, "replicates", pd.DataFrame())
    n_total = int(len(df)) if not df.empty else 0
    n_excl = int(df["excluded"].sum()) if not df.empty and "excluded" in df.columns else 0
    n_valid = n_total - n_excl
    n_alerts = int(len(batch.alerts)) if getattr(batch, "alerts", None) is not None and not batch.alerts.empty else 0

    n_groups = 0
    median_uc: Optional[float] = None
    median_u_exp: Optional[float] = None
    qaqc_passed: Optional[int] = None
    qaqc_total: int = 0

    if getattr(batch, "summary", None) is not None:
        rep = batch.get_report(round_decimals=None) if hasattr(batch, "get_report") else batch.report
        n_groups = int(len(rep))
        if "combined_uncertainty" in rep.columns and rep["combined_uncertainty"].notna().any():
            median_uc = float(rep["combined_uncertainty"].dropna().median())
        if "expanded_uncertainty" in rep.columns and rep["expanded_uncertainty"].notna().any():
            median_u_exp = float(rep["expanded_uncertainty"].dropna().median())
        qaqc_df = (
            batch.get_qaqc(round_decimals=None)
            if hasattr(batch, "get_qaqc")
            else getattr(batch, "qaqc", pd.DataFrame())
        )
        if qaqc_df is not None and not qaqc_df.empty and "Within_Unc" in qaqc_df.columns:
            qaqc_total = int(len(qaqc_df))
            qaqc_passed = int(qaqc_df["Within_Unc"].astype(bool).sum())

    lof_s_yx: Optional[float] = None
    lof_red_chi2: Optional[float] = None
    lof_pvalue: Optional[float] = None
    if batch.strategy is not None and hasattr(batch.strategy, "lack_of_fit_pvalue") and len(batch.anchors) >= 3:
        lof_s_yx = float(getattr(batch.strategy, "residual_std_err", 0.0))
        lof_red_chi2 = float(getattr(batch.strategy, "reduced_chi_squared", 0.0))
        lof_pvalue = float(getattr(batch.strategy, "lack_of_fit_pvalue", 1.0))

    return {
        "system_name": batch.config.name,
        "scale_name": getattr(batch.config, "scale", ""),
        "filename": batch.filename,
        "filepath": batch.filepath,
        "acquisition_date": batch.acquisition_date,
        "target_column": batch.config.target_column,
        "strategy_name": batch.strategy.__class__.__name__ if batch.strategy else "Not Processed",
        "anchors": ", ".join(batch.anchors.keys()) if batch.anchors else "None",
        "controls": ", ".join(batch.controls.keys()) if batch.controls else "None",
        "drift_monitors": ", ".join(batch.drift_monitors.keys()) if batch.drift_monitors else "None",
        "excluded_rows": ", ".join(map(str, batch.excluded_rows_list)) if batch.excluded_rows_list else "None",
        "n_total_injections": n_total,
        "n_valid_injections": n_valid,
        "n_excluded_injections": n_excl,
        "n_alerts": n_alerts,
        "n_reported_groups": n_groups,
        "median_uc": median_uc,
        "median_u_exp": median_u_exp,
        "qaqc_passed": qaqc_passed,
        "qaqc_total": qaqc_total,
        "lack_of_fit_s_yx": lof_s_yx,
        "lack_of_fit_red_chi2": lof_red_chi2,
        "lack_of_fit_pvalue": lof_pvalue,
        "memory_correction_applied": getattr(batch, "memory_correction_applied", False),
        "memory_info": getattr(batch, "memory_info", None),
        "blank_correction_applied": batch.blank_correction_applied,
        "blank_info": batch.blank_info,
        "blank_method": (batch.blank_info.get("method", "direct") if isinstance(batch.blank_info, dict) else None),
        "drift_correction_applied": batch.drift_correction_applied,
        "drift_info": getattr(batch, "drift_info", None),
        "drift_monitor_used": batch.drift_monitor_used if batch.drift_correction_applied else "None",
        "drift_slope": getattr(batch, "drift_slope", None),
        "drift_ci95": getattr(batch, "drift_ci95", None),
        "drift_p_value": getattr(batch, "drift_p_value", None),
        "drift_r2": getattr(batch, "drift_r2", None),
        "linearity_correction_applied": lin_applied,
        "linearity_slope": getattr(batch, "linearity_slope", None),
        "linearity_ci95": getattr(batch, "linearity_ci95", None),
        "linearity_p_value": getattr(batch, "linearity_p_value", None),
        "linearity_r2": getattr(batch, "linearity_r2", None),
        "linearity_substance_used": getattr(batch, "linearity_substance_used", "None"),
        "linearity_area_ref": getattr(batch, "linearity_area_ref", None),
        "linearity_is_direct": getattr(batch, "linearity_is_direct", False),
        "linearity_source": getattr(batch, "linearity_source", "Inferred from Run Replicates"),
        "elemental_calibration_applied": getattr(batch, "elemental_calibration_applied", False),
        "elemental_info": getattr(batch, "elemental_info", None),
        "use_method_precision": getattr(batch, "use_method_precision", False),
        "method_precision": batch.config.method_precision,
        "strategy_slope": getattr(batch.strategy, "slope", None),
        "strategy_intercept": getattr(batch.strategy, "intercept", None),
        "strategy_r2": getattr(batch.strategy, "r_squared", None),
    }


def generate_html_report(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    batch: Any,
    filepath: str,
    offline: bool = False,
    lab_name: Optional[str] = None,
    logo_path: Optional[str] = None,
    notes: Optional[str] = None,
    mc_result: Optional[pd.DataFrame] = None,
    homogeneity_result: Optional[Any] = None,
    pt_scores: Optional[pd.DataFrame] = None,
) -> None:
    """
    Renders the Batch data into a standalone HTML report.
    """
    template_dir = os.path.join(os.path.dirname(__file__), "templates")
    env = Environment(
        loader=FileSystemLoader(template_dir),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("single_isotope.html")

    alerts = batch.alerts.to_dict("records") if not batch.alerts.empty else []

    if batch.summary is not None:
        results_table_html = _build_results_table_html(batch)
        qaqc_table_html = _format_qaqc_table_html(batch, include_units=False)
        budget_table_html = _build_budget_table_html(batch)
        budget_plot_html = _create_uncertainty_budget_plot(batch)
    else:
        results_table_html = "<p><i>Batch not yet processed. Run .process() to see results.</i></p>"
        qaqc_table_html = None
        budget_table_html = None
        budget_plot_html = None

    inline_plotly = get_plotlyjs().replace("</", "<\\/") if offline else None
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    context = {
        **_extract_iso_info(batch),
        "plotly_js_inline": inline_plotly,
        "is_processed": batch.summary is not None,
        "lab_name": lab_name,
        "logo_b64": _get_logo_base64(logo_path),
        "notes": notes.strip() if notes and notes.strip() else None,
        "processing_date": now_str,
        "date": now_str,
        "drift_monitors_set": len(batch.drift_monitors) > 0,
        "alerts": alerts,
        "triage_plot_html": _create_signal_triage_plot(batch),
        "drift_plot_html": _create_drift_plot(batch),
        "linearity_plot_html": _create_linearity_plot(batch),
        "cal_plot_html": _create_calibration_plot(batch),
        "budget_plot_html": budget_plot_html,
        "standards_table_html": _build_standards_reference_table_html(batch),
        "replicates_table_html": _build_replicates_table_html(batch),
        "results_table_html": results_table_html,
        "qaqc_table_html": qaqc_table_html,
        "budget_table_html": budget_table_html,
        "mc_section": _build_mc_section_context(batch, mc_result),
        "homogeneity_ctx": _build_homogeneity_context(homogeneity_result),
        "pt_scores_table_html": _build_pt_scores_table_html(pt_scores),
    }

    html_content = template.render(context)

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(html_content)


def _create_dual_isotope_plot(batch1: Any, batch2: Any) -> str:  # pylint: disable=too-many-locals
    """Generates an interactive Plotly dual isotope scatter plot."""
    if batch1.summary is None or batch2.summary is None:
        return "<p>Both batches must be processed to generate a dual isotope plot.</p>"

    if "18o" in batch2.config.target_column.lower():
        b_x, b_y = batch2, batch1
    elif "18o" in batch1.config.target_column.lower():
        b_x, b_y = batch1, batch2
    else:
        b_x, b_y = batch1, batch2

    df_x = b_x.get_report(round_decimals=None) if hasattr(b_x, "get_report") else b_x.report.copy()
    df_y = b_y.get_report(round_decimals=None) if hasattr(b_y, "get_report") else b_y.report.copy()

    col_x = f"corrected_{b_x.config.target_column}"
    col_y = f"corrected_{b_y.config.target_column}"

    suffix_x = f"_{b_x.config.target_column}"
    suffix_y = f"_{b_y.config.target_column}"
    merged = pd.merge(df_x, df_y, left_index=True, right_index=True, suffixes=(suffix_x, suffix_y))

    standard_names = (
        set(b_x.anchors.keys())
        | set(b_x.controls.keys())
        | set(b_x.drift_monitors.keys())
        | set(b_y.anchors.keys())
        | set(b_y.controls.keys())
        | set(b_y.drift_monitors.keys())
    )
    if standard_names:
        merged = merged[~merged.index.isin(standard_names)]

    if merged.empty:
        return "<p>No matching samples found between the two isotope batches.</p>"

    x_vals = merged[col_x].tolist()
    y_vals = merged[col_y].tolist()
    u_x = merged[f"combined_uncertainty{suffix_x}"].tolist()
    u_y = merged[f"combined_uncertainty{suffix_y}"].tolist()
    names = merged.index.tolist()

    fig = go.Figure()

    hover_tmpl = (
        f"<b>%{{text}}</b><br>{b_x.config.name}: %{{x:.2f}} ‰<br>{b_y.config.name}: %{{y:.2f}} ‰<extra></extra>"
    )
    fig.add_trace(
        go.Scatter(
            x=x_vals,
            y=y_vals,
            mode="markers+text",
            name="Samples",
            text=names,
            textposition="top center",
            marker=dict(size=9, color="#1D4ED8", line=dict(width=1, color="#0F172A")),
            error_x=dict(type="data", array=u_x, visible=True, color="#94A3B8"),
            error_y=dict(type="data", array=u_y, visible=True, color="#94A3B8"),
            hovertemplate=hover_tmpl,
        )
    )

    if "18o" in b_x.config.target_column.lower() and "2h" in b_y.config.target_column.lower():
        min_x = min(x_vals) - 3.0
        max_x = max(x_vals) + 3.0
        x_line = [float(min_x), float(max_x)]
        y_gmwl = [float(8.0 * x + 10.0) for x in x_line]

        fig.add_trace(
            go.Scatter(
                x=x_line,
                y=y_gmwl,
                mode="lines",
                name="GMWL (y = 8x + 10)",
                line=dict(color="#0F172A", dash="dash", width=2),
                hoverinfo="skip",
            )
        )

        if len(x_vals) >= 3 and len(set(x_vals)) > 1:
            try:
                slope, intercept, _, _, _ = sp_stats.linregress(x_vals, y_vals)
                y_lmwl = [float(slope * x + intercept) for x in x_line]
                fig.add_trace(
                    go.Scatter(
                        x=x_line,
                        y=y_lmwl,
                        mode="lines",
                        name=f"LMWL (OLS: y = {slope:.2f}x + {intercept:.2f})",
                        line=dict(color="#059669", width=2.2),
                        hoverinfo="skip",
                    )
                )
            except ValueError:
                pass

    x_min, x_max = float(min(x_vals)), float(max(x_vals))
    y_min, y_max = float(min(y_vals)), float(max(y_vals))
    x_pad = (x_max - x_min) * 0.08 if x_max != x_min else 1.0
    y_pad = (y_max - y_min) * 0.08 if y_max != y_min else 1.0

    scale_x = f" vs. {b_x.config.scale}" if getattr(b_x.config, "scale", "") else ""
    scale_y = f" vs. {b_y.config.scale}" if getattr(b_y.config, "scale", "") else ""

    _apply_report_plot_style(
        fig,
        f"Dual Isotope Plot: {b_y.config.name} vs. {b_x.config.name}",
        height=440,
        xaxis_title=f"Normalized {b_x.config.target_column} (‰{scale_x})",
        yaxis_title=f"Normalized {b_y.config.target_column} (‰{scale_y})",
        xaxis=dict(range=[x_min - x_pad, x_max + x_pad], autorange=False),
        yaxis=dict(range=[y_min - y_pad, y_max + y_pad], autorange=False),
    )
    return _fig_to_html(fig)


def _compute_dual_derived_columns(merged: pd.DataFrame, t1: str, t2: str, col1: str, col2: str) -> pd.DataFrame:
    """Computes d-excess (for 2H/18O) or C/N ratios (when weight_pct_C & weight_pct_N are present)."""
    if "2h" in t1.lower() and "18o" in t2.lower():
        merged["d_excess"] = merged[col1] - 8.0 * merged[col2]
        u_h = merged[f"combined_uncertainty_{t1}"]
        u_o = merged[f"combined_uncertainty_{t2}"]
        merged["u_d_excess"] = np.sqrt(u_h**2 + 64.0 * u_o**2)
    elif "18o" in t1.lower() and "2h" in t2.lower():
        merged["d_excess"] = merged[col2] - 8.0 * merged[col1]
        u_h = merged[f"combined_uncertainty_{t2}"]
        u_o = merged[f"combined_uncertainty_{t1}"]
        merged["u_d_excess"] = np.sqrt(u_h**2 + 64.0 * u_o**2)

    if "weight_pct_C" in merged.columns and "weight_pct_N" in merged.columns:
        valid_mn = (merged["weight_pct_C"] > 0) & (merged["weight_pct_N"] > 0)
        cn_mass = np.where(valid_mn, merged["weight_pct_C"] / merged["weight_pct_N"], np.nan)
        cn_atomic = cn_mass * (14.0067 / 12.011)
        merged["CN_mass_ratio"] = cn_mass
        merged["CN_atomic_ratio"] = cn_atomic
        if "u_weight_pct_C" in merged.columns and "u_weight_pct_N" in merged.columns:
            rel_u_c = np.where(valid_mn, merged["u_weight_pct_C"] / merged["weight_pct_C"], 0.0)
            rel_u_n = np.where(valid_mn, merged["u_weight_pct_N"] / merged["weight_pct_N"], 0.0)
            merged["u_CN_atomic_ratio"] = cn_atomic * np.sqrt(rel_u_c**2 + rel_u_n**2)

    return merged


def _build_dual_merged_df(batch1: Any, batch2: Any, t1: str, t2: str) -> Optional[pd.DataFrame]:
    """Builds the unrounded merged dual-isotope DataFrame (or None if either batch is unprocessed)."""
    if batch1.summary is None or batch2.summary is None:
        return None

    r1 = batch1.get_report(round_decimals=None).copy() if hasattr(batch1, "get_report") else batch1.report.copy()
    r2 = batch2.get_report(round_decimals=None).copy() if hasattr(batch2, "get_report") else batch2.report.copy()
    meta1 = set(getattr(batch1, "_metadata_cols", []))
    meta2 = set(getattr(batch2, "_metadata_cols", []))
    shared_meta = [c for c in (meta1 & meta2) if c in r1.columns and c in r2.columns]
    for mcol in shared_meta:
        r1[mcol] = r1[mcol].combine_first(r2[mcol])
    r2_clean = r2.drop(columns=shared_meta) if shared_meta else r2

    merged = pd.merge(
        r1,
        r2_clean,
        left_index=True,
        right_index=True,
        how="outer",
        suffixes=(f"_{t1}", f"_{t2}"),
    )
    return _compute_dual_derived_columns(merged, t1, t2, f"corrected_{t1}", f"corrected_{t2}")


def _dual_col_meta(col_s: str, t1: str, t2: str) -> Tuple[str, Optional[str], bool, bool]:
    """Maps dual-isotope suffixed column names to friendly labels while preserving `data-col`."""
    for sys_t in (t1, t2):
        suf = f"_{sys_t}"
        if col_s.endswith(suf):
            base = col_s[: -len(suf)]
            lbl, tip, _, is_num, is_known = _column_meta_for(base, sys_t)
            if is_known:
                return (f"{lbl} [{sys_t}]", tip, is_num, True)
    lbl, tip, _, is_num, is_known = _column_meta_for(col_s, t1)
    if is_known:
        return (lbl, tip, is_num, True)
    return (col_s, None, False, False)


def _build_dual_results_table_html(
    batch1: Any,
    batch2: Any,
    t1: str,
    t2: str,
    merged_raw: Optional[pd.DataFrame] = None,
) -> str:
    """Builds the merged outer-joined dual-isotope results HTML table."""
    merged = merged_raw.copy() if merged_raw is not None else _build_dual_merged_df(batch1, batch2, t1, t2)
    if merged is None:
        return "<p><i>Batches not yet processed. Run .process() on both batches to see combined results.</i></p>"

    num_cols = merged.select_dtypes(include=[np.number]).columns
    merged[num_cols] = merged[num_cols].round(2)
    merged = _format_results_for_html(merged)

    merged_df = merged.reset_index()
    merged_df.rename(columns={"group_name": "Sample Identifier", "index": "Sample Identifier"}, inplace=True)

    headers: List[Tuple[str, str, Optional[str], Optional[str], bool]] = []
    col_specs: List[Tuple[str, bool]] = []
    for col in merged_df.columns:
        col_s = str(col)
        if col_s == "Sample Identifier":
            headers.append(("__sample__", "Sample Identifier", None, None, False))
            col_specs.append((col_s, False))
        else:
            lbl, tip, is_num, is_known = _dual_col_meta(col_s, t1, t2)
            if is_known:
                headers.append((col_s, lbl, tip, None, is_num))
                col_specs.append((col_s, is_num))
            else:
                is_num_meta = pd.api.types.is_numeric_dtype(merged_df[col])
                headers.append(("__meta__", col_s, None, None, is_num_meta))
                col_specs.append((col_s, is_num_meta))

    rows: List[List[Tuple[str, bool, bool]]] = []
    for _, row in merged_df.iterrows():
        cells: List[Tuple[str, bool, bool]] = []
        for col_s, is_num in col_specs:
            val = row[col_s]
            if col_s == "Sample Identifier":
                cells.append((f"<strong>{html.escape(str(val))}</strong>", True, False))
            else:
                cells.append((_fmt_cell(val, None), False, is_num))
        rows.append(cells)

    return _render_html_table(headers, rows)


def generate_dual_isotope_html_report(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    batch1: Any,
    batch2: Any,
    filepath: str,
    title: str = "Dual Isotope Analytical Report",
    offline: bool = False,
    lab_name: Optional[str] = None,
    logo_path: Optional[str] = None,
    profile: Optional[Any] = None,
    notes: Optional[str] = None,
) -> None:
    """
    Renders two processed Batch objects into a unified ISO 17025 Dual Isotope HTML report.
    """
    active_profile = (
        profile if profile is not None else (getattr(batch1, "profile", None) or getattr(batch2, "profile", None))
    )
    resolved_lab_name = lab_name if lab_name is not None else (active_profile.name if active_profile else None)
    resolved_logo_path = logo_path if logo_path is not None else (active_profile.logo_path if active_profile else None)

    template_dir = os.path.join(os.path.dirname(__file__), "templates")
    env = Environment(
        loader=FileSystemLoader(template_dir),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("dual_isotope.html")

    alerts1 = batch1.alerts.to_dict("records") if not batch1.alerts.empty else []
    alerts2 = batch2.alerts.to_dict("records") if not batch2.alerts.empty else []
    for a in alerts1:
        a["system"] = batch1.config.name
    for a in alerts2:
        a["system"] = batch2.config.name
    combined_alerts = alerts1 + alerts2

    t1 = batch1.config.target_column
    t2 = batch2.config.target_column
    is_water_dual = ("2h" in t1.lower() and "18o" in t2.lower()) or ("18o" in t1.lower() and "2h" in t2.lower())
    is_processed = batch1.summary is not None and batch2.summary is not None

    merged_raw = _build_dual_merged_df(batch1, batch2, t1, t2)
    dual_kpis: Dict[str, Any] = {
        "n_groups_merged": int(len(merged_raw)) if merged_raw is not None else 0,
        "mean_d_excess": None,
        "std_d_excess": None,
        "mean_cn_atomic": None,
    }
    if merged_raw is not None and not merged_raw.empty:
        std_names = (
            set(batch1.anchors.keys())
            | set(batch1.controls.keys())
            | set(batch1.drift_monitors.keys())
            | set(batch2.anchors.keys())
            | set(batch2.controls.keys())
            | set(batch2.drift_monitors.keys())
        )
        samples_only = merged_raw[~merged_raw.index.isin(std_names)] if std_names else merged_raw
        if "d_excess" in samples_only.columns and samples_only["d_excess"].notna().any():
            vals_de = samples_only["d_excess"].dropna()
            dual_kpis["mean_d_excess"] = float(vals_de.mean())
            dual_kpis["std_d_excess"] = float(vals_de.std(ddof=1)) if len(vals_de) > 1 else 0.0
        if "CN_atomic_ratio" in samples_only.columns and samples_only["CN_atomic_ratio"].notna().any():
            dual_kpis["mean_cn_atomic"] = float(samples_only["CN_atomic_ratio"].dropna().mean())

    inline_plotly = get_plotlyjs().replace("</", "<\\/") if offline else None
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    context = {
        "plotly_js_inline": inline_plotly,
        "is_processed": is_processed,
        "is_water_dual": is_water_dual,
        "lab_name": resolved_lab_name,
        "logo_b64": _get_logo_base64(resolved_logo_path),
        "notes": notes.strip() if notes and notes.strip() else None,
        "title": title,
        "filename": f"{batch1.filename} / {batch2.filename}",
        "acquisition_date": batch1.acquisition_date,
        "processing_date": now_str,
        "date": now_str,
        "iso1": _extract_iso_info(batch1),
        "iso2": _extract_iso_info(batch2),
        "dual_kpis": dual_kpis,
        "alerts": combined_alerts,
        "dual_plot_html": _create_dual_isotope_plot(batch1, batch2),
        "cal_plot_1_html": _create_calibration_plot(batch1),
        "cal_plot_2_html": _create_calibration_plot(batch2),
        "triage_plot_1_html": _create_signal_triage_plot(batch1),
        "triage_plot_2_html": _create_signal_triage_plot(batch2),
        "budget_plot_1_html": _create_uncertainty_budget_plot(batch1),
        "budget_plot_2_html": _create_uncertainty_budget_plot(batch2),
        "results_table_html": _build_dual_results_table_html(batch1, batch2, t1, t2, merged_raw=merged_raw),
        "qaqc1_table_html": _format_qaqc_table_html(batch1, include_units=True),
        "qaqc2_table_html": _format_qaqc_table_html(batch2, include_units=True),
    }

    html_content = template.render(context)

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(html_content)
