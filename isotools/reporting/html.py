"""
HTML reporting module using Plotly and Jinja2.
"""

import base64
import io
import os
from datetime import datetime
from typing import Any, Optional

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image
from plotly.offline import get_plotlyjs
from scipy import stats as sp_stats

from ..pipeline.drift import BracketingDriftStage, QuadraticDriftStage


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


def _get_working_y_label(batch) -> str:
    """Returns a descriptive y-axis label reflecting active pre-calibration corrections."""
    if hasattr(batch, "get_working_value_label"):
        return batch.get_working_value_label()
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


def _create_drift_plot(batch) -> str:  # pylint: disable=too-many-locals,too-many-branches
    """Generates an interactive Plotly drift plot."""
    valid_data = batch.replicates[~batch.replicates["excluded"]].copy()
    if valid_data.empty:
        return "<p>No data available for drift plot.</p>"

    # Use pre-drift working values only when drift correction is active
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

    # 1. Plot Unknowns/Samples first (as a background)
    unknowns = valid_data[valid_data["canonical_name"].isna()]
    if not unknowns.empty:
        fig.add_trace(
            go.Scatter(
                x=unknowns["row"].tolist(),
                y=unknowns[y_col].tolist(),
                mode="markers",
                name="Samples/Others",
                marker=dict(color="lightgrey", size=8, opacity=0.5),
                text=unknowns["sample_name"].tolist(),
                hovertemplate="<b>%{text}</b><br>Row: %{x}<br>Value: %{y:.3f}<extra></extra>",
            )
        )

    # 2. Plot Drift Monitors
    monitors = valid_data[valid_data["canonical_name"].notna()]
    for name, group in monitors.groupby("canonical_name"):
        fig.add_trace(
            go.Scatter(
                x=group["row"].tolist(),
                y=group[y_col].tolist(),
                mode="markers",
                name=f"Monitor: {name}",
                marker=dict(size=10, line=dict(width=1, color="DarkSlateGrey")),
                text=group["sample_name"].tolist(),
                hovertemplate="<b>%{text}</b><br>Row: %{x}<br>Value: %{y:.3f}<extra></extra>",
            )
        )

    # 3. Add trendlines and annotations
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
                line=dict(dash="dash", width=2),
                hoverinfo="skip",
            )
        )
        eq_text = (
            f"{mon_name} (Quadratic):<br>"
            f"y = {drift_stage.c0:.3f} + {drift_stage.c1:.4f}(r - {drift_stage.r_ref:.1f}) "
            f"+ {drift_stage.c2:.5f}(r - {drift_stage.r_ref:.1f})²<br>"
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
            bgcolor="rgba(255, 255, 255, 0.7)",
            bordercolor="black",
            borderwidth=1,
            font=dict(size=10),
        )
    elif isinstance(drift_stage, BracketingDriftStage) and len(drift_stage.block_rows) >= 2:
        mon_name = drift_stage.resolved_monitor or drift_stage.monitor_name
        fig.add_trace(
            go.Scatter(
                x=drift_stage.block_rows.tolist(),
                y=drift_stage.block_means.tolist(),
                mode="lines+markers",
                name=f"{mon_name} Bracketing",
                line=dict(dash="dash", width=2),
                marker=dict(size=9, symbol="diamond"),
                hoverinfo="skip",
            )
        )
        fig.add_annotation(
            xref="paper",
            yref="paper",
            x=0.02,
            y=0.98,
            text=f"{mon_name}: Piecewise Bracketing ({len(drift_stage.block_rows)} blocks)",
            showarrow=False,
            align="left",
            bgcolor="rgba(255, 255, 255, 0.7)",
            bordercolor="black",
            borderwidth=1,
            font=dict(size=10),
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
                    line=dict(dash="dash", width=2),
                    hoverinfo="skip",
                )
            )

            eq_text = f"{name}: y = {m:.4f}x + {b:.4f}<br>R² = {stats['R_squared']:.4f}"
            fig.add_annotation(
                xref="paper",
                yref="paper",
                x=0.02,
                y=0.98 - (i * 0.08),
                text=eq_text,
                showarrow=False,
                align="left",
                bgcolor="rgba(255, 255, 255, 0.7)",
                bordercolor="black",
                borderwidth=1,
                font=dict(size=10),
            )

    x_min, x_max = float(valid_data["row"].min()), float(valid_data["row"].max())
    y_min = float(valid_data[y_col].min())
    y_max = float(valid_data[y_col].max())
    y_pad = (y_max - y_min) * 0.08 if y_max != y_min else 1.0

    fig.update_layout(
        template="plotly_white",
        autosize=True,
        title=f"Drift Analysis ({batch.config.name} vs Row)",
        xaxis_title="Injection (Row)",
        yaxis_title=y_axis_label,
        xaxis=dict(range=[x_min - 1, x_max + 1], autorange=False),
        yaxis=dict(range=[y_min - y_pad, y_max + y_pad], autorange=False),
        legend=dict(orientation="h", yanchor="top", y=-0.22, xanchor="center", x=0.5),
        margin=dict(l=60, r=40, t=60, b=90),
        hovermode="closest",
        plot_bgcolor="white",
    )

    return pio.to_html(
        fig,
        config={"responsive": True},
        full_html=False,
        include_plotlyjs=False,
        post_script=None,
    )


def _create_calibration_plot(batch) -> str:  # pylint: disable=too-many-locals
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

    # Specialized Plot Choice for SinglePointOffset (1 Anchor Standard)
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
                    marker=dict(size=10, color="#2563eb", line=dict(width=1, color="DarkSlateGrey")),
                    line=dict(color="#93c5fd", width=1.5, dash="dot"),
                    text=group["sample_name"].tolist(),
                    hovertemplate=("<b>Row %{x} (%{text})</b><br>Measured Working δ: %{y:.3f} ‰<extra></extra>"),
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
                line=dict(color="#2563eb", width=1.5, dash="dashdot"),
            )

            offset_val = getattr(batch.strategy, "offset", mean_meas - d_true)
            eq_text = (
                f"<b>Single-Point Offset Normalization</b><br>"
                f"<b>Anchor Standard:</b> {name}<br>"
                f"<b>Certified True Value (δ<sub>true</sub>):</b> {d_true:.2f} ‰{scale_suffix}<br>"
                f"<b>Mean Measured (δ<sub>meas</sub>):</b> {mean_meas:.3f} ± {std_meas:.3f} ‰<br>"
                f"<b>Applied Constant Offset (Δδ):</b> {offset_val:+.3f} ‰"
            )

            fig.add_annotation(
                xref="paper",
                yref="paper",
                x=0.02,
                y=0.95,
                text=eq_text,
                showarrow=False,
                align="left",
                bgcolor="rgba(255, 255, 255, 0.88)",
                bordercolor="#cbd5e1",
                borderwidth=1,
                font=dict(size=10),
            )

        fig.update_layout(
            template="plotly_white",
            autosize=True,
            title=f"Single-Point Offset Normalization ({batch.config.name})",
            xaxis_title="Injection Sequence (Row)",
            yaxis_title=f"Pre-Calibration δ ({batch.config.target_column})",
            legend=dict(orientation="h", yanchor="top", y=-0.22, xanchor="center", x=0.5),
            margin=dict(l=60, r=40, t=60, b=90),
            hovermode="closest",
            plot_bgcolor="white",
        )
        return pio.to_html(
            fig,
            config={"responsive": True},
            full_html=False,
            include_plotlyjs=False,
            post_script=None,
        )

    # Multi-point Linear Regression Plot (TwoPointLinear / MultiPointLinear)
    anchor_data["d_true"] = anchor_data["canonical_name"].apply(lambda x: batch.anchors[x].d_true)
    fig = go.Figure()

    for name, group in anchor_data.groupby("canonical_name"):
        fig.add_trace(
            go.Scatter(
                x=group["d_true"].tolist(),
                y=group["working_value"].tolist(),
                mode="markers",
                name=name,
                marker=dict(size=10, line=dict(width=1, color="DarkSlateGrey")),
                text=group["sample_name"].tolist(),
                hovertemplate="<b>%{text}</b><br>True: %{x}<br>Measured: %{y:.3f}<extra></extra>",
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
            name="Linear Fit",
            line=dict(color="black", width=2),
            hoverinfo="skip",
        )
    )

    eq_text = f"y = {m:.4f}x + {b:.4f}<br>R² = {batch.strategy.r_squared:.4f}"
    fig.add_annotation(
        xref="paper",
        yref="paper",
        x=0.05,
        y=0.95,
        text=eq_text,
        showarrow=False,
        align="left",
        bgcolor="rgba(255, 255, 255, 0.7)",
        bordercolor="black",
        borderwidth=1,
    )

    x_min, x_max = float(anchor_data["d_true"].min()), float(anchor_data["d_true"].max())
    y_min = float(anchor_data["working_value"].min())
    y_max = float(anchor_data["working_value"].max())
    x_pad = (x_max - x_min) * 0.08 if x_max != x_min else 1.0
    y_pad = (y_max - y_min) * 0.08 if y_max != y_min else 1.0

    fig.update_layout(
        template="plotly_white",
        autosize=True,
        title=f"Calibration Curve: {batch.config.name}",
        xaxis_title=f"Reference Value (True ‰{scale_suffix})",
        yaxis_title=_get_working_y_label(batch),
        xaxis=dict(range=[x_min - x_pad, x_max + x_pad], autorange=False),
        yaxis=dict(range=[y_min - y_pad, y_max + y_pad], autorange=False),
        legend=dict(orientation="h", yanchor="top", y=-0.22, xanchor="center", x=0.5),
        margin=dict(l=60, r=40, t=60, b=90),
        hovermode="closest",
        plot_bgcolor="white",
    )

    return pio.to_html(
        fig,
        config={"responsive": True},
        full_html=False,
        include_plotlyjs=False,
        post_script=None,
    )


def _match_linearity_substance(batch, valid_data: pd.DataFrame, substance: Optional[str]) -> pd.DataFrame:
    """Helper to filter replicates matching the linearity reference substance."""
    if not substance:
        return valid_data
    if hasattr(batch, "match_substance_rows"):
        return batch.match_substance_rows(valid_data, substance)
    mask = valid_data["sample_name"].str.contains(substance, case=False, na=False, regex=False)
    return valid_data[mask] if mask.any() else pd.DataFrame()


def _create_linearity_plot(batch) -> str:  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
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

        for name, group in sub_data.groupby("sample_name"):
            fig.add_trace(
                go.Scatter(
                    x=group[area_col].tolist(),
                    y=group[y_col].tolist(),
                    mode="markers",
                    name=name,
                    marker=dict(size=10, line=dict(width=1, color="DarkSlateGrey")),
                    text=group["row"].tolist(),
                    hovertemplate=("<b>Row %{text}</b><br>Area: %{x}<br>Delta: %{y:.3f} ‰<extra></extra>"),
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
                line=dict(color="#d97706", dash="dash", width=2),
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
            bgcolor="rgba(255, 255, 255, 0.85)",
            bordercolor="black",
            borderwidth=1,
            font=dict(size=10),
        )
    elif slope is not None and is_direct:
        eq_text = (
            f"<b>Linearity Correction Applied</b><br>"
            f"<b>Slope:</b> {slope:.5f} ‰/unit<br>"
            f"<b>Source:</b> Direct Input (Transferred from Characterization Run)<br>"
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
            bgcolor="rgba(255, 255, 255, 0.85)",
            bordercolor="black",
            borderwidth=1,
            font=dict(size=10),
        )

    if x_vals and y_vals:
        x_min, x_max = float(min(x_vals)), float(max(x_vals))
        y_min, y_max = float(min(y_vals)), float(max(y_vals))
        x_pad = (x_max - x_min) * 0.08 if x_max != x_min else 1.0
        y_pad = (y_max - y_min) * 0.08 if y_max != y_min else 1.0
        fig.update_layout(
            xaxis=dict(range=[x_min - x_pad, x_max + x_pad], autorange=False),
            yaxis=dict(range=[y_min - y_pad, y_max + y_pad], autorange=False),
        )

    fig.update_layout(
        template="plotly_white",
        autosize=True,
        title=f"Linearity Dependence ({batch.config.name} vs {area_col})",
        xaxis_title=f"Signal Intensity / Peak Area ({area_col})",
        yaxis_title=y_label,
        legend=dict(orientation="h", yanchor="top", y=-0.22, xanchor="center", x=0.5),
        margin=dict(l=60, r=40, t=60, b=90),
        hovermode="closest",
        plot_bgcolor="white",
    )

    return pio.to_html(
        fig,
        config={"responsive": True},
        full_html=False,
        include_plotlyjs=False,
        post_script=None,
    )


def _format_results_for_html(df: pd.DataFrame) -> pd.DataFrame:
    """Replaces infinite effective degrees-of-freedom values with '∞' for clean HTML display."""
    out = df.copy()
    for col in out.columns:
        if col == "eff_dof" or str(col).startswith("eff_dof_"):
            out[col] = out[col].apply(lambda v: "∞" if pd.notna(v) and np.isinf(float(v)) else v)
    return out


def _format_qaqc_table_html(batch, include_units: bool = False) -> Optional[str]:
    """Formats a processed Batch's QA/QC table as HTML, or returns None if unavailable."""
    if batch.summary is None or batch.qaqc.empty:
        return None
    df_qc = batch.qaqc.copy().reset_index()
    rename_map = {"group_name": "Sample Identifier", "index": "Sample Identifier"}
    if include_units:
        tcol = batch.config.target_column
        rename_map[f"corrected_{tcol}"] = f"Measured {tcol} (‰)"
        rename_map["True_Value"] = "True Value (‰)"
    df_qc.rename(columns=rename_map, inplace=True)
    return df_qc.to_html(classes="table", border=0, index=False)


def generate_html_report(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    batch,
    filepath: str,
    offline: bool = False,
    lab_name: Optional[str] = None,
    logo_path: Optional[str] = None,
):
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
        results_df = _format_results_for_html(batch.report).reset_index()
        results_df.rename(
            columns={"group_name": "Sample Identifier", "index": "Sample Identifier"},
            inplace=True,
        )
        results_table_html = results_df.to_html(classes="table", border=0, index=False)
        qaqc_table_html = _format_qaqc_table_html(batch, include_units=False)
        budget_df = batch.uncertainty_budget.copy().reset_index()
        budget_df.rename(
            columns={"group_name": "Sample Identifier", "index": "Sample Identifier"},
            inplace=True,
        )
        budget_table_html = budget_df.to_html(classes="table", border=0, index=False)
    else:
        results_table_html = "<p><i>Batch not yet processed. Run .process() to see results.</i></p>"
        qaqc_table_html = None
        budget_table_html = None

    inline_plotly = get_plotlyjs().replace("</", "<\\/") if offline else None
    context = {
        **_extract_iso_info(batch),
        "plotly_js_inline": inline_plotly,
        "is_processed": batch.summary is not None,
        "lab_name": lab_name,
        "logo_b64": _get_logo_base64(logo_path),
        "processing_date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "drift_monitors_set": len(batch.drift_monitors) > 0,
        "alerts": alerts,
        "drift_plot_html": _create_drift_plot(batch),
        "linearity_plot_html": _create_linearity_plot(batch),
        "cal_plot_html": _create_calibration_plot(batch),
        "results_table_html": results_table_html,
        "qaqc_table_html": qaqc_table_html,
        "budget_table_html": budget_table_html,
    }

    html_content = template.render(context)

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(html_content)


def _create_dual_isotope_plot(batch1, batch2) -> str:  # pylint: disable=too-many-locals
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

    hover_tmpl = f"<b>%{{text}}</b><br>{b_x.config.name}: %{{x:.2f}}<br>{b_y.config.name}: %{{y:.2f}}<extra></extra>"
    fig.add_trace(
        go.Scatter(
            x=x_vals,
            y=y_vals,
            mode="markers+text",
            name="Samples",
            text=names,
            textposition="top center",
            marker=dict(size=9, color="#2563eb", line=dict(width=1, color="DarkSlateGrey")),
            error_x=dict(type="data", array=u_x, visible=True, color="#94a3b8"),
            error_y=dict(type="data", array=u_y, visible=True, color="#94a3b8"),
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
                line=dict(color="black", dash="dash", width=2),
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
                        line=dict(color="#10b981", width=2),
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

    fig.update_layout(
        template="plotly_white",
        autosize=True,
        title=f"Dual Isotope Plot: {b_y.config.name} vs {b_x.config.name}",
        xaxis_title=f"Normalized {b_x.config.target_column} (‰{scale_x})",
        yaxis_title=f"Normalized {b_y.config.target_column} (‰{scale_y})",
        xaxis=dict(range=[x_min - x_pad, x_max + x_pad], autorange=False),
        yaxis=dict(range=[y_min - y_pad, y_max + y_pad], autorange=False),
        legend=dict(orientation="h", yanchor="top", y=-0.22, xanchor="center", x=0.5),
        margin=dict(l=60, r=40, t=60, b=90),
        hovermode="closest",
        plot_bgcolor="white",
    )

    return pio.to_html(fig, config={"responsive": True}, full_html=False, include_plotlyjs=False, post_script=None)


def _extract_iso_info(batch) -> dict:
    """Extracts batch lineage metadata dictionary for dual-isotope template rendering."""
    lin_applied = getattr(batch, "linearity_correction_applied", False)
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


def _build_dual_results_table_html(batch1, batch2, t1: str, t2: str) -> str:
    """Builds the merged outer-joined dual-isotope results HTML table."""
    if batch1.summary is None or batch2.summary is None:
        return "<p><i>Batches not yet processed. Run .process() on both batches to see combined results.</i></p>"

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
    merged = _compute_dual_derived_columns(merged, t1, t2, f"corrected_{t1}", f"corrected_{t2}")
    num_cols = merged.select_dtypes(include=[np.number]).columns
    merged[num_cols] = merged[num_cols].round(2)
    merged = _format_results_for_html(merged)

    merged_df = merged.reset_index()
    merged_df.rename(
        columns={"group_name": "Sample Identifier", "index": "Sample Identifier"},
        inplace=True,
    )
    return merged_df.to_html(classes="table", border=0, index=False)


def generate_dual_isotope_html_report(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    batch1,
    batch2,
    filepath: str,
    title: str = "Dual Isotope Analytical Report",
    offline: bool = False,
    lab_name: Optional[str] = None,
    logo_path: Optional[str] = None,
    profile: Optional[Any] = None,
):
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

    inline_plotly = get_plotlyjs().replace("</", "<\\/") if offline else None
    context = {
        "plotly_js_inline": inline_plotly,
        "is_processed": is_processed,
        "is_water_dual": is_water_dual,
        "lab_name": resolved_lab_name,
        "logo_b64": _get_logo_base64(resolved_logo_path),
        "title": title,
        "filename": f"{batch1.filename} / {batch2.filename}",
        "acquisition_date": batch1.acquisition_date,
        "processing_date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "iso1": _extract_iso_info(batch1),
        "iso2": _extract_iso_info(batch2),
        "alerts": combined_alerts,
        "dual_plot_html": _create_dual_isotope_plot(batch1, batch2),
        "cal_plot_1_html": _create_calibration_plot(batch1),
        "cal_plot_2_html": _create_calibration_plot(batch2),
        "results_table_html": _build_dual_results_table_html(batch1, batch2, t1, t2),
        "qaqc1_table_html": _format_qaqc_table_html(batch1, include_units=True),
        "qaqc2_table_html": _format_qaqc_table_html(batch2, include_units=True),
    }

    html_content = template.render(context)

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(html_content)
