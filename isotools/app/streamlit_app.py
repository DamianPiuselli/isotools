"""
Interactive CF-IRMS Analyst Workbench built on isotools + Streamlit (runs locally & in stlite WASM).
"""

import base64
import html
import importlib.resources
import io
from dataclasses import replace
from typing import Any, Dict, List, Optional, Union

import numpy as np
import pandas as pd
import streamlit as st

from isotools.app.helpers import (
    SYSTEM_LABELS,
    apply_rm_editor_edits,
    build_amplitude_triage_figure,
    build_calibration_figure,
    build_demo_sequence_bytes,
    build_drift_figure,
    build_linearity_figure,
    build_selected_rm_editor_df,
    build_uncertainty_budget_figure,
    detect_known_standards,
    evaluate_blank_cue,
    evaluate_drift_cue,
    evaluate_linearity_cue,
    evaluate_memory_cue,
    export_excel_bytes,
    export_html_bytes,
    list_compatible_standard_names,
    list_excel_sheets,
    load_batch_from_bytes,
)
from isotools.config import CFIRMS_TECHNIQUES, ISOTOPE_SCALES, SystemConfig
from isotools.metrology import propagate_monte_carlo
from isotools.models import ReferenceMaterial
from isotools.profiles.ingestion import (
    ROLE_LABELS,
    VENDOR_PRESETS,
    detect_delimiter,
    detect_header_row,
    guess_column_map,
    read_raw_table_bytes,
    summarize_peak_candidates,
)
from isotools.profiles.profile import LabProfile, SystemProfileOverride
from isotools.profiles.recipe import STRATEGY_REGISTRY, SYSTEM_CONFIGS, RunRecipe

st.set_page_config(
    page_title="isotools — Interactive CF-IRMS Workbench",
    page_icon="🧪",
    layout="wide",
)


def _load_sidebar_logo_b64() -> Optional[str]:
    """Loads the packaged LIH sidebar logo PNG as Base64 for local & stlite WASM rendering."""
    try:
        raw_png = importlib.resources.files("isotools.app").joinpath("assets/isologo_lih.png").read_bytes()
        return base64.b64encode(raw_png).decode("ascii")
    except Exception:
        return None


def _render_context_bar(
    slot: Any,
    batch_obj: Any = None,
    profile_obj: Optional[LabProfile] = None,
    processed_ok: bool = False,
) -> None:
    """Renders the compact persistent run-context status strip above the workflow tabs."""
    tech_short = {
        "ea_irms": "EA-IRMS",
        "tcea_irms": "TC/EA-IRMS",
        "gasbench": "GasBench",
        "generic_cfirms": "Generic CF-IRMS",
    }.get(str(st.session_state.get("technique", "ea_irms")), "CF-IRMS")
    sys_key = str(st.session_state.get("system_key", "d15n"))
    sys_label = (
        str(st.session_state.get("custom_analyte_name") or "Custom Analyte")
        if sys_key == "custom"
        else SYSTEM_LABELS.get(sys_key, sys_key)
    )
    scale_label = str(st.session_state.get("scale") or "Custom Scale")

    stages: List[str] = []
    if st.session_state.get("memory_enabled"):
        stages.append("Memory")
    if st.session_state.get("blank_mode", "none") != "none":
        stages.append(f"Blank ({st.session_state['blank_mode']})")
    if st.session_state.get("linearity_enabled"):
        stages.append("Linearity")
    if st.session_state.get("drift_enabled"):
        stages.append(f"Drift ({st.session_state.get('drift_method', 'linear')})")
    stages_text = ", ".join(stages) if stages else "Raw / Uncorrected"

    pills: List[str] = [
        f'<span class="iso-pill">{html.escape(str(st.session_state.get("data_name", "")))}</span>',
        f'<span class="iso-pill">{html.escape(tech_short)}</span>',
        f'<span class="iso-pill iso-pill-accent">{html.escape(sys_label)} · {html.escape(scale_label)}</span>',
    ]
    if batch_obj is not None and not batch_obj.replicates.empty:
        total_n = len(batch_obj.replicates)
        incl_n = total_n - int(batch_obj.replicates["excluded"].sum())
        pills.append(f'<span class="iso-pill">{incl_n}/{total_n} valid</span>')
        n_alerts = len(batch_obj.alerts)
        if n_alerts == 0:
            pills.append('<span class="iso-pill iso-pill-ok">0 alerts</span>')
        else:
            pills.append(f'<span class="iso-pill iso-pill-warn">{n_alerts} alert(s)</span>')
    pills.append(f'<span class="iso-pill">Stages: {html.escape(stages_text)}</span>')
    if processed_ok and batch_obj is not None and getattr(batch_obj, "strategy", None) is not None:
        r2_val = float(batch_obj.strategy.r_squared)
        pills.append(f'<span class="iso-pill iso-pill-ok">Calibrated · R² = {r2_val:.4f}</span>')
    elif batch_obj is not None:
        pills.append('<span class="iso-pill">Uncalibrated</span>')
    if profile_obj is not None:
        pills.append(f'<span class="iso-pill">Profile: {html.escape(profile_obj.name)}</span>')

    slot.markdown(f'<div class="iso-context-bar">{"".join(pills)}</div>', unsafe_allow_html=True)


def _style_qaqc_table(df: pd.DataFrame) -> Any:
    """Applies soft emerald/crimson row highlights on `Within_Unc` for quick QA/QC scanning."""
    if "Within_Unc" not in df.columns or df.empty:
        return df

    def _row_bg(row: pd.Series) -> List[str]:
        val = row.get("Within_Unc")
        if bool(val):
            return ["background-color: #ecfdf5; color: #065f46"] * len(row)
        return ["background-color: #fef2f2; color: #991b1b"] * len(row)

    return df.style.apply(_row_bg, axis=1)


def _render_cue(cue: Dict[str, Any]) -> None:
    """Renders an advisory action-cue banner in Streamlit."""
    msg = f"**{cue['headline']}**"
    if cue.get("details"):
        msg += f"  \n{cue['details']}"
    status = cue.get("status", "unavailable")
    if status == "recommended":
        st.warning(msg)
    elif status == "optional":
        st.success(msg)
    else:
        st.info(msg)


def _default_scale_for(system_key: str) -> str:
    scales = ISOTOPE_SCALES.get(system_key, [])
    return scales[0] if scales else ""


def _apply_recipe_to_state(recipe: RunRecipe, lock_ingestion: bool = True) -> None:
    """Synchronizes a RunRecipe into `st.session_state` workflow fields."""
    st.session_state["recipe_state"] = recipe
    st.session_state["system_key"] = recipe.system
    st.session_state["technique"] = recipe.technique
    st.session_state["scale"] = recipe.scale or _default_scale_for(recipe.system)
    st.session_state["custom_analyte_name"] = recipe.custom_analyte_name or "Custom Analyte"
    st.session_state["custom_target_column"] = recipe.custom_target_column or "d_custom"
    st.session_state["custom_element_symbol"] = recipe.custom_element_symbol or ""
    st.session_state["header_row"] = int(recipe.header_row)
    st.session_state["delimiter"] = recipe.delimiter
    st.session_state["decimal"] = recipe.decimal
    st.session_state["column_map"] = dict(recipe.column_map)
    st.session_state["peak_filter_mode"] = recipe.peak_filter_mode
    st.session_state["peak_filter_column"] = recipe.peak_filter_column
    st.session_state["peak_filter_values"] = list(recipe.peak_filter_values)
    st.session_state["auto_map_locked"] = lock_ingestion

    st.session_state["excluded_rows"] = list(recipe.excluded_rows)
    st.session_state["exclude_first_k"] = recipe.exclude_first_k
    st.session_state["anchors"] = list(recipe.anchors)
    st.session_state["controls"] = list(recipe.controls)
    st.session_state["drift_monitors"] = list(recipe.drift_monitors)
    st.session_state["memory_enabled"] = recipe.memory_enabled
    st.session_state["memory_max_inj"] = recipe.memory_max_injections
    st.session_state["memory_coeffs_text"] = (
        ", ".join(str(c) for c in recipe.memory_coefficients) if recipe.memory_coefficients else ""
    )
    st.session_state["blank_mode"] = recipe.blank_mode
    st.session_state["blank_identifier"] = recipe.blank_identifier or ""
    st.session_state["indirect_blank_stds"] = list(recipe.indirect_blank_standards)
    st.session_state["linearity_enabled"] = recipe.linearity_enabled
    st.session_state["linearity_mode"] = recipe.linearity_mode
    st.session_state["linearity_substance"] = recipe.linearity_substance or ""
    st.session_state["linearity_slope"] = float(recipe.linearity_slope or 0.0)
    st.session_state["linearity_slope_se"] = float(recipe.linearity_slope_std_err or 0.0)
    st.session_state["linearity_area_ref"] = recipe.linearity_area_ref
    st.session_state["drift_enabled"] = recipe.drift_enabled
    st.session_state["drift_method"] = recipe.drift_method
    st.session_state["drift_monitor"] = recipe.drift_monitor or ""
    st.session_state["strategy"] = recipe.strategy
    st.session_state["use_method_precision"] = recipe.use_method_precision
    st.session_state["elemental_enabled"] = recipe.elemental_enabled
    st.session_state["notes"] = recipe.notes


def _init_defaults() -> None:
    if "system_key" not in st.session_state:
        _apply_recipe_to_state(RunRecipe(), lock_ingestion=False)
    if "data_bytes" not in st.session_state:
        st.session_state["data_bytes"] = None
        st.session_state["data_name"] = ""
    if "mc_result" not in st.session_state:
        st.session_state["mc_result"] = None
    if "vendor_preset" not in st.session_state:
        st.session_state["vendor_preset"] = "auto"
    if "custom_standards_df" not in st.session_state:
        st.session_state["custom_standards_df"] = pd.DataFrame(
            columns=["name", "d_true", "u_true", "scale", "aliases", "mass_fraction", "u_mass_fraction"]
        )
    if "profile_lab_name" not in st.session_state:
        st.session_state["profile_lab_name"] = "My Isotope Laboratory"
    if "profile_method_precision" not in st.session_state:
        st.session_state["profile_method_precision"] = None
    if "loaded_profile_sig" not in st.session_state:
        st.session_state["loaded_profile_sig"] = ""


def _standards_to_df(standards: List[ReferenceMaterial]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for s in standards:
        rows.append(
            {
                "name": s.name,
                "d_true": float(s.d_true),
                "u_true": float(s.u_true),
                "scale": s.scale or "",
                "aliases": ", ".join(s.aliases),
                "mass_fraction": float(s.mass_fraction) if s.mass_fraction is not None else np.nan,
                "u_mass_fraction": float(s.u_mass_fraction),
            }
        )
    if not rows:
        return pd.DataFrame(
            columns=["name", "d_true", "u_true", "scale", "aliases", "mass_fraction", "u_mass_fraction"]
        )
    return pd.DataFrame(rows)


def _df_to_standards(df: pd.DataFrame, target_column: str, default_scale: str) -> List[ReferenceMaterial]:
    out: List[ReferenceMaterial] = []
    if df is None or df.empty:
        return out
    for _, row in df.iterrows():
        raw_name = row.get("name")
        if pd.isna(raw_name) or not str(raw_name).strip():
            continue
        d_val = row.get("d_true")
        u_val = row.get("u_true")
        if pd.isna(d_val) or pd.isna(u_val):
            continue
        aliases_raw = row.get("aliases")
        aliases = (
            [a.strip() for a in str(aliases_raw).split(",") if a.strip()]
            if pd.notna(aliases_raw) and str(aliases_raw).strip()
            else []
        )
        scale_raw = row.get("scale")
        std_scale = (
            str(scale_raw).strip() if pd.notna(scale_raw) and str(scale_raw).strip() else (default_scale or None)
        )
        mf_raw = row.get("mass_fraction")
        umf_raw = row.get("u_mass_fraction")
        out.append(
            ReferenceMaterial(
                name=str(raw_name).strip(),
                d_true=float(d_val),
                u_true=max(0.0, float(u_val)),
                aliases=aliases,
                target_column=target_column,
                mass_fraction=float(mf_raw) if pd.notna(mf_raw) else None,
                u_mass_fraction=max(0.0, float(umf_raw)) if pd.notna(umf_raw) else 0.0,
                category="working",
                scale=std_scale,
            )
        )
    return out


_init_defaults()

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    header[data-testid="stHeader"] {
        background: rgba(248, 250, 252, 0.9);
    }
    .block-container {
        padding-top: 3.6rem;
        padding-bottom: 3rem;
        max-width: 1320px;
    }
    .iso-masthead {
        background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%);
        color: #ffffff;
        padding: 1.25rem 1.6rem;
        border-radius: 14px;
        margin-bottom: 1.35rem;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
        box-shadow: 0 4px 12px rgba(15, 23, 42, 0.09);
    }
    .iso-masthead h1 {
        margin: 0;
        font-size: 1.38rem;
        font-weight: 700;
        letter-spacing: -0.015em;
        color: #ffffff;
        line-height: 1.25;
    }
    .iso-masthead p {
        margin: 0.2rem 0 0 0;
        font-size: 0.85rem;
        color: #cbd5e1;
        line-height: 1.4;
    }
    .iso-masthead-badge {
        font-size: 0.72rem;
        font-weight: 600;
        letter-spacing: 0.04em;
        text-transform: uppercase;
        color: #dbeafe;
        background: rgba(37, 99, 235, 0.25);
        border: 1px solid rgba(147, 197, 253, 0.35);
        border-radius: 999px;
        padding: 0.28rem 0.75rem;
        white-space: nowrap;
    }
    [data-baseweb="tab-list"] {
        gap: 0.35rem;
        border-bottom: 1px solid #e2e8f0;
        padding-bottom: 0.15rem;
    }
    [data-baseweb="tab"] {
        border-radius: 8px 8px 0 0;
        padding: 0.45rem 0.85rem;
        font-weight: 500;
        color: #475569;
    }
    [data-baseweb="tab"]:hover {
        background-color: #eff6ff;
        color: #1d4ed8;
    }
    [data-baseweb="tab"][aria-selected="true"] {
        color: #1d4ed8;
        font-weight: 600;
        background-color: #eff6ff;
    }
    [data-testid="stMetric"] {
        background-color: #ffffff;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 0.75rem 1rem;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    }
    [data-testid="stMetricValue"],
    [data-testid="stDataFrame"] {
        font-variant-numeric: tabular-nums;
    }
    .iso-context-bar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.45rem;
        padding: 0.65rem 1rem;
        margin: 0 0 1.1rem 0;
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        font-size: 0.82rem;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
    }
    .iso-pill {
        display: inline-flex;
        align-items: center;
        padding: 0.18rem 0.6rem;
        border-radius: 999px;
        background: #f1f5f9;
        color: #0f172a;
        border: 1px solid #e2e8f0;
        font-weight: 500;
    }
    .iso-pill-accent {
        background: #eff6ff;
        color: #1d4ed8;
        border-color: #bfdbfe;
        font-weight: 600;
    }
    .iso-pill-ok {
        background: #ecfdf5;
        color: #047857;
        border-color: #a7f3d0;
        font-weight: 600;
    }
    .iso-pill-warn {
        background: #fffbeb;
        color: #b45309;
        border-color: #fde68a;
        font-weight: 600;
    }
    .iso-pill-danger {
        background: #fef2f2;
        color: #b91c1c;
        border-color: #fecaca;
        font-weight: 600;
    }
    .iso-step-strip {
        display: flex;
        flex-wrap: wrap;
        gap: 0.55rem;
        margin: 0.95rem 0 0.45rem 0;
    }
    .iso-demo-desc {
        min-height: 4.5rem;
        font-size: 0.86rem;
        line-height: 1.5;
        color: #475569;
        margin: 0.4rem 0 0.95rem 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="iso-masthead">
        <div>
            <h1>isotools — Interactive CF-IRMS Workbench</h1>
            <p>Zero-code stable isotope scale normalization, diagnostics, and uncertainty budgeting — 100% local in Python.</p>
        </div>
        <span class="iso-masthead-badge">ISO/IEC 17025 · FIRMS 3rd Ed.</span>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Sidebar: Logo, Data Source, LabProfile, and Recipe Import ---
with st.sidebar:
    logo_b64 = _load_sidebar_logo_b64()
    if logo_b64:
        st.markdown(
            f"""
            <div style="
                background: #ffffff;
                border: 1px solid #e2e8f0;
                border-radius: 12px;
                padding: 0.55rem 0.65rem 0.45rem 0.65rem;
                margin-bottom: 0.75rem;
                text-align: center;
                box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
            ">
                <img src="data:image/png;base64,{logo_b64}"
                     alt="LIH — Laboratorio de Isotopía Hidrológica"
                     style="max-height: 84px; width: auto; display: block; margin: 0 auto;" />
                <div style="
                    margin-top: 0.35rem;
                    font-size: 0.72rem;
                    font-weight: 600;
                    color: #334155;
                    letter-spacing: 0.02em;
                ">Laboratorio de Isotopía Hidrológica</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.header("Sequence Data")

    uploaded_data = st.file_uploader(
        "Sequence File (.xlsx, .xls, .csv, .tsv)",
        type=["xlsx", "xls", "csv", "tsv", "txt"],
    )
    if uploaded_data is not None:
        raw_bytes = uploaded_data.getvalue()
        if raw_bytes != st.session_state.get("data_bytes") or uploaded_data.name != st.session_state.get("data_name"):
            st.session_state["data_bytes"] = raw_bytes
            st.session_state["data_name"] = uploaded_data.name
            st.session_state["mc_result"] = None
            st.session_state["auto_map_locked"] = False
            st.session_state["column_map"] = {}
            st.session_state["peak_filter_mode"] = "default"
            st.session_state["peak_filter_column"] = None
            st.session_state["peak_filter_values"] = []
            st.session_state["excluded_rows"] = []
            st.session_state["exclude_first_k"] = None
            suffix = uploaded_data.name.lower().rsplit(".", 1)[-1] if "." in uploaded_data.name else ""
            if suffix in {"csv", "tsv", "txt"}:
                st.session_state["delimiter"] = detect_delimiter(raw_bytes, uploaded_data.name)
            else:
                st.session_state["delimiter"] = None
            st.session_state["header_row"] = detect_header_row(
                raw_bytes,
                uploaded_data.name,
                delimiter=st.session_state["delimiter"],
            )

    sheet_name: Union[int, str] = 0
    if st.session_state["data_bytes"] is not None:
        sheets = list_excel_sheets(st.session_state["data_bytes"], st.session_state["data_name"])
        if len(sheets) > 1:
            picked_sheet = st.selectbox("Excel Worksheet", options=sheets, index=0)
            sheet_name = picked_sheet if picked_sheet is not None else sheets[0]
        elif len(sheets) == 1:
            sheet_name = sheets[0]

    st.markdown('<div style="height: 0.35rem"></div>', unsafe_allow_html=True)

    with st.expander("Built-in CF-IRMS Demos", expanded=False):
        c_demo1, c_demo2 = st.columns(2)
        if c_demo1.button("EA δ15N", use_container_width=True):
            fname, dbytes, demo_recipe = build_demo_sequence_bytes("nitrogen_ea")
            st.session_state["data_bytes"] = dbytes
            st.session_state["data_name"] = fname
            _apply_recipe_to_state(demo_recipe, lock_ingestion=True)
            st.rerun()
        if c_demo2.button("Water δ18O", use_container_width=True):
            fname, dbytes, demo_recipe = build_demo_sequence_bytes("water_o18")
            st.session_state["data_bytes"] = dbytes
            st.session_state["data_name"] = fname
            _apply_recipe_to_state(demo_recipe, lock_ingestion=True)
            st.rerun()
        if st.button("GasBench Carbonate δ18O (VPDB)", use_container_width=True):
            fname, dbytes, demo_recipe = build_demo_sequence_bytes("carbonate_gasbench")
            st.session_state["data_bytes"] = dbytes
            st.session_state["data_name"] = fname
            _apply_recipe_to_state(demo_recipe, lock_ingestion=True)
            st.rerun()

    active_profile: Optional[LabProfile] = None
    with st.expander("LabProfile & Saved Recipe (.toml)", expanded=False):
        uploaded_profile = st.file_uploader("Optional LabProfile (.toml)", type=["toml"])
        if uploaded_profile is not None:
            try:
                prof_text = uploaded_profile.getvalue().decode("utf-8")
                active_profile = LabProfile.from_toml_text(prof_text, source_name=uploaded_profile.name)
                st.success(f"Loaded profile: {active_profile.name}")
                prof_sig = f"{uploaded_profile.name}:{len(prof_text)}:{st.session_state['system_key']}"
                if prof_sig != st.session_state.get("loaded_profile_sig"):
                    st.session_state["loaded_profile_sig"] = prof_sig
                    st.session_state["profile_lab_name"] = active_profile.name
                    st.session_state["custom_standards_df"] = _standards_to_df(active_profile.standards)
                    cur_sys = st.session_state["system_key"]
                    ov = active_profile.systems.get(cur_sys)
                    if ov is not None:
                        if ov.technique:
                            st.session_state["technique"] = ov.technique
                        if ov.scale:
                            st.session_state["scale"] = ov.scale
                        if ov.header_row is not None:
                            st.session_state["header_row"] = int(ov.header_row)
                        if ov.delimiter is not None:
                            st.session_state["delimiter"] = ov.delimiter
                        if ov.decimal is not None:
                            st.session_state["decimal"] = ov.decimal
                        if ov.column_map:
                            st.session_state["column_map"] = dict(ov.column_map)
                            st.session_state["auto_map_locked"] = True
                        if ov.peak_filter_mode:
                            st.session_state["peak_filter_mode"] = ov.peak_filter_mode
                        if ov.peak_filter_column:
                            st.session_state["peak_filter_column"] = ov.peak_filter_column
                        if ov.peak_filter_values is not None:
                            st.session_state["peak_filter_values"] = list(ov.peak_filter_values)
                        if ov.blank_identifier:
                            st.session_state["blank_identifier"] = ov.blank_identifier
                        if ov.method_precision is not None:
                            st.session_state["profile_method_precision"] = float(ov.method_precision)
            except Exception as exc:
                st.error(f"Invalid LabProfile TOML: {exc}")

        uploaded_recipe = st.file_uploader("Restore Saved Recipe (.toml)", type=["toml"])
        if uploaded_recipe is not None and st.button("Apply Uploaded Recipe", use_container_width=True):
            try:
                loaded_recipe = RunRecipe.from_toml_text(
                    uploaded_recipe.getvalue().decode("utf-8"),
                    source_name=uploaded_recipe.name,
                )
                _apply_recipe_to_state(loaded_recipe, lock_ingestion=True)
                st.success("Recipe applied.")
                st.rerun()
            except Exception as exc:
                st.error(f"Invalid Recipe TOML: {exc}")

if st.session_state["data_bytes"] is None:
    with st.container(border=True):
        st.markdown("### Zero-Code CF-IRMS Reduction Workflow")
        st.markdown(
            "Upload an Excel or CSV/TSV sequence file in the left sidebar, or launch one of the built-in "
            "demonstration datasets below. All calculations execute locally in Python."
        )
        steps_html = "".join(
            f'<span class="iso-pill">{s}</span>'
            for s in (
                "0. Method & Import",
                "1. Triage & Exclusions",
                "2. Pre-Calibration Cues",
                "3. Calibration & QA/QC",
                "4. Kragten + MC Uncertainty",
                "5. Excel / HTML + Recipe",
            )
        )
        st.markdown(f'<div class="iso-step-strip">{steps_html}</div>', unsafe_allow_html=True)

    st.markdown('<div style="height: 0.5rem"></div>', unsafe_allow_html=True)

    c_h1, c_h2, c_h3 = st.columns(3, gap="medium")
    with c_h1:
        with st.container(border=True):
            st.markdown("#### EA-IRMS δ15N")
            st.markdown(
                '<p class="iso-demo-desc">Combustion nitrogen run with empty-capsule blank, varying-area '
                "linearity, drift monitor, %N, and replicate outlier triage.</p>",
                unsafe_allow_html=True,
            )
            if st.button("Load EA δ15N Demo", key="hero_demo_n", type="primary", use_container_width=True):
                fname, dbytes, demo_recipe = build_demo_sequence_bytes("nitrogen_ea")
                st.session_state["data_bytes"] = dbytes
                st.session_state["data_name"] = fname
                _apply_recipe_to_state(demo_recipe, lock_ingestion=True)
                st.rerun()

    with c_h2:
        with st.container(border=True):
            st.markdown("#### TC/EA Water δ18O")
            st.markdown(
                '<p class="iso-demo-desc">Pyrolysis liquid water run on VSMOW-SLAP with multi-injection '
                "memory carryover and first-k vial exclusion.</p>",
                unsafe_allow_html=True,
            )
            if st.button("Load Water δ18O Demo", key="hero_demo_o", type="primary", use_container_width=True):
                fname, dbytes, demo_recipe = build_demo_sequence_bytes("water_o18")
                st.session_state["data_bytes"] = dbytes
                st.session_state["data_name"] = fname
                _apply_recipe_to_state(demo_recipe, lock_ingestion=True)
                st.rerun()

    with c_h3:
        with st.container(border=True):
            st.markdown("#### GasBench Carbonate δ18O")
            st.markdown(
                '<p class="iso-demo-desc">VPDB carbonate equilibration file with preamble lines, custom '
                "headers, multi-peak selection (Peak 5), and NBS19/NBS18 anchors.</p>",
                unsafe_allow_html=True,
            )
            if st.button("Load Carbonate Demo", key="hero_demo_carb", type="primary", use_container_width=True):
                fname, dbytes, demo_recipe = build_demo_sequence_bytes("carbonate_gasbench")
                st.session_state["data_bytes"] = dbytes
                st.session_state["data_name"] = fname
                _apply_recipe_to_state(demo_recipe, lock_ingestion=True)
                st.rerun()
    st.stop()

context_bar_slot = st.empty()

tab_import, tab_triage, tab_corr, tab_cal, tab_res, tab_export = st.tabs(
    [
        "0. Method & Import",
        "1. Triage & Exclusions",
        "2. Pre-Calibration",
        "3. Calibration & QA/QC",
        "4. Results & Uncertainty",
        "5. Export & Recipe",
    ]
)

# === TAB 0: METHOD, SCALE, TABLE LAYOUT & COLUMN MAPPING ===
with tab_import:
    with st.container(border=True):
        st.subheader("A. CF-IRMS Technique, Isotope System & Reference Scale")
        c_m1, c_m2, c_m3 = st.columns(3)

        tech_keys = list(CFIRMS_TECHNIQUES.keys())
        cur_tech = st.session_state["technique"] if st.session_state["technique"] in tech_keys else "ea_irms"
        sel_tech_raw = c_m1.selectbox(
            "CF-IRMS Technique",
            options=tech_keys,
            index=tech_keys.index(cur_tech),
            format_func=lambda k: str(CFIRMS_TECHNIQUES[k]["label"]),
        )
        sel_tech: str = sel_tech_raw if sel_tech_raw is not None else cur_tech
        st.session_state["technique"] = sel_tech

        sys_keys = list(SYSTEM_CONFIGS.keys()) + ["custom"]
        cur_sys = st.session_state["system_key"] if st.session_state["system_key"] in sys_keys else "d15n"
        sel_sys_raw = c_m2.selectbox(
            "Isotope System (Analyte)",
            options=sys_keys,
            index=sys_keys.index(cur_sys),
            format_func=lambda k: SYSTEM_LABELS.get(k, k),
        )
        sel_sys: str = sel_sys_raw if sel_sys_raw is not None else cur_sys
        if sel_sys != st.session_state["system_key"]:
            st.session_state["system_key"] = sel_sys
            st.session_state["scale"] = _default_scale_for(sel_sys)
            st.session_state["profile_method_precision"] = None
            if not st.session_state.get("auto_map_locked"):
                st.session_state["column_map"] = {}

        scale_presets = list(ISOTOPE_SCALES.get(sel_sys, [])) + ["Custom..."]
        cur_scale = st.session_state.get("scale") or _default_scale_for(sel_sys)
        scale_idx = scale_presets.index(cur_scale) if cur_scale in scale_presets else len(scale_presets) - 1
        sel_scale_choice = c_m3.selectbox("Reference Scale", options=scale_presets, index=scale_idx)
        if sel_scale_choice == "Custom...":
            custom_scale = c_m3.text_input("Custom Scale Name", value=cur_scale if cur_scale != "Custom..." else "")
            st.session_state["scale"] = custom_scale.strip()
        else:
            st.session_state["scale"] = sel_scale_choice

        if sel_sys == "custom":
            cc1, cc2, cc3 = st.columns(3)
            st.session_state["custom_analyte_name"] = cc1.text_input(
                "Analyte Label", value=st.session_state.get("custom_analyte_name", "Custom Analyte")
            )
            st.session_state["custom_target_column"] = cc2.text_input(
                "Internal Column Key (lowercase)", value=st.session_state.get("custom_target_column", "d_custom")
            )
            st.session_state["custom_element_symbol"] = cc3.text_input(
                "Element Symbol (optional, e.g. C, N)", value=st.session_state.get("custom_element_symbol", "")
            )

        st.caption(str(CFIRMS_TECHNIQUES[sel_tech]["description"]))
        if sel_sys == "d13c" and st.session_state["scale"] == "VPDB-LSVEC":
            st.warning(
                "IUPAC/IAEA (2017) advised discontinuing LSVEC for δ13C due to atmospheric CO2 absorption drift. "
                "Use VPDB for modern runs; keep VPDB-LSVEC only when re-evaluating legacy datasets."
            )
        elif sel_sys == "d18o":
            if st.session_state["scale"] == "VPDB":
                st.info(
                    "δ18O scale set to **VPDB** (carbonates). Certified anchors/controls will be filtered to VPDB materials "
                    "(e.g., NBS19, IAEA-603, NBS18) and isolated from VSMOW-SLAP water standards."
                )
            elif st.session_state["scale"] == "VSMOW-SLAP":
                st.info(
                    "δ18O scale set to **VSMOW-SLAP** (waters / organics). Certified anchors/controls are filtered to "
                    "VSMOW-SLAP materials (e.g., VSMOW2, SLAP2, GISP, USGS45–48)."
                )

    with st.container(border=True):
        st.subheader("B. File Layout & Raw Table Preview")
        is_excel = st.session_state["data_name"].lower().endswith((".xlsx", ".xls", ".xlsm"))
        c_f1, c_f2, c_f3, c_f4, c_f5 = st.columns([1.0, 1.0, 1.0, 1.4, 1.3], vertical_alignment="bottom")
        new_hdr = int(
            c_f1.number_input(
                "Header Row (0-based)", min_value=0, max_value=50, value=int(st.session_state["header_row"])
            )
        )
        if new_hdr != st.session_state["header_row"]:
            st.session_state["header_row"] = new_hdr
            if not st.session_state.get("auto_map_locked"):
                st.session_state["column_map"] = {}

        if is_excel:
            c_f2.text_input("Delimiter", value="Excel Sheet", disabled=True)
            c_f3.text_input("Decimal", value=".", disabled=True)
        else:
            delim_opts: List[Optional[str]] = [None, ",", ";", "\t"]
            cur_delim = st.session_state.get("delimiter")
            d_idx = delim_opts.index(cur_delim) if cur_delim in delim_opts else 0
            sel_delim = c_f2.selectbox(
                "Delimiter",
                options=delim_opts,
                index=d_idx,
                format_func=lambda d: "Auto" if d is None else ("Tab" if d == "\t" else d),
            )
            if sel_delim != st.session_state.get("delimiter"):
                st.session_state["delimiter"] = sel_delim
                if not st.session_state.get("auto_map_locked"):
                    st.session_state["column_map"] = {}

            dec_opts = [".", ","]
            cur_dec = st.session_state.get("decimal", ".") if st.session_state.get("decimal") in dec_opts else "."
            st.session_state["decimal"] = c_f3.selectbox(
                "Decimal Separator", options=dec_opts, index=dec_opts.index(cur_dec)
            )

        preset_opts = ["auto"] + list(VENDOR_PRESETS.keys())
        cur_preset = st.session_state.get("vendor_preset", "auto")
        sel_preset = c_f4.selectbox(
            "Vendor Preset (Hints)",
            options=preset_opts,
            index=preset_opts.index(cur_preset) if cur_preset in preset_opts else 0,
            format_func=lambda p: "Auto-Detect" if p == "auto" else str(VENDOR_PRESETS[p]["label"]),
        )
        if sel_preset != st.session_state.get("vendor_preset"):
            st.session_state["vendor_preset"] = sel_preset
            if not st.session_state.get("auto_map_locked"):
                st.session_state["column_map"] = {}

        if c_f5.button("Auto-Detect Headers & Columns", use_container_width=True):
            st.session_state["auto_map_locked"] = False
            if not is_excel:
                st.session_state["delimiter"] = detect_delimiter(
                    st.session_state["data_bytes"], st.session_state["data_name"]
                )
            st.session_state["header_row"] = detect_header_row(
                st.session_state["data_bytes"],
                st.session_state["data_name"],
                sheet_name=sheet_name,
                delimiter=st.session_state["delimiter"],
            )
            st.session_state["column_map"] = {}
            st.rerun()

        raw_df = pd.DataFrame()
        try:
            raw_df = read_raw_table_bytes(
                st.session_state["data_bytes"],
                st.session_state["data_name"],
                sheet_name=sheet_name,
                header_row=int(st.session_state["header_row"]),
                delimiter=st.session_state["delimiter"],
                decimal=st.session_state["decimal"],
            )
        except Exception as exc:
            st.error(f"Could not read table preview at header_row={st.session_state['header_row']}: {exc}")

        if not raw_df.empty:
            with st.expander("Preview Raw Table (first 8 rows)", expanded=False):
                st.dataframe(raw_df.head(8), use_container_width=True, hide_index=True)

            target_col_hint = (
                st.session_state.get("custom_target_column", "d_custom")
                if sel_sys == "custom"
                else SYSTEM_CONFIGS[sel_sys].target_column
            )
            if not st.session_state.get("column_map"):
                matched_preset, guessed = guess_column_map(
                    raw_df.columns.tolist(),
                    target_column=target_col_hint,
                    vendor_preset=st.session_state["vendor_preset"],
                )
                st.session_state["column_map"] = guessed
                st.caption(f"Auto-matched columns using **{matched_preset}** preset (you can adjust any role below).")

            st.subheader("C. Column Mapping & Sample Peak Selection")

            raw_cols_opts: List[Optional[str]] = [None] + [str(c) for c in raw_df.columns]
            updated_col_map: Dict[str, str] = {}
            col_left, col_right = st.columns(2)
            roles_order = list(ROLE_LABELS.keys())
            for idx, role in enumerate(roles_order):
                container = col_left if idx % 2 == 0 else col_right
                cur_val = st.session_state["column_map"].get(role)
                opt_idx = raw_cols_opts.index(cur_val) if cur_val in raw_cols_opts else 0
                picked = container.selectbox(
                    ROLE_LABELS[role],
                    options=raw_cols_opts,
                    index=opt_idx,
                    format_func=lambda v: "— Not present / Unmapped —" if v is None else str(v),
                )
                if picked is not None:
                    updated_col_map[role] = str(picked)
            st.session_state["column_map"] = updated_col_map

            # Feedback on shared or conflicting column assignments
            rev_roles: Dict[str, List[str]] = {}
            for r_key, raw_col_val in updated_col_map.items():
                rev_roles.setdefault(raw_col_val, []).append(r_key)
            for raw_col_val, mapped_roles in rev_roles.items():
                if len(mapped_roles) > 1:
                    if set(mapped_roles) == {"area", "amplitude"}:
                        st.caption(
                            f"Sharing `{raw_col_val}` for both **Peak Area** (blank/linearity/%Element) and **Signal** triage."
                        )
                    else:
                        st.warning(
                            f"Column `{raw_col_val}` is assigned to multiple roles ({', '.join(mapped_roles)}); "
                            "keep each required role on its own column."
                        )

            # Visual Peak Picker
            mapped_peak_col = updated_col_map.get("peak_nr")
            if mapped_peak_col and mapped_peak_col in raw_df.columns:
                peak_summary = summarize_peak_candidates(
                    raw_df,
                    peak_col=mapped_peak_col,
                    amp_col=updated_col_map.get("amplitude"),
                    sample_col=updated_col_map.get("sample_name"),
                )
                if not peak_summary.empty:
                    st.markdown(f"**Peak / Component Candidates in `{mapped_peak_col}`:**")
                    st.dataframe(peak_summary, use_container_width=True, hide_index=True)

                pf_modes = ["default", "values", "none"]
                cur_pf_mode = (
                    st.session_state["peak_filter_mode"]
                    if st.session_state["peak_filter_mode"] in pf_modes
                    else "default"
                )
                sel_pf_mode = st.radio(
                    "Peak Filtering Mode",
                    options=pf_modes,
                    index=pf_modes.index(cur_pf_mode),
                    format_func=lambda m: {
                        "default": "Use System Preset Default",
                        "values": "Keep Specific Peak / Component Value(s)",
                        "none": "No Peak Filter (Keep All Rows — 1 row per injection)",
                    }[m],
                    horizontal=True,
                )
                st.session_state["peak_filter_mode"] = sel_pf_mode

                if sel_pf_mode == "values":
                    cand_values = peak_summary["value"].tolist()
                    cur_vals = [v for v in st.session_state.get("peak_filter_values", []) if v in cand_values]
                    if not cur_vals and cand_values:
                        # Smart heuristic default: highest count or last gasbench peak
                        cur_vals = [cand_values[-1] if sel_tech == "gasbench" else cand_values[0]]
                    picked_vals = st.multiselect(
                        f"Select Target Peak(s) in `{mapped_peak_col}`",
                        options=cand_values,
                        default=cur_vals,
                    )
                    st.session_state["peak_filter_column"] = mapped_peak_col
                    st.session_state["peak_filter_values"] = list(picked_vals)
            else:
                st.session_state["peak_filter_mode"] = "none"
                st.session_state["peak_filter_column"] = None
                st.session_state["peak_filter_values"] = []
                st.info("No Peak / Component column mapped — treating each row as one injection.")

    with st.container(border=True):
        st.subheader("D. In-House Working Standards & Save LabProfile (.toml)")
        edited_stds_df = st.data_editor(
            st.session_state["custom_standards_df"],
            use_container_width=True,
            num_rows="dynamic",
            hide_index=True,
            key="custom_stds_editor",
        )
        st.session_state["custom_standards_df"] = edited_stds_df

        target_col_for_stds = (
            st.session_state.get("custom_target_column", "d_custom").strip().lower()
            if sel_sys == "custom"
            else SYSTEM_CONFIGS[sel_sys].target_column
        )
        custom_stds_list = _df_to_standards(edited_stds_df, target_col_for_stds, st.session_state["scale"])

        c_p1, c_p2, c_p3 = st.columns([1.4, 1.0, 1.2], vertical_alignment="bottom")
        st.session_state["profile_lab_name"] = c_p1.text_input(
            "Lab Name (for LabProfile export)", value=st.session_state["profile_lab_name"]
        )
        default_mp = (
            st.session_state["profile_method_precision"]
            if st.session_state["profile_method_precision"] is not None
            else (SYSTEM_CONFIGS[sel_sys].method_precision if sel_sys in SYSTEM_CONFIGS else 0.15)
        )
        mp_input = float(
            c_p2.number_input("Method Precision 1σ (‰)", min_value=0.0, value=float(default_mp), format="%.3f")
        )
        st.session_state["profile_method_precision"] = mp_input

        export_profile = LabProfile(
            name=st.session_state["profile_lab_name"].strip() or "My Isotope Laboratory",
            default_blank_identifier=st.session_state.get("blank_identifier", "").strip() or None,
            standards=list(custom_stds_list)
            + (list(active_profile.standards) if active_profile and not custom_stds_list else []),
            systems={
                target_col_for_stds: SystemProfileOverride(
                    method_precision=mp_input,
                    blank_identifier=st.session_state.get("blank_identifier", "").strip() or None,
                    scale=st.session_state["scale"] or None,
                    technique=st.session_state["technique"],
                    header_row=int(st.session_state["header_row"]),
                    delimiter=st.session_state["delimiter"],
                    decimal=st.session_state["decimal"],
                    column_map=dict(st.session_state.get("column_map", {})),
                    peak_filter_mode=st.session_state["peak_filter_mode"],
                    peak_filter_column=st.session_state.get("peak_filter_column"),
                    peak_filter_values=list(st.session_state.get("peak_filter_values", [])),
                )
            },
        )
        c_p3.download_button(
            "Download LabProfile (.toml)",
            data=export_profile.to_toml().encode("utf-8"),
            file_name=f"{target_col_for_stds}_lab_profile.toml",
            mime="application/toml",
            use_container_width=True,
        )


# --- Construct active SystemConfig from Tab 0 selections & load Batch ---
ingestion_recipe_stub = RunRecipe(
    system=st.session_state["system_key"],
    sheet_name=sheet_name,
    technique=st.session_state["technique"],
    scale=st.session_state["scale"] or None,
    custom_analyte_name=st.session_state.get("custom_analyte_name")
    if st.session_state["system_key"] == "custom"
    else None,
    custom_target_column=st.session_state.get("custom_target_column")
    if st.session_state["system_key"] == "custom"
    else None,
    custom_element_symbol=st.session_state.get("custom_element_symbol")
    if st.session_state["system_key"] == "custom"
    else None,
    header_row=int(st.session_state["header_row"]),
    delimiter=st.session_state["delimiter"],
    decimal=st.session_state["decimal"],
    column_map=dict(st.session_state.get("column_map", {})),
    peak_filter_mode=st.session_state["peak_filter_mode"],
    peak_filter_column=st.session_state.get("peak_filter_column"),
    peak_filter_values=list(st.session_state.get("peak_filter_values", [])),
)
effective_config: SystemConfig = ingestion_recipe_stub.build_system_config()
if st.session_state.get("profile_method_precision") is not None:
    effective_config = replace(effective_config, method_precision=float(st.session_state["profile_method_precision"]))

# Combine profile standards + Tab 0 custom standards without overriding Tab 0 config choices
combined_custom_standards: List[ReferenceMaterial] = list(custom_stds_list)
if active_profile is not None:
    existing_names = {s.name.lower() for s in combined_custom_standards}
    for ps in active_profile.standards:
        if ps.name.lower() not in existing_names:
            combined_custom_standards.append(ps)

batch = None
batch_load_error: Optional[str] = None
try:
    batch = load_batch_from_bytes(
        st.session_state["data_bytes"],
        st.session_state["data_name"],
        config=effective_config,
        sheet_name=sheet_name,
        profile=None,
        header_row=int(st.session_state["header_row"]),
        delimiter=st.session_state["delimiter"],
        decimal=st.session_state["decimal"],
        custom_standards=combined_custom_standards,
    )
    if active_profile is not None:
        batch.profile = active_profile
except Exception as exc:
    batch_load_error = str(exc)

if batch is None:
    _render_context_bar(context_bar_slot, batch_obj=None, profile_obj=active_profile)
    msg = (
        f"Cannot load sequence into analytical pipeline yet: {batch_load_error}. "
        "Open **0. Method & Import** to verify Header Row, Delimiter, and Column Mapping (`Sample Name` and `Raw δ`)."
    )
    for t in (tab_triage, tab_corr, tab_cal, tab_res, tab_export):
        with t:
            st.error(msg)
    st.stop()

assert batch is not None

# Re-apply current exclusions so triage & cues reflect analyst selections immediately
if st.session_state.get("exclude_first_k"):
    batch.exclude_first_injections(int(st.session_state["exclude_first_k"]))
if st.session_state.get("excluded_rows"):
    valid_rows_in_df = (
        set(batch.replicates["row"].dropna().astype(int).tolist()) if "row" in batch.replicates else set()
    )
    to_excl = [int(r) for r in st.session_state["excluded_rows"] if int(r) in valid_rows_in_df]
    if to_excl:
        batch.exclude_rows(to_excl)

detected_stds = detect_known_standards(batch)
all_sample_names = sorted(batch.replicates["sample_name"].dropna().astype(str).unique().tolist())
standard_options = sorted(dict.fromkeys(detected_stds + all_sample_names))

# === TAB 1: TRIAGE & EXCLUSIONS ===
with tab_triage:
    n_total = len(batch.replicates)
    n_excl = int(batch.replicates["excluded"].sum())
    n_alerts = len(batch.alerts)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Injections", n_total)
    m2.metric("Included", n_total - n_excl)
    m3.metric("Excluded", n_excl)
    m4.metric("Active Alerts", n_alerts)

    with st.container(border=True):
        if batch.alerts.empty:
            st.success("0 active diagnostic alerts on the currently included injections.")
        else:
            st.warning(f"{len(batch.alerts)} diagnostic alert(s) detected:")
            st.dataframe(batch.alerts, use_container_width=True, hide_index=True)

        st.plotly_chart(build_amplitude_triage_figure(batch), use_container_width=True, theme="streamlit")

    with st.container(border=True):
        st.subheader("Quick Exclusions")
        c_q1, c_q2, c_q3, c_q4 = st.columns([1.2, 1.5, 1.5, 1.2], vertical_alignment="bottom")
        first_k_val = c_q1.number_input("First-k injections/vial", min_value=1, max_value=10, value=1, step=1)
        if c_q2.button("Exclude First-k per Block", use_container_width=True):
            st.session_state["exclude_first_k"] = int(first_k_val)
            st.rerun()
        if c_q3.button("Exclude Alerted Rows", use_container_width=True, disabled=batch.alerts.empty):
            alert_rows = [int(r) for r in batch.alerts["row"].dropna().tolist() if int(r) > 0]
            st.session_state["excluded_rows"] = sorted(set(st.session_state["excluded_rows"]) | set(alert_rows))
            st.rerun()
        if c_q4.button("Reset Exclusions", use_container_width=True):
            st.session_state["excluded_rows"] = []
            st.session_state["exclude_first_k"] = None
            st.rerun()

    with st.container(border=True):
        st.subheader("Injection Table (Toggle `excluded` checkboxes)")
        display_cols = [
            c
            for c in [
                "excluded",
                "row",
                "sample_name",
                batch.config.target_column,
                batch.config.amplitude_column,
                batch.find_preferred_area_column(batch.replicates),
                "amount",
            ]
            if c and c in batch.replicates.columns
        ]
        display_cols = list(dict.fromkeys(display_cols))
        edited_df = st.data_editor(
            batch.replicates[display_cols],
            use_container_width=True,
            hide_index=True,
            disabled=[c for c in display_cols if c != "excluded"],
            key="triage_editor",
        )
        if "row" in edited_df.columns:
            checked_rows = sorted(
                edited_df.loc[edited_df["excluded"].astype(bool), "row"].dropna().astype(int).tolist()
            )
            if checked_rows != sorted(st.session_state["excluded_rows"]) and st.button(
                "Apply Table Checkbox Changes", type="primary"
            ):
                st.session_state["excluded_rows"] = checked_rows
                st.session_state["exclude_first_k"] = None
                st.rerun()

# === TAB 2: PRE-CALIBRATION CORRECTIONS ===
with tab_corr:
    typical_list = ", ".join(CFIRMS_TECHNIQUES[st.session_state["technique"]]["typical_cues"])
    st.info(
        f"Active technique: **{CFIRMS_TECHNIQUES[st.session_state['technique']]['label']}** — "
        f"typical stages: `{typical_list}`. Stages execute in canonical order (`Memory → Blank → Linearity → Drift`)."
    )

    # 0b. Memory
    mem_status = "Active" if st.session_state["memory_enabled"] else "Off"
    with st.expander(
        f"Stage 0b — Memory (Carryover) Correction · {mem_status}",
        expanded=st.session_state["memory_enabled"],
    ):
        _render_cue(evaluate_memory_cue(batch, max_injections=int(st.session_state["memory_max_inj"])))
        mem_on = st.checkbox("Enable Memory Correction", value=bool(st.session_state["memory_enabled"]))
        st.session_state["memory_enabled"] = mem_on
        c_m1, c_m2 = st.columns(2)
        st.session_state["memory_max_inj"] = int(
            c_m1.number_input(
                "Max carryover injections", min_value=1, max_value=6, value=int(st.session_state["memory_max_inj"])
            )
        )
        st.session_state["memory_coeffs_text"] = c_m2.text_input(
            "Manual coefficients (optional, comma-separated, e.g. 0.05, 0.02)",
            value=st.session_state["memory_coeffs_text"],
        )

    mem_coeffs: Optional[List[float]] = None
    if st.session_state["memory_enabled"]:
        txt = st.session_state["memory_coeffs_text"].strip()
        if txt:
            try:
                mem_coeffs = [float(x.strip()) for x in txt.split(",") if x.strip()]
            except ValueError:
                st.error("Memory coefficients must be comma-separated numbers between 0 and 1.")
        try:
            batch.apply_memory_correction(
                coefficients=mem_coeffs, max_injections=int(st.session_state["memory_max_inj"])
            )
        except Exception as exc:
            st.error(f"Memory correction failed: {exc}")

    # 1. Blank
    blk_status = (
        f"Active ({st.session_state['blank_mode'].title()})" if st.session_state["blank_mode"] != "none" else "Off"
    )
    with st.expander(
        f"Stage 1 — Blank Correction · {blk_status}",
        expanded=st.session_state["blank_mode"] != "none",
    ):
        default_blk_id = (
            st.session_state["blank_identifier"]
            or (active_profile.get_blank_identifier(batch.config) if active_profile else "")
            or ""
        )
        if not default_blk_id:
            for cand in all_sample_names:
                if "blank" in cand.lower() or "bco" in cand.lower():
                    default_blk_id = cand
                    break

        blank_modes = ["none", "direct", "indirect"]
        blank_mode = st.radio(
            "Blank Correction Mode",
            options=blank_modes,
            index=blank_modes.index(st.session_state["blank_mode"]),
            format_func=lambda m: {
                "none": "Off",
                "direct": "Direct (Empty Capsule)",
                "indirect": "Indirect (Varying-Mass)",
            }[m],
            horizontal=True,
        )
        st.session_state["blank_mode"] = blank_mode

        if blank_mode == "indirect":
            ind_stds = st.multiselect(
                "Varying-mass standards (≥ 2 distinct standards)",
                options=standard_options,
                default=[s for s in st.session_state["indirect_blank_stds"] if s in standard_options],
            )
            st.session_state["indirect_blank_stds"] = ind_stds
        else:
            blank_opts: List[str] = [""] + list(all_sample_names)
            if default_blk_id and default_blk_id not in blank_opts:
                blank_opts.insert(1, default_blk_id)
            blank_opts.append("Custom...")
            cur_blk = default_blk_id if default_blk_id in blank_opts else ""
            sel_blk = st.selectbox(
                "Blank Sample Identifier",
                options=blank_opts,
                index=blank_opts.index(cur_blk),
                format_func=lambda v: "— Select blank sample —" if v == "" else v,
            )
            if sel_blk == "Custom...":
                blk_id_input = st.text_input("Custom Blank Identifier / Substring", value="").strip()
            else:
                blk_id_input = sel_blk or ""
            st.session_state["blank_identifier"] = blk_id_input
            _render_cue(evaluate_blank_cue(batch, blk_id_input))

    if st.session_state["blank_mode"] == "direct" and st.session_state["blank_identifier"].strip():
        try:
            batch.apply_blank_correction(blank_identifier=st.session_state["blank_identifier"].strip())
        except Exception as exc:
            st.error(f"Direct blank correction failed: {exc}")
    elif st.session_state["blank_mode"] == "indirect" and st.session_state["indirect_blank_stds"]:
        try:
            batch.apply_indirect_blank_correction(standards=st.session_state["indirect_blank_stds"])
        except Exception as exc:
            st.error(f"Indirect blank correction failed: {exc}")

    # 2. Linearity
    lin_status = "Active" if st.session_state["linearity_enabled"] else "Off"
    with st.expander(
        f"Stage 2 — Signal Intensity Linearity Correction · {lin_status}",
        expanded=st.session_state["linearity_enabled"],
    ):
        lin_mode = st.radio(
            "Linearity Slope Source",
            options=["inferred", "manual"],
            index=0 if st.session_state["linearity_mode"] == "inferred" else 1,
            format_func=lambda m: "Inferred from Run Replicates" if m == "inferred" else "Manual / Transferred Slope",
            horizontal=True,
        )
        st.session_state["linearity_mode"] = lin_mode

        if lin_mode == "inferred":
            lin_sub_opts = [""] + standard_options
            cur_sub = (
                st.session_state["linearity_substance"]
                if st.session_state["linearity_substance"] in lin_sub_opts
                else ""
            )
            lin_sub = st.selectbox(
                "Reference Substance (varying areas)", options=lin_sub_opts, index=lin_sub_opts.index(cur_sub)
            )
            st.session_state["linearity_substance"] = lin_sub
            _render_cue(evaluate_linearity_cue(batch, lin_sub or None))
            if lin_sub:
                st.plotly_chart(
                    build_linearity_figure(batch, substance_name=lin_sub),
                    use_container_width=True,
                    theme="streamlit",
                )
        else:
            c_l1, c_l2 = st.columns(2)
            st.session_state["linearity_slope"] = float(
                c_l1.number_input(
                    "Transferred Slope (‰ / area unit)", value=float(st.session_state["linearity_slope"]), format="%.6f"
                )
            )
            st.session_state["linearity_slope_se"] = float(
                c_l2.number_input(
                    "Slope Std Error (1σ)",
                    min_value=0.0,
                    value=float(st.session_state["linearity_slope_se"]),
                    format="%.6f",
                )
            )

        st.session_state["linearity_enabled"] = st.checkbox(
            "Enable Linearity Correction", value=bool(st.session_state["linearity_enabled"])
        )

    if st.session_state["linearity_enabled"]:
        try:
            if st.session_state["linearity_mode"] == "manual":
                batch.apply_linearity_correction(
                    slope=float(st.session_state["linearity_slope"]),
                    slope_std_err=float(st.session_state["linearity_slope_se"]),
                    area_ref=st.session_state.get("linearity_area_ref"),
                )
            elif st.session_state["linearity_substance"]:
                batch.apply_linearity_correction(
                    substance_name=st.session_state["linearity_substance"],
                    area_ref=st.session_state.get("linearity_area_ref"),
                )
        except Exception as exc:
            st.error(f"Linearity correction failed: {exc}")

    # 3. Drift
    drf_status = f"Active ({st.session_state['drift_method'].title()})" if st.session_state["drift_enabled"] else "Off"
    with st.expander(
        f"Stage 3 — Temporal Sequence Drift Correction · {drf_status}",
        expanded=st.session_state["drift_enabled"],
    ):
        mon_opts = [""] + standard_options
        cur_mon = st.session_state["drift_monitor"] if st.session_state["drift_monitor"] in mon_opts else ""
        c_d1, c_d2 = st.columns(2)
        sel_mon = c_d1.selectbox("Drift Monitor Standard", options=mon_opts, index=mon_opts.index(cur_mon))
        st.session_state["drift_monitor"] = sel_mon
        drift_methods = ["linear", "bracketing", "quadratic"]
        sel_dmethod = c_d2.selectbox(
            "Drift Model",
            options=drift_methods,
            index=drift_methods.index(st.session_state["drift_method"]),
        )
        st.session_state["drift_method"] = sel_dmethod
        _render_cue(evaluate_drift_cue(batch, sel_mon or None))
        if sel_mon:
            st.plotly_chart(
                build_drift_figure(batch, monitor_name=sel_mon, method=sel_dmethod),
                use_container_width=True,
                theme="streamlit",
            )

        st.session_state["drift_enabled"] = st.checkbox(
            "Enable Drift Correction", value=bool(st.session_state["drift_enabled"])
        )

# === TAB 3: CALIBRATION & QA/QC ===
with tab_cal:
    with st.container(border=True):
        st.subheader("Calibration Setup & Standards")
        c_s1, c_s2, c_s3 = st.columns(3)
        default_ancs = [a for a in st.session_state["anchors"] if a in standard_options]
        if not default_ancs and len(detected_stds) >= 2:
            default_ancs = detected_stds[:2]
        sel_anchors = c_s1.multiselect("Calibration Anchors", options=standard_options, default=default_ancs)
        st.session_state["anchors"] = sel_anchors

        sel_controls = c_s2.multiselect(
            "QC Controls (Trueness)",
            options=standard_options,
            default=[c for c in st.session_state["controls"] if c in standard_options],
        )
        st.session_state["controls"] = sel_controls

        default_drf_mons = [m for m in st.session_state["drift_monitors"] if m in standard_options]
        if st.session_state["drift_monitor"] and st.session_state["drift_monitor"] in standard_options:
            if st.session_state["drift_monitor"] not in default_drf_mons:
                default_drf_mons = [st.session_state["drift_monitor"]] + default_drf_mons
        sel_drift_mons = c_s3.multiselect("Drift Monitors", options=standard_options, default=default_drf_mons)
        st.session_state["drift_monitors"] = sel_drift_mons

        selected_rms = list(dict.fromkeys(sel_anchors + sel_controls + sel_drift_mons))
        missing_rms: List[str] = []
        if selected_rms:
            rm_scale = batch.config.scale.strip() if batch.config.scale else None
            rm_editor_df, missing_rms = build_selected_rm_editor_df(
                selected_rms,
                target_column=batch.config.target_column,
                scale=rm_scale,
                custom_standards=batch.custom_standards,
            )
            compat_names = [""] + list_compatible_standard_names(
                target_column=batch.config.target_column,
                scale=rm_scale,
                custom_standards=batch.custom_standards,
            )
            rm_title = (
                f"Reference Material Values ({len(missing_rms)} unrecognized — fill below)"
                if missing_rms
                else "Reference Material Values (inspect or override certified δ / u)"
            )
            with st.expander(rm_title, expanded=bool(missing_rms)):
                if missing_rms:
                    st.warning(
                        f"Unrecognized material(s): {', '.join(missing_rms)}. "
                        "Fill in `d_true` and `u_true` (1σ), or map `alias_of` to an existing RM, then click **Apply Reference Material Values**."
                    )
                else:
                    st.caption(
                        "Inspect active Reference Material values or override any certified δ / 1σ uncertainty for this batch "
                        "(edits also sync to LabProfile export in Tab 0)."
                    )
                edited_rm_df = st.data_editor(
                    rm_editor_df,
                    use_container_width=True,
                    hide_index=True,
                    disabled=["name", "status"],
                    column_config={
                        "name": st.column_config.TextColumn("Material"),
                        "status": st.column_config.TextColumn("Source"),
                        "alias_of": st.column_config.SelectboxColumn(
                            "Alias of existing RM",
                            options=compat_names,
                            help="Optional: copy certified values and aliases from a known standard.",
                        ),
                        "d_true": st.column_config.NumberColumn("d_true (‰)", format="%.4f"),
                        "u_true": st.column_config.NumberColumn("u_true (1σ, ‰)", min_value=0.0, format="%.4f"),
                        "scale": st.column_config.TextColumn("Scale"),
                        "mass_fraction": st.column_config.NumberColumn("%Element", min_value=0.0, format="%.3f"),
                        "u_mass_fraction": st.column_config.NumberColumn(
                            "u(%Element) (1σ)", min_value=0.0, format="%.3f"
                        ),
                    },
                    key="tab3_rm_editor",
                )
                if st.button(
                    "Apply Reference Material Values",
                    type="primary" if missing_rms else "secondary",
                ):
                    st.session_state["custom_standards_df"] = apply_rm_editor_edits(
                        edited_df=edited_rm_df,
                        original_df=rm_editor_df,
                        existing_custom_df=st.session_state["custom_standards_df"],
                        target_column=batch.config.target_column,
                        default_scale=rm_scale or "",
                        custom_standards=batch.custom_standards,
                    )
                    st.rerun()

        c_opt1, c_opt2, c_opt3 = st.columns(3, vertical_alignment="bottom")
        strat_names = list(STRATEGY_REGISTRY.keys())
        sel_strat = c_opt1.selectbox(
            "Calibration Strategy",
            options=strat_names,
            index=strat_names.index(st.session_state["strategy"]),
        )
        st.session_state["strategy"] = sel_strat
        st.session_state["use_method_precision"] = c_opt2.checkbox(
            "Use Method Precision Floor Only",
            value=bool(st.session_state["use_method_precision"]),
        )
        has_amount = "amount" in batch.replicates.columns and batch.replicates["amount"].notna().any()
        st.session_state["elemental_enabled"] = c_opt3.checkbox(
            f"Calibrate Elemental %{batch.config.element_symbol}",
            value=bool(st.session_state["elemental_enabled"]) and has_amount,
            disabled=not has_amount,
        )

        meta_file = st.file_uploader("Optional Sample Metadata (.csv)", type=["csv"], key="meta_csv")
        meta_df: Optional[pd.DataFrame] = None
        if meta_file is not None:
            try:
                meta_df = pd.read_csv(io.BytesIO(meta_file.getvalue()))
            except Exception as exc:
                st.error(f"Could not read metadata CSV: {exc}")

    # Build current RunRecipe and execute Batch pipeline deterministically
    recipe = RunRecipe(
        system=st.session_state["system_key"],
        sheet_name=sheet_name,
        excluded_rows=list(st.session_state["excluded_rows"]),
        exclude_first_k=st.session_state["exclude_first_k"],
        anchors=list(st.session_state["anchors"]),
        controls=list(st.session_state["controls"]),
        drift_monitors=list(st.session_state["drift_monitors"]),
        memory_enabled=bool(st.session_state["memory_enabled"]),
        memory_coefficients=mem_coeffs,
        memory_max_injections=int(st.session_state["memory_max_inj"]),
        blank_mode=st.session_state["blank_mode"],
        blank_identifier=st.session_state["blank_identifier"].strip() or None,
        indirect_blank_standards=list(st.session_state["indirect_blank_stds"]),
        linearity_enabled=bool(st.session_state["linearity_enabled"]),
        linearity_mode=st.session_state["linearity_mode"],
        linearity_substance=st.session_state["linearity_substance"].strip() or None,
        linearity_slope=float(st.session_state["linearity_slope"])
        if st.session_state["linearity_mode"] == "manual"
        else None,
        linearity_slope_std_err=float(st.session_state["linearity_slope_se"])
        if st.session_state["linearity_mode"] == "manual"
        else 0.0,
        linearity_area_ref=st.session_state.get("linearity_area_ref"),
        drift_enabled=bool(st.session_state["drift_enabled"]),
        drift_method=st.session_state["drift_method"],
        drift_monitor=st.session_state["drift_monitor"].strip() or None,
        strategy=st.session_state["strategy"],
        use_method_precision=bool(st.session_state["use_method_precision"]),
        elemental_enabled=bool(st.session_state["elemental_enabled"]),
        technique=st.session_state["technique"],
        scale=st.session_state["scale"] or None,
        custom_analyte_name=(
            st.session_state.get("custom_analyte_name") if st.session_state["system_key"] == "custom" else None
        ),
        custom_target_column=(
            st.session_state.get("custom_target_column") if st.session_state["system_key"] == "custom" else None
        ),
        custom_element_symbol=(
            st.session_state.get("custom_element_symbol") if st.session_state["system_key"] == "custom" else None
        ),
        header_row=int(st.session_state["header_row"]),
        delimiter=st.session_state["delimiter"],
        decimal=st.session_state["decimal"],
        column_map=dict(st.session_state.get("column_map", {})),
        peak_filter_mode=st.session_state["peak_filter_mode"],
        peak_filter_column=st.session_state.get("peak_filter_column"),
        peak_filter_values=list(st.session_state.get("peak_filter_values", [])),
        notes=st.session_state.get("notes", ""),
    )

    processed_ok = False
    if missing_rms:
        st.info(
            f"Complete the unrecognized Reference Material(s) ({', '.join(missing_rms)}) above and click "
            "**Apply Reference Material Values** to run calibration and QA/QC."
        )
    else:
        try:
            recipe.apply_to_batch(batch, process=True)
            if meta_df is not None:
                batch.join_metadata(meta_df)
            processed_ok = batch.summary is not None
        except Exception as exc:
            st.error(f"Calibration failed: {exc}")

    if processed_ok and batch.strategy is not None:
        with st.container(border=True):
            st.plotly_chart(build_calibration_figure(batch), use_container_width=True, theme="streamlit")
            k1, k2, k3 = st.columns(3)
            k1.metric("Calibration Slope", f"{batch.strategy.slope:.5f}")
            k2.metric("Calibration Intercept", f"{batch.strategy.intercept:.4f}")
            k3.metric("R²", f"{batch.strategy.r_squared:.5f}")

            if hasattr(batch.strategy, "lack_of_fit_pvalue") and len(batch.anchors) >= 3:
                s_yx = float(getattr(batch.strategy, "residual_std_err", 0.0))
                red_chi2 = float(getattr(batch.strategy, "reduced_chi_squared", 0.0))
                p_lof = float(getattr(batch.strategy, "lack_of_fit_pvalue", 1.0))
                st.caption(
                    f"Multi-anchor goodness-of-fit: s_y/x = {s_yx:.4f} ‰, reduced χ² = {red_chi2:.3f}, p = {p_lof:.4g}"
                )

        with st.container(border=True):
            qaqc_df = batch.get_qaqc(round_decimals=3)
            st.subheader("Control Standards (QA/QC Trueness)")
            if qaqc_df.empty:
                st.info("No QC control standards selected.")
            else:
                try:
                    st.dataframe(_style_qaqc_table(qaqc_df), use_container_width=True)
                except Exception:
                    st.dataframe(qaqc_df, use_container_width=True)

            if not batch.alerts.empty:
                st.warning("Post-calibration diagnostic alerts:")
                st.dataframe(batch.alerts, use_container_width=True, hide_index=True)

_render_context_bar(context_bar_slot, batch_obj=batch, profile_obj=active_profile, processed_ok=processed_ok)

# === TAB 4: RESULTS & UNCERTAINTY ===
with tab_res:
    if not processed_ok:
        st.info("Select calibration anchors in Tab 3 to compute final results and uncertainty budgets.")
    else:
        rep_raw = batch.get_report(round_decimals=None)
        u1, u2, u3 = st.columns(3)
        u1.metric("Reported Groups", len(rep_raw))
        med_uc = (
            float(rep_raw["combined_uncertainty"].dropna().median())
            if "combined_uncertainty" in rep_raw.columns and rep_raw["combined_uncertainty"].notna().any()
            else np.nan
        )
        u2.metric("Median u_c (k=1)", f"{med_uc:.3f} ‰" if pd.notna(med_uc) else "—")
        med_u_exp = (
            float(rep_raw["expanded_uncertainty"].dropna().median())
            if "expanded_uncertainty" in rep_raw.columns and rep_raw["expanded_uncertainty"].notna().any()
            else np.nan
        )
        u3.metric("Median Expanded U (95%)", f"{med_u_exp:.3f} ‰" if pd.notna(med_u_exp) else "—")

        with st.container(border=True):
            rep_df = batch.get_report(round_decimals=3).copy()
            if "eff_dof" in rep_df.columns:
                rep_df["eff_dof"] = rep_df["eff_dof"].apply(lambda v: "∞" if pd.notna(v) and np.isinf(float(v)) else v)
            st.subheader(
                f"Calibrated Sample Results ({batch.config.scale or 'Custom Scale'} — k=1 u_c and Welch-Satterthwaite Expanded U)"
            )
            st.dataframe(rep_df, use_container_width=True)

        with st.container(border=True):
            st.plotly_chart(build_uncertainty_budget_figure(batch), use_container_width=True, theme="streamlit")
            with st.expander("Numerical Uncertainty Budget (% Variance Contribution)"):
                st.dataframe(batch.get_uncertainty_budget(round_decimals=2), use_container_width=True)

        with st.expander("Advanced Metrology — GUM-S1 Monte Carlo Verification"):
            mc_dist = st.radio("Sampling Distribution", options=["normal", "student_t"], horizontal=True)
            if st.button("Run Monte Carlo (5,000 trials)"):
                try:
                    st.session_state["mc_result"] = propagate_monte_carlo(
                        batch,
                        n_trials=5_000,
                        seed=42,
                        distribution="student_t" if mc_dist == "student_t" else "normal",
                    ).round(4)
                except Exception as exc:
                    st.error(f"Monte Carlo failed: {exc}")
            if st.session_state["mc_result"] is not None:
                st.dataframe(st.session_state["mc_result"], use_container_width=True)

# === TAB 5: EXPORT & RECIPE ===
with tab_export:
    with st.container(border=True):
        st.subheader("Audit Notes & Downloads")
        st.session_state["notes"] = st.text_area(
            "Analyst Justification / Audit Notes (stored inside recipe.toml)",
            value=st.session_state.get("notes", ""),
            height=100,
        )
        recipe.notes = st.session_state["notes"]
        recipe_toml_str = recipe.to_toml()

        c_e1, c_e2, c_e3 = st.columns(3)
        c_e1.download_button(
            "Download Reproducible recipe.toml",
            data=recipe_toml_str.encode("utf-8"),
            file_name=f"{batch.filename.rsplit('.', 1)[0]}_recipe.toml",
            mime="application/toml",
            use_container_width=True,
        )

        if processed_ok:
            lab_label = active_profile.name if active_profile else st.session_state["profile_lab_name"]
            c_opts1, c_opts2 = st.columns(2)
            offline_html = c_opts1.checkbox("Embed offline Plotly JS inside HTML report", value=True)
            include_logo = c_opts2.checkbox("Include LIH logo in HTML report", value=True)
            c_e2.download_button(
                "Download ISO 17025 Excel (.xlsx)",
                data=export_excel_bytes(batch),
                file_name=f"{batch.filename.rsplit('.', 1)[0]}_Report.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                use_container_width=True,
            )
            c_e3.download_button(
                "Download HTML Report (.html)",
                data=export_html_bytes(
                    batch,
                    offline=offline_html,
                    lab_name=lab_label,
                    include_default_logo=include_logo,
                ),
                file_name=f"{batch.filename.rsplit('.', 1)[0]}_Report.html",
                mime="text/html",
                type="primary",
                use_container_width=True,
            )
        else:
            c_e2.info("Process calibration in Tab 3 to export Excel/HTML.")

    with st.expander("Preview recipe.toml", expanded=True):
        st.code(recipe_toml_str, language="toml")
