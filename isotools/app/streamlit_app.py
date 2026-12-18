"""
Interactive CF-IRMS Analyst Workbench built on isotools + Streamlit (runs locally & in stlite WASM).
"""

import hashlib
import importlib.resources
import io
from dataclasses import replace
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import numpy as np
import pandas as pd
import streamlit as st
from PIL import Image

from isotools.app.guidance import (
    AUTHOR_EMAIL,
    AUTHOR_NAME,
    BLANK_MODE_DESCRIPTIONS,
    DEMO_CARDS_META,
    DRIFT_MODEL_DESCRIPTIONS,
    EXPECTED_COLUMNS_GUIDE,
    FIELD_HELP,
    GITHUB_ISSUES_URL,
    GITHUB_PROFILE_URL,
    GITHUB_REPO_URL,
    GLOSSARY_ENTRIES,
    STRATEGY_DESCRIPTIONS,
    WORKFLOW_STEPS,
    build_builtin_standards_catalog_df,
    build_export_readiness_summary,
    build_template_csv_bytes,
    check_workflow_guardrails,
    summarize_mc_vs_kragten,
)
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

TAB_LABELS: List[str] = [
    ":material/tune: 0. Method & import",
    ":material/checklist: 1. Triage & exclusions",
    ":material/auto_fix_high: 2. Pre-calibration",
    ":material/straighten: 3. Calibration & QA/QC",
    ":material/analytics: 4. Results & uncertainty",
    ":material/download: 5. Export & recipe",
]

st.set_page_config(
    page_title="isotools — Interactive CF-IRMS Workbench",
    page_icon=":material/science:",
    layout="wide",
    menu_items={
        "Get Help": f"{GITHUB_REPO_URL}#documentation",
        "Report a bug": GITHUB_ISSUES_URL,
        "About": (
            f"**isotools CF-IRMS Workbench** — Created by **{AUTHOR_NAME}** "
            f"([{AUTHOR_EMAIL}](mailto:{AUTHOR_EMAIL}) · [GitHub]({GITHUB_REPO_URL})).\n\n"
            "FIRMS 3rd Ed. & ISO/IEC 17025 stable isotope scale normalization, diagnostics, "
            "and Kragten / GUM-S1 Monte Carlo uncertainty propagation. Runs 100% locally in Python."
        ),
    },
)


@st.cache_data(show_spinner=False)
def _cached_template_csv_bytes() -> bytes:
    return build_template_csv_bytes()


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_builtin_standards_df(
    target_column: Optional[str] = None,
    scale: Optional[str] = None,
) -> pd.DataFrame:
    return build_builtin_standards_catalog_df(target_column=target_column, scale=scale)


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_list_excel_sheets(data_bytes: bytes, data_name: str) -> List[str]:
    return list_excel_sheets(data_bytes, data_name)


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_read_raw_table(
    data_bytes: bytes,
    data_name: str,
    sheet_name: Union[int, str],
    header_row: int,
    delimiter: Optional[str],
    decimal: str,
) -> pd.DataFrame:
    return read_raw_table_bytes(
        data_bytes,
        data_name,
        sheet_name=sheet_name,
        header_row=header_row,
        delimiter=delimiter,
        decimal=decimal,
    )


@st.cache_data(max_entries=8, show_spinner=False)
def _cached_build_demo(
    demo_key: Literal["nitrogen_ea", "water_o18", "carbonate_gasbench"],
) -> Tuple[str, bytes, RunRecipe]:
    return build_demo_sequence_bytes(demo_key)


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_export_excel(cache_key: str, _batch: Any) -> bytes:
    del cache_key
    return export_excel_bytes(_batch)


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_export_html(
    cache_key: str,
    _batch: Any,
    offline: bool,
    lab_name: str,
    include_logo: bool,
    notes: Optional[str] = None,
    _mc_result: Optional[pd.DataFrame] = None,
) -> bytes:
    del cache_key
    return export_html_bytes(
        _batch,
        offline=offline,
        lab_name=lab_name,
        include_default_logo=include_logo,
        notes=notes,
        mc_result=_mc_result,
    )


@st.cache_data(show_spinner=False)
def _load_sidebar_logo_bytes() -> Optional[bytes]:
    """Loads the packaged LIH logo padded onto a white badge canvas for local & WASM rendering."""
    try:
        raw_png = importlib.resources.files("isotools.app").joinpath("assets/isologo_lih.png").read_bytes()
        with Image.open(io.BytesIO(raw_png)) as im:
            logo = im.convert("RGBA")
        canvas_w, canvas_h = max(logo.width + 520, 760), max(logo.height + 64, 510)
        badge = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
        offset_x = (canvas_w - logo.width) // 2
        offset_y = (canvas_h - logo.height) // 2
        badge.paste(logo, (offset_x, offset_y), logo)
        buf = io.BytesIO()
        badge.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


def _render_context_bar(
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

    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.badge(str(st.session_state.get("data_name", "")), icon=":material/description:", color="gray")
            st.badge(tech_short, icon=":material/biotech:", color="gray")
            st.badge(f"{sys_label} · {scale_label}", icon=":material/science:", color="blue")
            if batch_obj is not None and not batch_obj.replicates.empty:
                total_n = len(batch_obj.replicates)
                incl_n = total_n - int(batch_obj.replicates["excluded"].sum())
                st.badge(f"{incl_n}/{total_n} valid", icon=":material/fact_check:", color="gray")
                n_alerts = len(batch_obj.alerts)
                if n_alerts == 0:
                    st.badge("0 alerts", icon=":material/check_circle:", color="green")
                else:
                    st.badge(f"{n_alerts} alert(s)", icon=":material/warning:", color="orange")
            st.badge(f"Stages: {stages_text}", icon=":material/layers:", color="gray")
            if processed_ok and batch_obj is not None and getattr(batch_obj, "strategy", None) is not None:
                r2_val = float(batch_obj.strategy.r_squared)
                st.badge(f"Calibrated · R² = {r2_val:.4f}", icon=":material/verified:", color="green")
            elif batch_obj is not None:
                st.badge("Uncalibrated", icon=":material/pending:", color="gray")
            if profile_obj is not None:
                st.badge(f"Profile: {profile_obj.name}", icon=":material/badge:", color="blue")


def _empty_custom_standards_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "name": pd.Series(dtype="string"),
            "d_true": pd.Series(dtype="float64"),
            "u_true": pd.Series(dtype="float64"),
            "scale": pd.Series(dtype="string"),
            "aliases": pd.Series(dtype="string"),
            "mass_fraction": pd.Series(dtype="float64"),
            "u_mass_fraction": pd.Series(dtype="float64"),
        }
    )


def _style_qaqc_table(df: pd.DataFrame) -> Any:
    """Applies translucent theme-safe emerald/crimson row highlights on `Within_Unc`."""
    if "Within_Unc" not in df.columns or df.empty:
        return df

    def _row_bg(row: pd.Series) -> List[str]:
        val = row.get("Within_Unc")
        if bool(val):
            return ["background-color: rgba(16, 185, 129, 0.16)"] * len(row)
        return ["background-color: rgba(239, 68, 68, 0.16)"] * len(row)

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


def _parse_mem_coeffs(raw_text: str) -> Tuple[Optional[List[float]], Optional[str]]:
    txt = raw_text.strip()
    if not txt:
        return None, None
    try:
        return [float(x.strip()) for x in txt.split(",") if x.strip()], None
    except ValueError:
        return None, "Memory coefficients must be comma-separated numbers between 0 and 1."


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
    st.session_state["auto_matched_preset"] = ""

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
    if "meta_bytes" not in st.session_state:
        st.session_state["meta_bytes"] = None
        st.session_state["meta_name"] = ""
    if "mc_result" not in st.session_state:
        st.session_state["mc_result"] = None
    if "vendor_preset" not in st.session_state:
        st.session_state["vendor_preset"] = "auto"
    if "auto_matched_preset" not in st.session_state:
        st.session_state["auto_matched_preset"] = ""
    if "custom_standards_df" not in st.session_state:
        st.session_state["custom_standards_df"] = _empty_custom_standards_df()
    if "profile_lab_name" not in st.session_state:
        st.session_state["profile_lab_name"] = "My Isotope Laboratory"
    if "profile_method_precision" not in st.session_state:
        st.session_state["profile_method_precision"] = None
    if "loaded_profile_sig" not in st.session_state:
        st.session_state["loaded_profile_sig"] = ""
    if "uploader_nonce" not in st.session_state:
        st.session_state["uploader_nonce"] = 0


def _load_uploaded_sequence(raw_bytes: bytes, filename: str) -> None:
    """Initializes session state for a newly uploaded sequence file."""
    st.session_state["data_bytes"] = raw_bytes
    st.session_state["data_name"] = filename
    st.session_state["meta_bytes"] = None
    st.session_state["meta_name"] = ""
    st.session_state["mc_result"] = None
    st.session_state["auto_map_locked"] = False
    st.session_state["auto_matched_preset"] = ""
    st.session_state["column_map"] = {}
    st.session_state["peak_filter_mode"] = "default"
    st.session_state["peak_filter_column"] = None
    st.session_state["peak_filter_values"] = []
    st.session_state["excluded_rows"] = []
    st.session_state["exclude_first_k"] = None
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if suffix in {"csv", "tsv", "txt"}:
        st.session_state["delimiter"] = detect_delimiter(raw_bytes, filename)
    else:
        st.session_state["delimiter"] = None
    st.session_state["header_row"] = detect_header_row(
        raw_bytes,
        filename,
        delimiter=st.session_state["delimiter"],
    )


def _load_demo_sequence(demo_key: Literal["nitrogen_ea", "water_o18", "carbonate_gasbench"]) -> None:
    """Loads one of the built-in CF-IRMS demo datasets and reruns."""
    fname, dbytes, demo_recipe = _cached_build_demo(demo_key)
    st.session_state["data_bytes"] = dbytes
    st.session_state["data_name"] = fname
    st.session_state["meta_bytes"] = None
    st.session_state["meta_name"] = ""
    st.session_state["mc_result"] = None
    _apply_recipe_to_state(demo_recipe, lock_ingestion=True)
    st.session_state["_pending_tab"] = TAB_LABELS[0]
    st.session_state["_pending_toast"] = f"Loaded demo dataset: {fname}"
    st.rerun()


def _reset_sequence_state() -> None:
    """Clears the active sequence and returns to the landing page."""
    st.session_state["data_bytes"] = None
    st.session_state["data_name"] = ""
    st.session_state["meta_bytes"] = None
    st.session_state["meta_name"] = ""
    st.session_state["mc_result"] = None
    st.session_state["vendor_preset"] = "auto"
    st.session_state["auto_matched_preset"] = ""
    st.session_state["custom_standards_df"] = _empty_custom_standards_df()
    st.session_state["profile_method_precision"] = None
    st.session_state["loaded_profile_sig"] = ""
    st.session_state["uploader_nonce"] = int(st.session_state.get("uploader_nonce", 0)) + 1
    st.session_state.pop("active_tab", None)
    st.session_state.pop("_pending_tab", None)
    _apply_recipe_to_state(RunRecipe(), lock_ingestion=False)
    st.session_state["_pending_toast"] = "Returned to workbench home."
    st.rerun()


def _cue_suffix(cue: Dict[str, Any]) -> str:
    """Formats a compact status suffix for Stage expander headers."""
    status = str(cue.get("status", "unavailable"))
    if status == "recommended":
        return " · Recommended"
    if status == "optional":
        return " · Looks clean"
    return ""


def _render_step_nav(current_idx: int) -> None:
    """Renders safe Previous / Next step navigation buttons at the bottom of a workflow tab."""
    st.space("small")
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            if current_idx > 0:
                prev_label = TAB_LABELS[current_idx - 1].split(" ", 1)[1]
                if st.button(
                    f"Previous: {prev_label}",
                    key=f"nav_prev_{current_idx}",
                    icon=":material/arrow_back:",
                    help="Return to the previous workflow step.",
                ):
                    st.session_state["_pending_tab"] = TAB_LABELS[current_idx - 1]
                    st.rerun()
            st.caption(f"Step {current_idx + 1} of {len(TAB_LABELS)}")
            if current_idx < len(TAB_LABELS) - 1:
                next_label = TAB_LABELS[current_idx + 1].split(" ", 1)[1]
                if st.button(
                    f"Next: {next_label}",
                    key=f"nav_next_{current_idx}",
                    type="primary",
                    icon=":material/arrow_forward:",
                    help="Continue to the next workflow step.",
                ):
                    st.session_state["_pending_tab"] = TAB_LABELS[current_idx + 1]
                    st.rerun()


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
        return _empty_custom_standards_df()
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


def _apply_exclusions_to_batch(batch_obj: Any) -> None:
    if st.session_state.get("exclude_first_k"):
        batch_obj.exclude_first_injections(int(st.session_state["exclude_first_k"]))
    if st.session_state.get("excluded_rows"):
        valid_rows_in_df = (
            set(batch_obj.replicates["row"].dropna().astype(int).tolist()) if "row" in batch_obj.replicates else set()
        )
        to_excl = [int(r) for r in st.session_state["excluded_rows"] if int(r) in valid_rows_in_df]
        if to_excl:
            batch_obj.exclude_rows(to_excl)


@st.fragment
def _render_monte_carlo_section(batch_obj: Any) -> None:
    """Isolated fragment for GUM-S1 Monte Carlo uncertainty verification."""
    with st.expander("Advanced metrology — GUM-S1 Monte Carlo verification", icon=":material/casino:"):
        mc_raw = st.segmented_control(
            "Sampling distribution",
            options=["normal", "student_t"],
            default="normal",
            format_func=lambda d: "Normal" if d == "normal" else "Student-t",
            help=FIELD_HELP["mc_distribution"],
        )
        mc_dist = mc_raw if mc_raw is not None else "normal"
        if st.button(
            "Run Monte Carlo (5,000 trials)",
            icon=":material/play_arrow:",
            help=FIELD_HELP["mc_run_btn"],
        ):
            try:
                st.session_state["mc_result"] = propagate_monte_carlo(
                    batch_obj,
                    n_trials=5_000,
                    seed=42,
                    distribution="student_t" if mc_dist == "student_t" else "normal",
                ).round(4)
            except Exception as exc:
                st.error(f"Monte Carlo failed: {exc}")
        if st.session_state["mc_result"] is not None:
            mc_summary = summarize_mc_vs_kragten(batch_obj, st.session_state["mc_result"])
            if mc_summary is not None:
                st.caption(
                    f"Kragten vs. Monte Carlo agreement across {int(mc_summary['n_groups'])} group(s): "
                    f"median |Δu_c| = {mc_summary['median_abs_diff_uc']:.4f} ‰, "
                    f"max |Δu_c| = {mc_summary['max_abs_diff_uc']:.4f} ‰ "
                    f"({mc_summary['max_rel_diff_pct']:.2f}% max relative difference)."
                )
            st.dataframe(
                st.session_state["mc_result"],
                width="stretch",
                alt="Monte Carlo simulated means, standard uncertainties, and 95% coverage intervals",
            )


_init_defaults()

pending_tab = st.session_state.pop("_pending_tab", None)
if pending_tab in TAB_LABELS:
    st.session_state["active_tab"] = pending_tab

pending_toast = st.session_state.pop("_pending_toast", None)
if pending_toast:
    st.toast(str(pending_toast))

with st.container(horizontal=True, vertical_alignment="center"):
    st.title("isotools CF-IRMS Workbench", anchor=False)
    st.badge("ISO/IEC 17025 · FIRMS 3rd Ed.", icon=":material/verified:", color="blue")
    with st.popover(
        "Guide & glossary",
        icon=":material/help:",
        help="Quick workflow cheatsheet and definitions for key CF-IRMS and ISO 17025 metrology terms.",
    ):
        guide_view = st.segmented_control(
            "Reference view",
            options=["cheatsheet", "glossary"],
            default="cheatsheet",
            format_func=lambda v: "Workflow cheatsheet" if v == "cheatsheet" else "Metrology glossary",
            key="masthead_guide_view",
        )
        if guide_view == "glossary":
            for entry in GLOSSARY_ENTRIES:
                st.markdown(f"**{entry['term']}** — {entry['definition']}")
        else:
            st.markdown(
                "**Canonical processing order:** `Exclusions` → `Memory` → `Blank` → `Linearity` → "
                "`Drift` → `Scale Normalization`."
            )
            for step in WORKFLOW_STEPS:
                st.markdown(f"- **{step['title']}**: {step['summary']}")
            st.info(
                "Conventions: All uncertainties (u_true, method precision, u_c) are strict 1σ (k = 1). "
                "Elemental %Element values are entered on a 0–100 weight-percent scale (e.g. 9.52 for 9.52% N)."
            )
st.caption(
    "Zero-code stable isotope scale normalization, diagnostics, and uncertainty budgeting — 100% local in Python."
)

# --- Sidebar: Logo, Data Source, LabProfile, and Recipe Import ---
with st.sidebar:
    logo_bytes = _load_sidebar_logo_bytes()
    if logo_bytes:
        with st.container(border=True):
            st.image(logo_bytes, width="stretch", alt="LIH — Laboratorio de Isotopía Hidrológica")
            st.caption("Laboratorio de Isotopía Hidrológica", text_alignment="center")

    st.header("Sequence data")

    if st.session_state["data_bytes"] is not None:
        if st.button(
            "Close sequence / Home",
            key="sidebar_reset_home",
            icon=":material/home:",
            help=FIELD_HELP["reset_home"],
            width="stretch",
        ):
            _reset_sequence_state()

    uploaded_data = st.file_uploader(
        "Sequence file (.xlsx, .xls, .csv, .tsv)",
        type=["xlsx", "xls", "csv", "tsv", "txt"],
        key=f"sidebar_uploader_{st.session_state['uploader_nonce']}",
        help=FIELD_HELP["sequence_upload"],
    )
    if uploaded_data is not None:
        raw_bytes = uploaded_data.getvalue()
        if raw_bytes != st.session_state.get("data_bytes") or uploaded_data.name != st.session_state.get("data_name"):
            _load_uploaded_sequence(raw_bytes, uploaded_data.name)
            st.toast(f"Loaded sequence: {uploaded_data.name}")

    sheet_name: Union[int, str] = 0
    if st.session_state["data_bytes"] is not None:
        sheets = _cached_list_excel_sheets(st.session_state["data_bytes"], st.session_state["data_name"])
        if len(sheets) > 1:
            picked_sheet = st.selectbox(
                "Excel worksheet",
                options=sheets,
                index=0,
                help=FIELD_HELP["excel_sheet"],
            )
            sheet_name = picked_sheet if picked_sheet is not None else sheets[0]
        elif len(sheets) == 1:
            sheet_name = sheets[0]

    st.space("small")

    with st.expander("Built-in CF-IRMS demos", expanded=False, icon=":material/science:"):
        c_demo1, c_demo2 = st.columns(2)
        if c_demo1.button("EA δ15N", width="stretch", help=FIELD_HELP["demo_nitrogen_ea"]):
            _load_demo_sequence("nitrogen_ea")
        if c_demo2.button("Water δ18O", width="stretch", help=FIELD_HELP["demo_water_o18"]):
            _load_demo_sequence("water_o18")
        if st.button(
            "GasBench Carbonate δ18O (VPDB)",
            width="stretch",
            help=FIELD_HELP["demo_carbonate_gasbench"],
        ):
            _load_demo_sequence("carbonate_gasbench")

    active_profile: Optional[LabProfile] = None
    with st.expander("LabProfile & saved recipe (.toml)", expanded=False, icon=":material/folder_open:"):
        uploaded_profile = st.file_uploader(
            "Optional LabProfile (.toml)",
            type=["toml"],
            help=FIELD_HELP["lab_profile_upload"],
        )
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

        uploaded_recipe = st.file_uploader(
            "Restore saved recipe (.toml)",
            type=["toml"],
            help=FIELD_HELP["recipe_upload"],
        )
        if uploaded_recipe is not None and st.button(
            "Apply uploaded recipe", icon=":material/upload:", width="stretch"
        ):
            try:
                loaded_recipe = RunRecipe.from_toml_text(
                    uploaded_recipe.getvalue().decode("utf-8"),
                    source_name=uploaded_recipe.name,
                )
                st.session_state["mc_result"] = None
                _apply_recipe_to_state(loaded_recipe, lock_ingestion=True)
                st.session_state["_pending_toast"] = f"Applied recipe: {uploaded_recipe.name}"
                st.rerun()
            except Exception as exc:
                st.error(f"Invalid Recipe TOML: {exc}")

    st.divider()
    st.caption(
        f"Built by [{AUTHOR_NAME}]({GITHUB_PROFILE_URL}) · "
        f"[GitHub]({GITHUB_REPO_URL}) · "
        f"[Report a bug]({GITHUB_ISSUES_URL}) · "
        f"[{AUTHOR_EMAIL}](mailto:{AUTHOR_EMAIL})"
    )

if st.session_state["data_bytes"] is None:
    with st.container(border=True):
        st.subheader("Zero-code CF-IRMS reduction workbench", anchor=False)
        st.markdown(
            "Turn raw continuous-flow IRMS sequence exports into scale-normalized results, ISO/IEC 17025 "
            "uncertainty budgets, and reproducible processing recipes — without writing Python code."
        )
        with st.container(horizontal=True):
            st.badge("δ15N · δ13C · δ2H · δ18O · δ34S + Custom", icon=":material/science:", color="blue")
            st.badge("Thermo · Elementar · Sercon · CSV / Excel", icon=":material/table_view:", color="gray")
            st.badge("Kragten + GUM-S1 Monte Carlo", icon=":material/analytics:", color="gray")
            st.badge("100% Local · Files Never Leave Your Device", icon=":material/lock:", color="green")

        st.space("small")
        c_hero_up, c_hero_tip = st.columns([1.5, 1.0], gap="medium")
        with c_hero_up:
            landing_upload = st.file_uploader(
                "Drop your CF-IRMS sequence file here (.xlsx, .xls, .csv, .tsv)",
                type=["xlsx", "xls", "csv", "tsv", "txt"],
                key=f"landing_uploader_{st.session_state['uploader_nonce']}",
                help=FIELD_HELP["sequence_upload"],
            )
            if landing_upload is not None:
                _load_uploaded_sequence(landing_upload.getvalue(), landing_upload.name)
                st.session_state["_pending_toast"] = f"Loaded sequence: {landing_upload.name}"
                st.rerun()
        with c_hero_tip:
            with st.container(border=True, height="stretch"):
                st.markdown("**:material/tips_and_updates: Need a starting point?**")
                st.caption(
                    "Launch one of the interactive demos below, grab the starter CSV template in the reference "
                    "drawer, or attach a saved LabProfile / recipe (.toml) in the left sidebar."
                )

    st.space("small")
    st.subheader("How the workbench flows", anchor=False)
    for row_start in (0, 3):
        step_cols = st.columns(3, gap="small")
        for col, step_info in zip(step_cols, WORKFLOW_STEPS[row_start : row_start + 3], strict=True):
            with col:
                with st.container(border=True, height="stretch"):
                    st.markdown(f"**{step_info['icon']} {step_info['title']}**")
                    st.caption(step_info["summary"])

    st.space("small")
    st.subheader("Or explore a built-in CF-IRMS dataset", anchor=False)
    demo_keys: List[Literal["nitrogen_ea", "water_o18", "carbonate_gasbench"]] = [
        "nitrogen_ea",
        "water_o18",
        "carbonate_gasbench",
    ]
    demo_cols = st.columns(3, gap="medium")
    for col, dkey in zip(demo_cols, demo_keys, strict=True):
        meta = DEMO_CARDS_META[dkey]
        with col:
            with st.container(border=True, height="stretch"):
                st.markdown(f"#### {meta['icon']} {meta['title']}")
                with st.container(horizontal=True):
                    for badge_lbl, badge_color in meta["badges"]:
                        st.badge(badge_lbl, color=badge_color)
                st.caption(meta["summary"])
                st.caption(f"*{meta['highlights']}*")
                st.space("stretch")
                if st.button(
                    meta["button_label"],
                    key=meta["button_key"],
                    type="primary",
                    icon=":material/play_arrow:",
                    width="stretch",
                    help=FIELD_HELP[meta["help_key"]],
                ):
                    _load_demo_sequence(dkey)

    st.space("small")
    with st.expander("Expected file format & starter CSV template", expanded=False, icon=":material/table_chart:"):
        st.caption(
            "Only **Sample Name** and **Raw δ Value** are strictly required; optional columns unlock signal "
            "triage, blank/linearity/drift corrections, and elemental % calibration."
        )
        st.dataframe(
            pd.DataFrame(EXPECTED_COLUMNS_GUIDE),
            width="stretch",
            hide_index=True,
            alt="Guide to required and optional sequence file columns and the features each enables",
        )
        st.download_button(
            "Download starter CSV template",
            data=_cached_template_csv_bytes(),
            file_name="isotools_starter_template.csv",
            mime="text/csv",
            key="landing_dl_template",
            icon=":material/download:",
            help=FIELD_HELP["dl_template_csv"],
        )

    with st.expander("Built-in certified international standards", expanded=False, icon=":material/library_books:"):
        sys_filter_opts = ["all", "d15n", "d13c", "d2h", "d18o", "d34s"]
        picked_iso = st.selectbox(
            "Filter by isotope system",
            options=sys_filter_opts,
            index=0,
            format_func=lambda s: "All isotope systems" if s == "all" else SYSTEM_LABELS.get(s, s),
            key="landing_std_filter",
        )
        cat_df = _cached_builtin_standards_df(
            target_column=None if (picked_iso is None or picked_iso == "all") else picked_iso,
            scale=None,
        )
        st.dataframe(
            cat_df,
            width="stretch",
            hide_index=True,
            column_config={
                "d_true (‰)": st.column_config.NumberColumn("d_true (‰)", format="%.3f"),
                "u_true (1σ, ‰)": st.column_config.NumberColumn("u_true (1σ, ‰)", format="%.3f"),
                "%Element": st.column_config.NumberColumn("%Element (wt%)", format="%.2f"),
            },
            alt="Certified international IAEA, USGS, NIST, and IUPAC reference materials included in isotools",
        )
        st.caption("In-house working standards can be added in **Tab 0** or loaded via a reusable `LabProfile.toml`.")

    with st.expander("LabProfile vs. recipe, 1σ convention & privacy", expanded=False, icon=":material/verified_user:"):
        c_ref1, c_ref2 = st.columns(2)
        with c_ref1:
            st.markdown("**`LabProfile.toml` (reusable lab setup)**")
            st.caption(
                "Stores your laboratory's in-house working standards, method repeatability (1σ), default blank "
                "identifier, column mappings, and HTML report branding across batches."
            )
        with c_ref2:
            st.markdown("**`recipe.toml` (single-batch audit trail)**")
            st.caption(
                "Captures every analyst decision for one specific run (exclusions, Memory/Blank/Linearity/Drift "
                "parameters, Anchors, Strategy, and notes) for deterministic ISO 17025 replay."
            )
        st.info(
            "All uncertainties entered or reported here use strict 1σ (k = 1) standard uncertainties unless labeled "
            "as 95% Expanded U. Processing executes locally in your Python/WebAssembly runtime."
        )
    st.space("small")
    st.caption(
        f"Created by [{AUTHOR_NAME}]({GITHUB_PROFILE_URL}) · "
        f"[Source on GitHub]({GITHUB_REPO_URL}) · "
        f"[Report a bug]({GITHUB_ISSUES_URL}) · "
        f"[{AUTHOR_EMAIL}](mailto:{AUTHOR_EMAIL})"
    )
    st.stop()


# --- Decoupled Top-Level Table Read & Deterministic Batch Pipeline ---
tech_keys = list(CFIRMS_TECHNIQUES.keys())
cur_tech = st.session_state["technique"] if st.session_state["technique"] in tech_keys else "ea_irms"
sys_keys = list(SYSTEM_CONFIGS.keys()) + ["custom"]
cur_sys = st.session_state["system_key"] if st.session_state["system_key"] in sys_keys else "d15n"

raw_df = pd.DataFrame()
raw_read_error: Optional[str] = None
try:
    raw_df = _cached_read_raw_table(
        st.session_state["data_bytes"],
        st.session_state["data_name"],
        sheet_name=sheet_name,
        header_row=int(st.session_state["header_row"]),
        delimiter=st.session_state["delimiter"],
        decimal=st.session_state["decimal"],
    )
except Exception as exc:
    raw_read_error = str(exc)

target_col_hint = (
    st.session_state.get("custom_target_column", "d_custom")
    if cur_sys == "custom"
    else SYSTEM_CONFIGS[cur_sys].target_column
)
if not raw_df.empty and not st.session_state.get("column_map"):
    matched_preset, guessed = guess_column_map(
        raw_df.columns.tolist(),
        target_column=target_col_hint,
        vendor_preset=st.session_state["vendor_preset"],
    )
    st.session_state["column_map"] = guessed
    st.session_state["auto_matched_preset"] = matched_preset

target_col_for_stds = (
    str(st.session_state.get("custom_target_column", "d_custom")).strip().lower()
    if cur_sys == "custom"
    else SYSTEM_CONFIGS[cur_sys].target_column
)
custom_stds_list = _df_to_standards(
    st.session_state["custom_standards_df"],
    target_col_for_stds,
    str(st.session_state.get("scale") or ""),
)
combined_custom_standards: List[ReferenceMaterial] = list(custom_stds_list)
if active_profile is not None:
    existing_names = {s.name.lower() for s in combined_custom_standards}
    for ps in active_profile.standards:
        if ps.name.lower() not in existing_names:
            combined_custom_standards.append(ps)

ingestion_recipe_stub = RunRecipe(
    system=cur_sys,
    sheet_name=sheet_name,
    technique=cur_tech,
    scale=st.session_state["scale"] or None,
    custom_analyte_name=st.session_state.get("custom_analyte_name") if cur_sys == "custom" else None,
    custom_target_column=st.session_state.get("custom_target_column") if cur_sys == "custom" else None,
    custom_element_symbol=st.session_state.get("custom_element_symbol") if cur_sys == "custom" else None,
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

precal_alerts = pd.DataFrame()
detected_stds: List[str] = []
all_sample_names: List[str] = []
standard_options: List[str] = []
selected_rms: List[str] = []
missing_rms: List[str] = []
rm_editor_df = pd.DataFrame()
compat_names: List[str] = [""]
mem_coeffs: Optional[List[float]] = None
mem_coeff_error: Optional[str] = None
processed_ok = False
calibration_error: Optional[str] = None
meta_error: Optional[str] = None
recipe: Optional[RunRecipe] = None

if batch is not None:
    _apply_exclusions_to_batch(batch)
    precal_alerts = batch.alerts.copy()

    detected_stds = detect_known_standards(batch)
    all_sample_names = sorted(batch.replicates["sample_name"].dropna().astype(str).unique().tolist())
    standard_options = sorted(dict.fromkeys(detected_stds + all_sample_names))

    # Default anchors when sequence starts without pre-populated anchors
    eff_anchors = [a for a in st.session_state["anchors"] if a in standard_options]
    if not eff_anchors and len(detected_stds) >= 2:
        eff_anchors = detected_stds[:2]
        st.session_state["anchors"] = eff_anchors
    eff_controls = [c for c in st.session_state["controls"] if c in standard_options]
    eff_drift_mons = [m for m in st.session_state["drift_monitors"] if m in standard_options]
    if st.session_state["drift_monitor"] and st.session_state["drift_monitor"] in standard_options:
        if st.session_state["drift_monitor"] not in eff_drift_mons:
            eff_drift_mons = [st.session_state["drift_monitor"]] + eff_drift_mons

    selected_rms = list(dict.fromkeys(eff_anchors + eff_controls + eff_drift_mons))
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

    mem_coeffs, mem_coeff_error = _parse_mem_coeffs(st.session_state["memory_coeffs_text"])

    meta_df: Optional[pd.DataFrame] = None
    if st.session_state.get("meta_bytes") is not None:
        try:
            meta_df = pd.read_csv(io.BytesIO(st.session_state["meta_bytes"]))
        except Exception as exc:
            meta_error = f"Could not read metadata CSV: {exc}"

    has_amount = bool("amount" in batch.replicates.columns and batch.replicates["amount"].notna().any())
    recipe = RunRecipe(
        system=cur_sys,
        sheet_name=sheet_name,
        excluded_rows=list(st.session_state["excluded_rows"]),
        exclude_first_k=st.session_state["exclude_first_k"],
        anchors=list(eff_anchors),
        controls=list(eff_controls),
        drift_monitors=list(eff_drift_mons),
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
        elemental_enabled=bool(st.session_state["elemental_enabled"]) and has_amount,
        technique=cur_tech,
        scale=st.session_state["scale"] or None,
        custom_analyte_name=st.session_state.get("custom_analyte_name") if cur_sys == "custom" else None,
        custom_target_column=st.session_state.get("custom_target_column") if cur_sys == "custom" else None,
        custom_element_symbol=st.session_state.get("custom_element_symbol") if cur_sys == "custom" else None,
        header_row=int(st.session_state["header_row"]),
        delimiter=st.session_state["delimiter"],
        decimal=st.session_state["decimal"],
        column_map=dict(st.session_state.get("column_map", {})),
        peak_filter_mode=st.session_state["peak_filter_mode"],
        peak_filter_column=st.session_state.get("peak_filter_column"),
        peak_filter_values=list(st.session_state.get("peak_filter_values", [])),
        notes=st.session_state.get("notes", ""),
    )

    if not missing_rms:
        try:
            recipe.apply_to_batch(batch, process=True)
            if meta_df is not None:
                batch.join_metadata(meta_df)
            processed_ok = batch.summary is not None
        except Exception as exc:
            calibration_error = str(exc)

_render_context_bar(batch_obj=batch, profile_obj=active_profile, processed_ok=processed_ok)

tab_import, tab_triage, tab_corr, tab_cal, tab_res, tab_export = st.tabs(
    TAB_LABELS,
    key="active_tab",
    on_change="rerun",
)

# === TAB 0: METHOD, SCALE, TABLE LAYOUT & COLUMN MAPPING ===
if tab_import.open:
    with tab_import:
        tab0_changed = False
        if batch is not None:
            n_inj = len(batch.replicates)
            st.success(
                f"Import ready: parsed {n_inj} injection(s) for `{effective_config.target_column}` "
                f"({effective_config.scale or 'Custom scale'}); recognized {len(detected_stds)} "
                "built-in/profile standard(s).",
                icon=":material/check_circle:",
            )
        else:
            st.warning(
                f"Import incomplete: {batch_load_error or raw_read_error or 'Verify Header Row and required columns below.'}",
                icon=":material/warning:",
            )

        with st.container(border=True):
            st.subheader("A. CF-IRMS technique, isotope system & reference scale")
            c_m1, c_m2, c_m3 = st.columns(3)

            sel_tech_raw = c_m1.selectbox(
                "CF-IRMS Technique",
                options=tech_keys,
                index=tech_keys.index(cur_tech),
                format_func=lambda k: str(CFIRMS_TECHNIQUES[k]["label"]),
                help=FIELD_HELP["technique"],
            )
            sel_tech: str = sel_tech_raw if sel_tech_raw is not None else cur_tech
            if sel_tech != st.session_state["technique"]:
                st.session_state["technique"] = sel_tech
                tab0_changed = True

            sel_sys_raw = c_m2.selectbox(
                "Isotope System (Analyte)",
                options=sys_keys,
                index=sys_keys.index(cur_sys),
                format_func=lambda k: SYSTEM_LABELS.get(k, k),
                help=FIELD_HELP["system_key"],
            )
            sel_sys: str = sel_sys_raw if sel_sys_raw is not None else cur_sys
            if sel_sys != st.session_state["system_key"]:
                st.session_state["system_key"] = sel_sys
                st.session_state["scale"] = _default_scale_for(sel_sys)
                st.session_state["profile_method_precision"] = None
                if not st.session_state.get("auto_map_locked"):
                    st.session_state["column_map"] = {}
                tab0_changed = True

            scale_presets = list(ISOTOPE_SCALES.get(sel_sys, [])) + ["Custom..."]
            cur_scale = st.session_state.get("scale") or _default_scale_for(sel_sys)
            scale_idx = scale_presets.index(cur_scale) if cur_scale in scale_presets else len(scale_presets) - 1
            sel_scale_choice = c_m3.selectbox(
                "Reference Scale",
                options=scale_presets,
                index=scale_idx,
                help=FIELD_HELP["scale"],
            )
            if sel_scale_choice == "Custom...":
                custom_scale = c_m3.text_input(
                    "Custom Scale Name",
                    value=cur_scale if cur_scale != "Custom..." else "",
                    help=FIELD_HELP["scale"],
                ).strip()
                if custom_scale != st.session_state.get("scale", ""):
                    st.session_state["scale"] = custom_scale
                    tab0_changed = True
            else:
                if sel_scale_choice != st.session_state.get("scale"):
                    st.session_state["scale"] = sel_scale_choice
                    tab0_changed = True

            if sel_sys == "custom":
                cc1, cc2, cc3 = st.columns(3)
                new_an = cc1.text_input(
                    "Analyte Label",
                    value=st.session_state.get("custom_analyte_name", "Custom Analyte"),
                    help=FIELD_HELP["custom_analyte_name"],
                )
                new_tc = cc2.text_input(
                    "Internal Column Key (lowercase)",
                    value=st.session_state.get("custom_target_column", "d_custom"),
                    help=FIELD_HELP["custom_target_column"],
                )
                new_el = cc3.text_input(
                    "Element Symbol (optional, e.g. C, N)",
                    value=st.session_state.get("custom_element_symbol", ""),
                    help=FIELD_HELP["custom_element_symbol"],
                )
                if (
                    new_an != st.session_state.get("custom_analyte_name")
                    or new_tc != st.session_state.get("custom_target_column")
                    or new_el != st.session_state.get("custom_element_symbol")
                ):
                    st.session_state["custom_analyte_name"] = new_an
                    st.session_state["custom_target_column"] = new_tc
                    st.session_state["custom_element_symbol"] = new_el
                    tab0_changed = True

            st.caption(str(CFIRMS_TECHNIQUES[sel_tech]["description"]))
            if sel_sys == "d13c" and st.session_state["scale"] == "VPDB-LSVEC":
                st.warning(
                    "IUPAC/IAEA (2017) advised discontinuing LSVEC for δ13C due to atmospheric CO2 absorption drift. "
                    "Use VPDB for modern runs; keep VPDB-LSVEC only when re-evaluating legacy datasets."
                )
            elif sel_sys == "d18o":
                if st.session_state["scale"] == "VPDB":
                    st.caption(
                        ":blue-badge[:material/filter_alt: VPDB scale] "
                        "Certified anchors/controls filter to VPDB carbonate materials (NBS19, IAEA-603, NBS18) "
                        "and stay isolated from VSMOW-SLAP water standards."
                    )
                elif st.session_state["scale"] == "VSMOW-SLAP":
                    st.caption(
                        ":blue-badge[:material/filter_alt: VSMOW-SLAP scale] "
                        "Certified anchors/controls filter to VSMOW-SLAP water materials (VSMOW2, SLAP2, GISP, USGS45–48)."
                    )

        with st.container(border=True):
            st.subheader("B. File layout & raw table preview")
            is_excel = st.session_state["data_name"].lower().endswith((".xlsx", ".xls", ".xlsm"))
            c_f1, c_f2, c_f3, c_f4, c_f5 = st.columns([1.0, 1.0, 1.0, 1.4, 1.3], vertical_alignment="bottom")
            new_hdr = int(
                c_f1.number_input(
                    "Header Row (0-based)",
                    min_value=0,
                    max_value=50,
                    value=int(st.session_state["header_row"]),
                    help=FIELD_HELP["header_row"],
                )
            )
            if new_hdr != st.session_state["header_row"]:
                st.session_state["header_row"] = new_hdr
                if not st.session_state.get("auto_map_locked"):
                    st.session_state["column_map"] = {}
                tab0_changed = True

            if is_excel:
                c_f2.text_input("Delimiter", value="Excel Sheet", disabled=True, help=FIELD_HELP["delimiter"])
                c_f3.text_input("Decimal", value=".", disabled=True, help=FIELD_HELP["decimal"])
            else:
                delim_opts: List[Optional[str]] = [None, ",", ";", "\t"]
                cur_delim = st.session_state.get("delimiter")
                d_idx = delim_opts.index(cur_delim) if cur_delim in delim_opts else 0
                sel_delim = c_f2.selectbox(
                    "Delimiter",
                    options=delim_opts,
                    index=d_idx,
                    format_func=lambda d: "Auto" if d is None else ("Tab" if d == "\t" else d),
                    help=FIELD_HELP["delimiter"],
                )
                if sel_delim != st.session_state.get("delimiter"):
                    st.session_state["delimiter"] = sel_delim
                    if not st.session_state.get("auto_map_locked"):
                        st.session_state["column_map"] = {}
                    tab0_changed = True

                dec_opts = [".", ","]
                cur_dec = st.session_state.get("decimal", ".") if st.session_state.get("decimal") in dec_opts else "."
                new_dec = c_f3.selectbox(
                    "Decimal Separator",
                    options=dec_opts,
                    index=dec_opts.index(cur_dec),
                    help=FIELD_HELP["decimal"],
                )
                if new_dec != st.session_state.get("decimal"):
                    st.session_state["decimal"] = new_dec
                    tab0_changed = True

            preset_opts = ["auto"] + list(VENDOR_PRESETS.keys())
            cur_preset = st.session_state.get("vendor_preset", "auto")
            sel_preset = c_f4.selectbox(
                "Vendor Preset (Hints)",
                options=preset_opts,
                index=preset_opts.index(cur_preset) if cur_preset in preset_opts else 0,
                format_func=lambda p: "Auto-Detect" if p == "auto" else str(VENDOR_PRESETS[p]["label"]),
                help=FIELD_HELP["vendor_preset"],
            )
            if sel_preset != st.session_state.get("vendor_preset"):
                st.session_state["vendor_preset"] = sel_preset
                if not st.session_state.get("auto_map_locked"):
                    st.session_state["column_map"] = {}
                tab0_changed = True

            if c_f5.button(
                "Auto-detect headers & columns",
                icon=":material/auto_awesome:",
                width="stretch",
                help=FIELD_HELP["auto_detect_btn"],
            ):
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

            if raw_read_error:
                st.error(
                    f"Could not read table preview at header_row={st.session_state['header_row']}: {raw_read_error}"
                )

            if not raw_df.empty:
                with st.expander("Preview raw table (first 8 rows)", expanded=False, icon=":material/table_view:"):
                    st.dataframe(
                        raw_df.head(8),
                        width="stretch",
                        hide_index=True,
                        alt="Preview of the first 8 rows in the uploaded sequence file",
                    )

                if st.session_state.get("auto_matched_preset"):
                    st.caption(
                        f"Auto-matched columns using **{st.session_state['auto_matched_preset']}** preset "
                        "(you can adjust any role below)."
                    )

                st.subheader("C. Column mapping & sample peak selection")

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
                        help=FIELD_HELP.get(f"col_{role}"),
                    )
                    if picked is not None:
                        updated_col_map[role] = str(picked)
                if updated_col_map != st.session_state["column_map"]:
                    st.session_state["column_map"] = updated_col_map
                    tab0_changed = True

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
                        st.markdown(f"**Peak / component candidates in `{mapped_peak_col}`:**")
                        st.dataframe(
                            peak_summary,
                            width="stretch",
                            hide_index=True,
                            column_config={
                                "value": st.column_config.TextColumn("Peak value", help=FIELD_HELP["peak_col_value"]),
                                "count": st.column_config.NumberColumn(
                                    "Rows", format="%d", help=FIELD_HELP["peak_col_count"]
                                ),
                                "median_amplitude": st.column_config.NumberColumn(
                                    "Median signal", format="%.1f", help=FIELD_HELP["peak_col_median_amp"]
                                ),
                                "sample_preview": st.column_config.TextColumn(
                                    "Example samples", help=FIELD_HELP["peak_col_samples"]
                                ),
                            },
                            alt=f"Summary of peak and component candidates in column {mapped_peak_col}",
                        )

                    pf_modes = ["default", "values", "none"]
                    cur_pf_mode = (
                        st.session_state["peak_filter_mode"]
                        if st.session_state["peak_filter_mode"] in pf_modes
                        else "default"
                    )
                    sel_pf_raw = st.segmented_control(
                        "Peak filtering mode",
                        options=pf_modes,
                        default=cur_pf_mode,
                        format_func=lambda m: {
                            "default": "System preset",
                            "values": "Specific peak(s)",
                            "none": "No filter (all rows)",
                        }[m],
                        help=FIELD_HELP["peak_filter_mode"],
                    )
                    sel_pf_mode = sel_pf_raw if sel_pf_raw is not None else cur_pf_mode
                    if sel_pf_mode != st.session_state["peak_filter_mode"]:
                        st.session_state["peak_filter_mode"] = sel_pf_mode
                        tab0_changed = True

                    if sel_pf_mode == "values":
                        cand_values = peak_summary["value"].tolist()
                        cur_vals = [v for v in st.session_state.get("peak_filter_values", []) if v in cand_values]
                        if not cur_vals and cand_values:
                            cur_vals = [cand_values[-1] if sel_tech == "gasbench" else cand_values[0]]
                        picked_vals = st.multiselect(
                            f"Target peak(s) in `{mapped_peak_col}`",
                            options=cand_values,
                            default=cur_vals,
                            help=FIELD_HELP["peak_filter_values"],
                        )
                        if mapped_peak_col != st.session_state.get("peak_filter_column") or list(
                            picked_vals
                        ) != st.session_state.get("peak_filter_values"):
                            st.session_state["peak_filter_column"] = mapped_peak_col
                            st.session_state["peak_filter_values"] = list(picked_vals)
                            tab0_changed = True
                else:
                    if st.session_state.get("peak_filter_mode") != "none":
                        st.session_state["peak_filter_mode"] = "none"
                        st.session_state["peak_filter_column"] = None
                        st.session_state["peak_filter_values"] = []
                        tab0_changed = True
                    st.caption("No Peak / Component column mapped — treating each row as one injection.")

        with st.container(border=True):
            st.subheader("D. In-house working standards & LabProfile (.toml)")
            st.caption(
                "Add laboratory working standards here (built-in IAEA/USGS/NIST standards are already available "
                "automatically). Enter **u_true at 1σ (k = 1)** and **%Element on a 0–100 wt% scale**."
            )
            edited_stds_df = st.data_editor(
                st.session_state["custom_standards_df"],
                width="stretch",
                num_rows="dynamic",
                hide_index=True,
                column_config={
                    "name": st.column_config.TextColumn("Material", required=True, help=FIELD_HELP["rm_name"]),
                    "d_true": st.column_config.NumberColumn("d_true (‰)", format="%.4f", help=FIELD_HELP["rm_d_true"]),
                    "u_true": st.column_config.NumberColumn(
                        "u_true (1σ, ‰)", min_value=0.0, format="%.4f", help=FIELD_HELP["rm_u_true"]
                    ),
                    "scale": st.column_config.TextColumn("Scale", help=FIELD_HELP["rm_scale"]),
                    "aliases": st.column_config.TextColumn("Aliases (comma-separated)", help=FIELD_HELP["rm_aliases"]),
                    "mass_fraction": st.column_config.NumberColumn(
                        "%Element (0–100)", min_value=0.0, format="%.3f", help=FIELD_HELP["rm_mass_fraction"]
                    ),
                    "u_mass_fraction": st.column_config.NumberColumn(
                        "u(%Element) (1σ)", min_value=0.0, format="%.3f", help=FIELD_HELP["rm_u_mass_fraction"]
                    ),
                },
                alt="Editable table of in-house working reference materials and aliases",
                key="custom_stds_editor",
            )
            pending_stds_changes = not edited_stds_df.equals(st.session_state["custom_standards_df"])
            if st.button(
                "Save working standards",
                icon=":material/save:",
                type="primary" if pending_stds_changes else "secondary",
                disabled=not pending_stds_changes,
            ):
                st.session_state["custom_standards_df"] = edited_stds_df.copy()
                st.session_state["_pending_toast"] = "Saved working standards."
                st.rerun()

            c_p1, c_p2, c_p3 = st.columns([1.4, 1.0, 1.2], vertical_alignment="bottom")
            st.session_state["profile_lab_name"] = c_p1.text_input(
                "Lab Name (for LabProfile export)",
                value=st.session_state["profile_lab_name"],
                help=FIELD_HELP["profile_lab_name"],
            )
            default_mp = (
                st.session_state["profile_method_precision"]
                if st.session_state["profile_method_precision"] is not None
                else (SYSTEM_CONFIGS[sel_sys].method_precision if sel_sys in SYSTEM_CONFIGS else 0.15)
            )
            mp_input = float(
                c_p2.number_input(
                    "Method Precision 1σ (‰)",
                    min_value=0.0,
                    value=float(default_mp),
                    format="%.3f",
                    help=FIELD_HELP["profile_method_precision"],
                )
            )
            if mp_input != st.session_state.get("profile_method_precision"):
                st.session_state["profile_method_precision"] = mp_input
                tab0_changed = True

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
                icon=":material/download:",
                width="stretch",
                help=FIELD_HELP["download_lab_profile"],
            )

        _render_step_nav(0)

        if tab0_changed:
            st.rerun()


def _blocked_batch_error_message() -> str:
    return (
        f"Cannot load sequence into analytical pipeline yet: {batch_load_error}. "
        "Open **0. Method & Import** to verify Header Row, Delimiter, and Column Mapping (`Sample Name` and `Raw δ`)."
    )


# === TAB 1: TRIAGE & EXCLUSIONS ===
if tab_triage.open:
    with tab_triage:
        if batch is None:
            st.error(_blocked_batch_error_message())
        else:
            n_total = len(batch.replicates)
            n_excl = int(batch.replicates["excluded"].sum())
            n_alerts = len(precal_alerts)
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Total injections", n_total, border=True, height="stretch", help=FIELD_HELP["kpi_total_inj"])
            m2.metric("Included", n_total - n_excl, border=True, height="stretch", help=FIELD_HELP["kpi_included_inj"])
            m3.metric("Excluded", n_excl, border=True, height="stretch", help=FIELD_HELP["kpi_excluded_inj"])
            m4.metric("Active alerts", n_alerts, border=True, height="stretch", help=FIELD_HELP["kpi_active_alerts"])

            with st.container(border=True):
                if precal_alerts.empty:
                    st.success(
                        "0 active diagnostic alerts on the currently included injections.",
                        icon=":material/check_circle:",
                    )
                else:
                    st.warning(f"{len(precal_alerts)} diagnostic alert(s) detected:", icon=":material/warning:")
                    st.dataframe(
                        precal_alerts,
                        width="stretch",
                        hide_index=True,
                        column_config={
                            "row": st.column_config.NumberColumn("Row", format="%d"),
                            "sample_name": st.column_config.TextColumn("Sample", pinned=True),
                            "reason": st.column_config.TextColumn("Diagnostic reason"),
                        },
                        alt="Pre-calibration diagnostic alerts for included injections",
                    )

                st.plotly_chart(
                    build_amplitude_triage_figure(batch),
                    width="stretch",
                    theme="streamlit",
                    alt="Signal intensity across injection sequence rows showing included vs excluded runs and 0.5x/2.0x median thresholds",
                )
                st.caption(
                    "Guide lines mark the run median (solid) and 0.5× / 2.0× thresholds (dotted) to help spot partial "
                    "injections, empty capsules, or double drops."
                )

            with st.container(border=True):
                st.subheader("Quick exclusions")
                c_q1, c_q2, c_q3, c_q4 = st.columns([1.2, 1.5, 1.5, 1.2], vertical_alignment="bottom")
                first_k_val = c_q1.number_input(
                    "First-k injections/vial",
                    min_value=1,
                    max_value=10,
                    value=1,
                    step=1,
                    help=FIELD_HELP["first_k_input"],
                )
                if c_q2.button(
                    "Exclude first-k per block",
                    icon=":material/filter_list_off:",
                    width="stretch",
                    help=FIELD_HELP["btn_exclude_first_k"],
                ):
                    st.session_state["exclude_first_k"] = int(first_k_val)
                    st.session_state["_pending_toast"] = f"Excluded first {int(first_k_val)} injection(s) per block."
                    st.rerun()
                if c_q3.button(
                    "Exclude alerted rows",
                    icon=":material/warning:",
                    width="stretch",
                    disabled=precal_alerts.empty,
                    help=FIELD_HELP["btn_exclude_alerted"],
                ):
                    alert_rows = [int(r) for r in precal_alerts["row"].dropna().tolist() if int(r) > 0]
                    st.session_state["excluded_rows"] = sorted(set(st.session_state["excluded_rows"]) | set(alert_rows))
                    st.session_state["_pending_toast"] = f"Excluded {len(alert_rows)} alerted row(s)."
                    st.rerun()
                if c_q4.button(
                    "Reset exclusions",
                    icon=":material/restart_alt:",
                    width="stretch",
                    help=FIELD_HELP["btn_reset_exclusions"],
                ):
                    st.session_state["excluded_rows"] = []
                    st.session_state["exclude_first_k"] = None
                    st.session_state["_pending_toast"] = "Cleared all exclusions."
                    st.rerun()

            with st.container(border=True):
                st.subheader("Injection table (toggle exclusions)")
                area_pref_col = batch.find_preferred_area_column(batch.replicates)
                display_cols = [
                    c
                    for c in [
                        "excluded",
                        "row",
                        "sample_name",
                        batch.config.target_column,
                        batch.config.amplitude_column,
                        area_pref_col,
                        "amount",
                    ]
                    if c and c in batch.replicates.columns
                ]
                display_cols = list(dict.fromkeys(display_cols))
                triage_col_cfg: Dict[str, Any] = {
                    "excluded": st.column_config.CheckboxColumn("Exclude", help=FIELD_HELP["triage_excluded"]),
                    "row": st.column_config.NumberColumn("Row", format="%d", help=FIELD_HELP["triage_row"]),
                    "sample_name": st.column_config.TextColumn("Sample", pinned=True, help=FIELD_HELP["triage_sample"]),
                    batch.config.target_column: st.column_config.NumberColumn(
                        f"Raw {batch.config.target_column} (‰)",
                        format="%.3f",
                        help=FIELD_HELP["triage_raw_delta"],
                    ),
                }
                if batch.config.amplitude_column:
                    triage_col_cfg[batch.config.amplitude_column] = st.column_config.NumberColumn(
                        "Signal", format="%.1f", help=FIELD_HELP["triage_signal"]
                    )
                if area_pref_col:
                    triage_col_cfg[area_pref_col] = st.column_config.NumberColumn(
                        "Peak area", format="%.2f", help=FIELD_HELP["triage_area"]
                    )
                if "amount" in display_cols:
                    triage_col_cfg["amount"] = st.column_config.NumberColumn(
                        "Amount", format="%.3f", help=FIELD_HELP["triage_amount"]
                    )

                triage_view_df = batch.replicates[display_cols].copy()
                triage_view_df.attrs = {}
                edited_df = st.data_editor(
                    triage_view_df,
                    width="stretch",
                    hide_index=True,
                    disabled=[c for c in display_cols if c != "excluded"],
                    column_config=triage_col_cfg,
                    alt="Injection sequence table with checkboxes to exclude individual runs",
                    key="triage_editor",
                )
                if "row" in edited_df.columns:
                    checked_rows = sorted(
                        edited_df.loc[edited_df["excluded"].astype(bool), "row"].dropna().astype(int).tolist()
                    )
                    if checked_rows != sorted(st.session_state["excluded_rows"]):
                        st.warning(
                            "You have unsaved exclusion checkbox edits. Click **Apply table checkbox changes** below "
                            "to update the pipeline.",
                            icon=":material/pending_actions:",
                        )
                        if st.button("Apply table checkbox changes", icon=":material/check:", type="primary"):
                            st.session_state["excluded_rows"] = checked_rows
                            st.session_state["exclude_first_k"] = None
                            st.session_state["_pending_toast"] = "Updated excluded rows from table."
                            st.rerun()

            _render_step_nav(1)

# === TAB 2: PRE-CALIBRATION CORRECTIONS ===
if tab_corr.open:
    with tab_corr:
        if batch is None:
            st.error(_blocked_batch_error_message())
        else:
            # Build a pre-calibration snapshot batch only when Tab 2 is active so cues/plots see exact sequential stages
            stage_batch = load_batch_from_bytes(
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
                stage_batch.profile = active_profile
            _apply_exclusions_to_batch(stage_batch)

            tab2_changed = False
            typical_list = ", ".join(CFIRMS_TECHNIQUES[cur_tech]["typical_cues"])
            with st.container(horizontal=True, vertical_alignment="center"):
                st.badge(
                    str(CFIRMS_TECHNIQUES[cur_tech]["label"]),
                    icon=":material/biotech:",
                    color="blue",
                )
                st.caption(f"Typical stages: `{typical_list}` · Canonical order: `Memory → Blank → Linearity → Drift`.")

            precal_guardrails = check_workflow_guardrails(
                strategy=st.session_state["strategy"],
                anchors=eff_anchors,
                controls=eff_controls,
                exclude_first_k=st.session_state.get("exclude_first_k"),
                memory_enabled=bool(st.session_state["memory_enabled"]),
            )["precal"]
            for warn_msg in precal_guardrails:
                st.warning(warn_msg, icon=":material/warning:")

            # 0b. Memory
            mem_cue = evaluate_memory_cue(stage_batch, max_injections=int(st.session_state["memory_max_inj"]))
            mem_status = "Active" if st.session_state["memory_enabled"] else "Off"
            with st.expander(
                f"Stage 0b — Memory (carryover) correction · {mem_status}{_cue_suffix(mem_cue)}",
                expanded=st.session_state["memory_enabled"],
                icon=":material/history:",
            ):
                _render_cue(mem_cue)
                mem_on = st.toggle(
                    "Enable memory correction",
                    value=bool(st.session_state["memory_enabled"]),
                    help=FIELD_HELP["memory_enable"],
                )
                if mem_on != bool(st.session_state["memory_enabled"]):
                    st.session_state["memory_enabled"] = mem_on
                    tab2_changed = True
                c_m1, c_m2 = st.columns(2)
                new_max_inj = int(
                    c_m1.number_input(
                        "Max carryover injections",
                        min_value=1,
                        max_value=6,
                        value=int(st.session_state["memory_max_inj"]),
                        help=FIELD_HELP["memory_max_inj"],
                    )
                )
                new_coeffs_txt = c_m2.text_input(
                    "Manual coefficients (optional, comma-separated, e.g. 0.05, 0.02)",
                    value=st.session_state["memory_coeffs_text"],
                    help=FIELD_HELP["memory_coeffs_text"],
                )
                if new_max_inj != int(st.session_state["memory_max_inj"]):
                    st.session_state["memory_max_inj"] = new_max_inj
                    tab2_changed = True
                if new_coeffs_txt != st.session_state["memory_coeffs_text"]:
                    st.session_state["memory_coeffs_text"] = new_coeffs_txt
                    tab2_changed = True

            if mem_coeff_error:
                st.error(mem_coeff_error)
            if st.session_state["memory_enabled"]:
                try:
                    stage_batch.apply_memory_correction(
                        coefficients=mem_coeffs, max_injections=int(st.session_state["memory_max_inj"])
                    )
                except Exception as exc:
                    st.error(f"Memory correction failed: {exc}")

            # 1. Blank
            default_blk_id = (
                st.session_state["blank_identifier"]
                or (active_profile.get_blank_identifier(stage_batch.config) if active_profile else "")
                or ""
            )
            if not default_blk_id:
                for cand in all_sample_names:
                    if "blank" in cand.lower() or "bco" in cand.lower():
                        default_blk_id = cand
                        break
            blk_cue = (
                evaluate_blank_cue(stage_batch, default_blk_id)
                if st.session_state["blank_mode"] != "indirect"
                else {"status": "unavailable"}
            )
            blk_status = (
                f"Active ({st.session_state['blank_mode'].title()})"
                if st.session_state["blank_mode"] != "none"
                else "Off"
            )
            with st.expander(
                f"Stage 1 — Blank correction · {blk_status}{_cue_suffix(blk_cue)}",
                expanded=st.session_state["blank_mode"] != "none",
                icon=":material/cleaning_services:",
            ):
                blank_modes = ["none", "direct", "indirect"]
                blank_raw = st.segmented_control(
                    "Blank correction mode",
                    options=blank_modes,
                    default=st.session_state["blank_mode"],
                    format_func=lambda m: {
                        "none": "Off",
                        "direct": "Direct (empty capsule)",
                        "indirect": "Indirect (varying-mass)",
                    }[m],
                    help=FIELD_HELP["blank_mode"],
                )
                blank_mode = blank_raw if blank_raw is not None else st.session_state["blank_mode"]
                if blank_mode != st.session_state["blank_mode"]:
                    st.session_state["blank_mode"] = blank_mode
                    tab2_changed = True
                st.caption(BLANK_MODE_DESCRIPTIONS[blank_mode])

                if blank_mode == "indirect":
                    ind_stds = st.multiselect(
                        "Varying-mass standards (≥ 2 distinct standards)",
                        options=standard_options,
                        default=[s for s in st.session_state["indirect_blank_stds"] if s in standard_options],
                        help=FIELD_HELP["indirect_blank_stds"],
                    )
                    if list(ind_stds) != list(st.session_state["indirect_blank_stds"]):
                        st.session_state["indirect_blank_stds"] = list(ind_stds)
                        tab2_changed = True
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
                        help=FIELD_HELP["blank_identifier"],
                    )
                    if sel_blk == "Custom...":
                        blk_id_input = st.text_input(
                            "Custom Blank Identifier / Substring",
                            value="",
                            help=FIELD_HELP["blank_identifier"],
                        ).strip()
                    else:
                        blk_id_input = sel_blk or ""
                    if blk_id_input != st.session_state["blank_identifier"]:
                        st.session_state["blank_identifier"] = blk_id_input
                        tab2_changed = True
                    _render_cue(
                        blk_cue if blk_id_input == default_blk_id else evaluate_blank_cue(stage_batch, blk_id_input)
                    )

            if st.session_state["blank_mode"] == "direct" and st.session_state["blank_identifier"].strip():
                try:
                    stage_batch.apply_blank_correction(blank_identifier=st.session_state["blank_identifier"].strip())
                except Exception as exc:
                    st.error(f"Direct blank correction failed: {exc}")
            elif st.session_state["blank_mode"] == "indirect" and st.session_state["indirect_blank_stds"]:
                try:
                    stage_batch.apply_indirect_blank_correction(standards=st.session_state["indirect_blank_stds"])
                except Exception as exc:
                    st.error(f"Indirect blank correction failed: {exc}")

            # 2. Linearity
            cur_lin_sub = (
                st.session_state["linearity_substance"]
                if st.session_state["linearity_substance"] in ([""] + standard_options)
                else ""
            )
            lin_cue = (
                evaluate_linearity_cue(stage_batch, cur_lin_sub or None)
                if st.session_state["linearity_mode"] == "inferred"
                else {"status": "unavailable"}
            )
            lin_status = "Active" if st.session_state["linearity_enabled"] else "Off"
            with st.expander(
                f"Stage 2 — Signal intensity linearity correction · {lin_status}{_cue_suffix(lin_cue)}",
                expanded=st.session_state["linearity_enabled"],
                icon=":material/linear_scale:",
            ):
                lin_raw = st.segmented_control(
                    "Linearity slope source",
                    options=["inferred", "manual"],
                    default="inferred" if st.session_state["linearity_mode"] == "inferred" else "manual",
                    format_func=lambda m: "Inferred from run" if m == "inferred" else "Manual / transferred",
                    help=FIELD_HELP["linearity_mode"],
                )
                lin_mode = lin_raw if lin_raw is not None else st.session_state["linearity_mode"]
                if lin_mode != st.session_state["linearity_mode"]:
                    st.session_state["linearity_mode"] = lin_mode
                    tab2_changed = True

                if lin_mode == "inferred":
                    lin_sub_opts = [""] + standard_options
                    cur_sub = (
                        st.session_state["linearity_substance"]
                        if st.session_state["linearity_substance"] in lin_sub_opts
                        else ""
                    )
                    lin_sub = st.selectbox(
                        "Reference Substance (varying areas)",
                        options=lin_sub_opts,
                        index=lin_sub_opts.index(cur_sub),
                        help=FIELD_HELP["linearity_substance"],
                    )
                    lin_sub_str = lin_sub or ""
                    if lin_sub_str != st.session_state["linearity_substance"]:
                        st.session_state["linearity_substance"] = lin_sub_str
                        tab2_changed = True
                    _render_cue(
                        lin_cue if lin_sub_str == cur_sub else evaluate_linearity_cue(stage_batch, lin_sub_str or None)
                    )
                    if lin_sub_str:
                        st.plotly_chart(
                            build_linearity_figure(stage_batch, substance_name=lin_sub_str),
                            width="stretch",
                            theme="streamlit",
                            alt=f"Pre-linearity delta vs peak area plot for {lin_sub_str} showing ordinary least-squares slope",
                        )
                else:
                    c_l1, c_l2 = st.columns(2)
                    new_l_slope = float(
                        c_l1.number_input(
                            "Transferred Slope (‰ / area unit)",
                            value=float(st.session_state["linearity_slope"]),
                            format="%.6f",
                            help=FIELD_HELP["linearity_slope"],
                        )
                    )
                    new_l_se = float(
                        c_l2.number_input(
                            "Slope Std Error (1σ)",
                            min_value=0.0,
                            value=float(st.session_state["linearity_slope_se"]),
                            format="%.6f",
                            help=FIELD_HELP["linearity_slope_se"],
                        )
                    )
                    if new_l_slope != float(st.session_state["linearity_slope"]) or new_l_se != float(
                        st.session_state["linearity_slope_se"]
                    ):
                        st.session_state["linearity_slope"] = new_l_slope
                        st.session_state["linearity_slope_se"] = new_l_se
                        tab2_changed = True

                lin_on = st.toggle(
                    "Enable linearity correction",
                    value=bool(st.session_state["linearity_enabled"]),
                    help=FIELD_HELP["linearity_enable"],
                )
                if lin_on != bool(st.session_state["linearity_enabled"]):
                    st.session_state["linearity_enabled"] = lin_on
                    tab2_changed = True

            if st.session_state["linearity_enabled"]:
                try:
                    if st.session_state["linearity_mode"] == "manual":
                        stage_batch.apply_linearity_correction(
                            slope=float(st.session_state["linearity_slope"]),
                            slope_std_err=float(st.session_state["linearity_slope_se"]),
                            area_ref=st.session_state.get("linearity_area_ref"),
                        )
                    elif st.session_state["linearity_substance"]:
                        stage_batch.apply_linearity_correction(
                            substance_name=st.session_state["linearity_substance"],
                            area_ref=st.session_state.get("linearity_area_ref"),
                        )
                except Exception as exc:
                    st.error(f"Linearity correction failed: {exc}")

            # 3. Drift
            mon_opts = [""] + standard_options
            cur_mon = st.session_state["drift_monitor"] if st.session_state["drift_monitor"] in mon_opts else ""
            drf_cue = evaluate_drift_cue(stage_batch, cur_mon or None)
            drf_status = (
                f"Active ({st.session_state['drift_method'].title()})" if st.session_state["drift_enabled"] else "Off"
            )
            with st.expander(
                f"Stage 3 — Temporal sequence drift correction · {drf_status}{_cue_suffix(drf_cue)}",
                expanded=st.session_state["drift_enabled"],
                icon=":material/trending_up:",
            ):
                c_d1, c_d2 = st.columns(2)
                sel_mon = (
                    c_d1.selectbox(
                        "Drift Monitor Standard",
                        options=mon_opts,
                        index=mon_opts.index(cur_mon),
                        help=FIELD_HELP["drift_monitor"],
                    )
                    or ""
                )
                if sel_mon != st.session_state["drift_monitor"]:
                    st.session_state["drift_monitor"] = sel_mon
                    tab2_changed = True
                drift_methods = ["linear", "bracketing", "quadratic"]
                sel_dmethod_raw = c_d2.selectbox(
                    "Drift Model",
                    options=drift_methods,
                    index=drift_methods.index(st.session_state["drift_method"]),
                    help=FIELD_HELP["drift_method"],
                )
                sel_dmethod = sel_dmethod_raw or st.session_state["drift_method"]
                if sel_dmethod != st.session_state["drift_method"]:
                    st.session_state["drift_method"] = sel_dmethod
                    tab2_changed = True
                st.caption(DRIFT_MODEL_DESCRIPTIONS[sel_dmethod])
                _render_cue(drf_cue if sel_mon == cur_mon else evaluate_drift_cue(stage_batch, sel_mon or None))
                if sel_mon:
                    st.plotly_chart(
                        build_drift_figure(stage_batch, monitor_name=sel_mon, method=sel_dmethod),
                        width="stretch",
                        theme="streamlit",
                        alt=f"Temporal sequence drift plot using monitor {sel_mon} and {sel_dmethod} regression fit",
                    )

                drf_on = st.toggle(
                    "Enable drift correction",
                    value=bool(st.session_state["drift_enabled"]),
                    help=FIELD_HELP["drift_enable"],
                )
                if drf_on != bool(st.session_state["drift_enabled"]):
                    st.session_state["drift_enabled"] = drf_on
                    tab2_changed = True

            _render_step_nav(2)

            if tab2_changed:
                st.rerun()

# === TAB 3: CALIBRATION & QA/QC ===
if tab_cal.open:
    with tab_cal:
        if batch is None:
            st.error(_blocked_batch_error_message())
        else:
            tab3_changed = False
            with st.container(border=True):
                st.subheader("Calibration setup & standards")
                c_s1, c_s2, c_s3 = st.columns(3)
                sel_anchors = c_s1.multiselect(
                    "Calibration Anchors",
                    options=standard_options,
                    default=[a for a in st.session_state["anchors"] if a in standard_options],
                    help=FIELD_HELP["anchors"],
                )
                if list(sel_anchors) != list(st.session_state["anchors"]):
                    st.session_state["anchors"] = list(sel_anchors)
                    tab3_changed = True

                sel_controls = c_s2.multiselect(
                    "QC Controls (Trueness)",
                    options=standard_options,
                    default=[c for c in st.session_state["controls"] if c in standard_options],
                    help=FIELD_HELP["controls"],
                )
                if list(sel_controls) != list(st.session_state["controls"]):
                    st.session_state["controls"] = list(sel_controls)
                    tab3_changed = True

                default_drf_mons = [m for m in st.session_state["drift_monitors"] if m in standard_options]
                if st.session_state["drift_monitor"] and st.session_state["drift_monitor"] in standard_options:
                    if st.session_state["drift_monitor"] not in default_drf_mons:
                        default_drf_mons = [st.session_state["drift_monitor"]] + default_drf_mons
                sel_drift_mons = c_s3.multiselect(
                    "Drift Monitors",
                    options=standard_options,
                    default=default_drf_mons,
                    help=FIELD_HELP["drift_monitors"],
                )
                if list(sel_drift_mons) != list(st.session_state["drift_monitors"]):
                    st.session_state["drift_monitors"] = list(sel_drift_mons)
                    tab3_changed = True

                rm_scale = batch.config.scale.strip() if batch.config.scale else None
                with st.popover(
                    "Browse built-in standards for this scale",
                    icon=":material/search:",
                    help="Inspect certified international IAEA/USGS/NIST standards compatible with the active isotope and scale.",
                ):
                    scale_cat_df = _cached_builtin_standards_df(
                        target_column=batch.config.target_column,
                        scale=rm_scale,
                    )
                    if scale_cat_df.empty:
                        st.caption("No built-in international standards match this custom isotope/scale.")
                    else:
                        st.dataframe(
                            scale_cat_df,
                            width="stretch",
                            hide_index=True,
                            column_config={
                                "d_true (‰)": st.column_config.NumberColumn("d_true (‰)", format="%.3f"),
                                "u_true (1σ, ‰)": st.column_config.NumberColumn("u_true (1σ, ‰)", format="%.3f"),
                                "%Element": st.column_config.NumberColumn("%Element (wt%)", format="%.2f"),
                            },
                            alt="Built-in certified international reference materials compatible with the active isotope and scale",
                        )

                if selected_rms:
                    rm_title = (
                        f"Reference material values ({len(missing_rms)} unrecognized — fill below)"
                        if missing_rms
                        else "Reference material values (inspect or override certified δ / u)"
                    )
                    with st.expander(rm_title, expanded=bool(missing_rms), icon=":material/library_books:"):
                        if missing_rms:
                            st.warning(
                                f"Unrecognized material(s): {', '.join(missing_rms)}. "
                                "Fill in `d_true` and `u_true` (1σ), or map `alias_of` to an existing RM, then click **Apply reference material values**."
                            )
                        else:
                            st.caption(
                                "Inspect active Reference Material values or override any certified δ / 1σ uncertainty for this batch "
                                "(edits also sync to LabProfile export in Tab 0)."
                            )
                        edited_rm_df = st.data_editor(
                            rm_editor_df,
                            width="stretch",
                            hide_index=True,
                            disabled=["name", "status"],
                            column_config={
                                "name": st.column_config.TextColumn(
                                    "Material", pinned=True, help=FIELD_HELP["rm_name"]
                                ),
                                "status": st.column_config.TextColumn("Source", help=FIELD_HELP["rm_status"]),
                                "alias_of": st.column_config.SelectboxColumn(
                                    "Alias of existing RM",
                                    options=compat_names,
                                    help=FIELD_HELP["rm_alias_of"],
                                ),
                                "d_true": st.column_config.NumberColumn(
                                    "d_true (‰)", format="%.4f", help=FIELD_HELP["rm_d_true"]
                                ),
                                "u_true": st.column_config.NumberColumn(
                                    "u_true (1σ, ‰)", min_value=0.0, format="%.4f", help=FIELD_HELP["rm_u_true"]
                                ),
                                "scale": st.column_config.TextColumn("Scale", help=FIELD_HELP["rm_scale"]),
                                "mass_fraction": st.column_config.NumberColumn(
                                    "%Element (0–100)",
                                    min_value=0.0,
                                    format="%.3f",
                                    help=FIELD_HELP["rm_mass_fraction"],
                                ),
                                "u_mass_fraction": st.column_config.NumberColumn(
                                    "u(%Element) (1σ)",
                                    min_value=0.0,
                                    format="%.3f",
                                    help=FIELD_HELP["rm_u_mass_fraction"],
                                ),
                            },
                            alt="Certified and custom reference material values and aliases for selected anchors, controls, and monitors",
                            key="tab3_rm_editor",
                        )
                        if st.button(
                            "Apply reference material values",
                            icon=":material/check:",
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
                            st.session_state["_pending_toast"] = "Applied reference material values."
                            st.rerun()

                c_opt1, c_opt2, c_opt3 = st.columns(3, vertical_alignment="bottom")
                strat_names = list(STRATEGY_REGISTRY.keys())
                sel_strat_raw = c_opt1.selectbox(
                    "Calibration Strategy",
                    options=strat_names,
                    index=strat_names.index(st.session_state["strategy"]),
                    help=FIELD_HELP["strategy"],
                )
                sel_strat = sel_strat_raw or st.session_state["strategy"]
                if sel_strat != st.session_state["strategy"]:
                    st.session_state["strategy"] = sel_strat
                    tab3_changed = True

                new_ump = c_opt2.toggle(
                    "Use method precision floor only",
                    value=bool(st.session_state["use_method_precision"]),
                    help=FIELD_HELP["use_method_precision"],
                )
                if new_ump != bool(st.session_state["use_method_precision"]):
                    st.session_state["use_method_precision"] = new_ump
                    tab3_changed = True

                has_amount = bool("amount" in batch.replicates.columns and batch.replicates["amount"].notna().any())
                new_elem = c_opt3.toggle(
                    f"Calibrate elemental %{batch.config.element_symbol}",
                    value=bool(st.session_state["elemental_enabled"]) and has_amount,
                    disabled=not has_amount,
                    help=FIELD_HELP["elemental_enabled"],
                )
                if new_elem != bool(st.session_state["elemental_enabled"]):
                    st.session_state["elemental_enabled"] = new_elem
                    tab3_changed = True

                st.caption(STRATEGY_DESCRIPTIONS.get(sel_strat, ""))
                cal_guardrails = check_workflow_guardrails(
                    strategy=sel_strat,
                    anchors=sel_anchors,
                    controls=sel_controls,
                    exclude_first_k=st.session_state.get("exclude_first_k"),
                    memory_enabled=bool(st.session_state["memory_enabled"]),
                )["calibration"]
                for warn_msg in cal_guardrails:
                    st.warning(warn_msg, icon=":material/warning:")

                meta_file = st.file_uploader(
                    "Optional Sample Metadata (.csv)",
                    type=["csv"],
                    key="meta_csv",
                    help=FIELD_HELP["meta_csv"],
                )
                if meta_file is not None:
                    new_m_bytes = meta_file.getvalue()
                    if new_m_bytes != st.session_state.get("meta_bytes") or meta_file.name != st.session_state.get(
                        "meta_name"
                    ):
                        st.session_state["meta_bytes"] = new_m_bytes
                        st.session_state["meta_name"] = meta_file.name
                        tab3_changed = True
                if st.session_state.get("meta_bytes") is not None:
                    with st.container(horizontal=True, vertical_alignment="center"):
                        st.caption(f"Attached metadata CSV: `{st.session_state.get('meta_name', '')}`")
                        if st.button("Clear metadata", key="clear_meta_csv"):
                            st.session_state["meta_bytes"] = None
                            st.session_state["meta_name"] = ""
                            st.rerun()

            if tab3_changed:
                st.rerun()

            if meta_error:
                st.error(meta_error)
            if missing_rms:
                st.info(
                    f"Complete the unrecognized Reference Material(s) ({', '.join(missing_rms)}) above and click "
                    "**Apply Reference Material Values** to run calibration and QA/QC."
                )
            elif calibration_error:
                st.error(f"Calibration failed: {calibration_error}")

            if processed_ok and batch.strategy is not None:
                with st.container(border=True):
                    st.plotly_chart(
                        build_calibration_figure(batch),
                        width="stretch",
                        theme="streamlit",
                        alt=f"Scale calibration curve comparing measured {batch.config.target_column} against certified {batch.config.scale or 'scale'} anchor values",
                    )
                    k1, k2, k3 = st.columns(3)
                    k1.metric(
                        "Calibration slope",
                        f"{batch.strategy.slope:.5f}",
                        border=True,
                        height="stretch",
                        help=FIELD_HELP["kpi_slope"],
                    )
                    k2.metric(
                        "Calibration intercept",
                        f"{batch.strategy.intercept:.4f}",
                        border=True,
                        height="stretch",
                        help=FIELD_HELP["kpi_intercept"],
                    )
                    k3.metric(
                        "R²",
                        f"{batch.strategy.r_squared:.5f}",
                        border=True,
                        height="stretch",
                        help=FIELD_HELP["kpi_r2"],
                    )

                    if hasattr(batch.strategy, "lack_of_fit_pvalue") and len(batch.anchors) >= 3:
                        s_yx = float(getattr(batch.strategy, "residual_std_err", 0.0))
                        red_chi2 = float(getattr(batch.strategy, "reduced_chi_squared", 0.0))
                        p_lof = float(getattr(batch.strategy, "lack_of_fit_pvalue", 1.0))
                        st.caption(
                            f"Multi-anchor goodness-of-fit: s_y/x = {s_yx:.4f} ‰, reduced χ² = {red_chi2:.3f}, p = {p_lof:.4g}"
                        )

                with st.container(border=True):
                    qaqc_df = batch.get_qaqc(round_decimals=3)
                    st.subheader("Control standards (QA/QC trueness)")
                    if qaqc_df.empty:
                        st.caption("No QC control standards selected.")
                    else:
                        qaqc_disp = qaqc_df.reset_index()
                        if "Within_Unc" in qaqc_disp.columns:
                            n_pass = int(qaqc_disp["Within_Unc"].astype(bool).sum())
                            n_tot = len(qaqc_disp)
                            st.badge(
                                f"{n_pass}/{n_tot} control(s) passed (|En| ≤ 1.0)",
                                icon=":material/verified:" if n_pass == n_tot else ":material/warning:",
                                color="green" if n_pass == n_tot else "orange",
                            )
                            qaqc_disp.insert(
                                1,
                                "Status",
                                qaqc_disp["Within_Unc"].map(lambda v: "Pass" if bool(v) else "Fail"),
                            )
                        idx_col = str(qaqc_disp.columns[0])
                        target_col = batch.config.target_column
                        qaqc_col_cfg: Dict[str, Any] = {
                            idx_col: st.column_config.TextColumn("Control", pinned=True),
                            "Status": st.column_config.TextColumn("Status", help=FIELD_HELP["qaqc_status"]),
                            "Within_Unc": None,
                            "True_Value": st.column_config.NumberColumn(
                                "Certified (‰)", format="%.3f", help=FIELD_HELP["qaqc_true"]
                            ),
                            "u_True": st.column_config.NumberColumn(
                                "u_cert (1σ, ‰)", format="%.3f", help=FIELD_HELP["qaqc_u_cert"]
                            ),
                            f"corrected_{target_col}": st.column_config.NumberColumn(
                                "Measured (‰)", format="%.3f", help=FIELD_HELP["qaqc_measured"]
                            ),
                            "combined_uncertainty": st.column_config.NumberColumn(
                                "u_c (1σ, ‰)", format="%.3f", help=FIELD_HELP["qaqc_uc"]
                            ),
                            "Bias": st.column_config.NumberColumn(
                                "Bias (‰)", format="%.3f", help=FIELD_HELP["qaqc_bias"]
                            ),
                            "En_Score": st.column_config.NumberColumn(
                                "|E_n|", format="%.3f", help=FIELD_HELP["qaqc_en"]
                            ),
                        }
                        try:
                            st.dataframe(
                                _style_qaqc_table(qaqc_disp),
                                width="stretch",
                                hide_index=True,
                                column_config=qaqc_col_cfg,
                                alt="Quality control standard trueness evaluation with Pass/Fail status and En scores",
                            )
                        except Exception:
                            st.dataframe(
                                qaqc_disp,
                                width="stretch",
                                hide_index=True,
                                column_config=qaqc_col_cfg,
                                alt="Quality control standard trueness evaluation with Pass/Fail status and En scores",
                            )

                    if not batch.alerts.empty:
                        st.warning("Post-calibration diagnostic alerts:", icon=":material/warning:")
                        st.dataframe(
                            batch.alerts,
                            width="stretch",
                            hide_index=True,
                            column_config={
                                "row": st.column_config.NumberColumn("Row", format="%d"),
                                "sample_name": st.column_config.TextColumn("Sample", pinned=True),
                                "reason": st.column_config.TextColumn("Diagnostic reason"),
                            },
                            alt="Post-calibration diagnostic alerts after scale normalization",
                        )

            _render_step_nav(3)

# === TAB 4: RESULTS & UNCERTAINTY ===
if tab_res.open:
    with tab_res:
        if batch is None:
            st.error(_blocked_batch_error_message())
        elif not processed_ok:
            st.info("Select calibration anchors in Tab 3 to compute final results and uncertainty budgets.")
            _render_step_nav(4)
        else:
            rep_raw = batch.get_report(round_decimals=None)
            u1, u2, u3 = st.columns(3)
            u1.metric("Reported groups", len(rep_raw), border=True, height="stretch", help=FIELD_HELP["kpi_groups"])
            med_uc = (
                float(rep_raw["combined_uncertainty"].dropna().median())
                if "combined_uncertainty" in rep_raw.columns and rep_raw["combined_uncertainty"].notna().any()
                else np.nan
            )
            u2.metric(
                "Median u_c (k=1)",
                f"{med_uc:.3f} ‰" if pd.notna(med_uc) else "—",
                border=True,
                height="stretch",
                help=FIELD_HELP["kpi_med_uc"],
            )
            med_u_exp = (
                float(rep_raw["expanded_uncertainty"].dropna().median())
                if "expanded_uncertainty" in rep_raw.columns and rep_raw["expanded_uncertainty"].notna().any()
                else np.nan
            )
            u3.metric(
                "Median expanded U (95%)",
                f"{med_u_exp:.3f} ‰" if pd.notna(med_u_exp) else "—",
                border=True,
                height="stretch",
                help=FIELD_HELP["kpi_med_u_exp"],
            )

            with st.container(border=True):
                rep_df = batch.get_report(round_decimals=3).copy().reset_index()
                if "eff_dof" in rep_df.columns:
                    rep_df["eff_dof"] = rep_df["eff_dof"].apply(
                        lambda v: (
                            "∞" if pd.notna(v) and np.isinf(float(v)) else (f"{float(v):.1f}" if pd.notna(v) else "—")
                        )
                    )
                st.subheader(
                    f"Calibrated sample results ({batch.config.scale or 'Custom scale'} — k=1 u_c and Welch-Satterthwaite expanded U)"
                )
                rep_idx_col = str(rep_df.columns[0])
                corr_col = f"corrected_{batch.config.target_column}"
                rep_col_cfg: Dict[str, Any] = {
                    rep_idx_col: st.column_config.TextColumn("Sample / group", pinned=True),
                    corr_col: st.column_config.NumberColumn(
                        f"Calibrated {batch.config.target_column} (‰)",
                        format="%.3f",
                        help=FIELD_HELP["res_delta"],
                    ),
                    "combined_uncertainty": st.column_config.NumberColumn(
                        "u_c (k=1, ‰)", format="%.3f", help=FIELD_HELP["res_uc"]
                    ),
                    "expanded_uncertainty": st.column_config.NumberColumn(
                        "Expanded U (95%, ‰)", format="%.3f", help=FIELD_HELP["res_u_exp"]
                    ),
                    "coverage_factor": st.column_config.NumberColumn("k", format="%.2f", help=FIELD_HELP["res_k"]),
                    "eff_dof": st.column_config.TextColumn("Eff. DoF", help=FIELD_HELP["res_dof"]),
                    "count": st.column_config.NumberColumn("n", format="%d", help=FIELD_HELP["res_n"]),
                }
                st.dataframe(
                    rep_df,
                    width="stretch",
                    hide_index=True,
                    column_config=rep_col_cfg,
                    alt=f"Calibrated sample {batch.config.target_column} results with combined and expanded uncertainties",
                )

            with st.container(border=True):
                st.plotly_chart(
                    build_uncertainty_budget_figure(batch),
                    width="stretch",
                    theme="streamlit",
                    alt="ISO 17025 uncertainty variance contribution breakdown across measurement, anchors, blank, linearity, and drift",
                )
                st.caption(
                    "Reading tip: **Measurement** dominates when replicate scatter is high or n is small; "
                    "**Anchors** dominates when certified anchor uncertainties or scale extrapolation drive total error; "
                    "**Blank / Linearity / Drift** reflect propagated parameter uncertainty from Stage 1–3 fits."
                )
                with st.expander(
                    "Numerical uncertainty budget (% variance contribution)",
                    icon=":material/pie_chart:",
                ):
                    budget_df = batch.get_uncertainty_budget(round_decimals=2).reset_index()
                    b_idx_col = str(budget_df.columns[0])
                    budget_col_cfg: Dict[str, Any] = {
                        b_idx_col: st.column_config.TextColumn("Sample / group", pinned=True),
                        "combined_uncertainty": st.column_config.NumberColumn(
                            "u_c (k=1, ‰)", format="%.3f", help=FIELD_HELP["res_uc"]
                        ),
                        "pct_measurement": st.column_config.ProgressColumn(
                            "Measurement",
                            min_value=0,
                            max_value=100,
                            format="%.1f%%",
                            help=FIELD_HELP["bgt_measurement"],
                        ),
                        "pct_anchors": st.column_config.ProgressColumn(
                            "Anchors", min_value=0, max_value=100, format="%.1f%%", help=FIELD_HELP["bgt_anchors"]
                        ),
                        "pct_blank": st.column_config.ProgressColumn(
                            "Blank", min_value=0, max_value=100, format="%.1f%%", help=FIELD_HELP["bgt_blank"]
                        ),
                        "pct_linearity": st.column_config.ProgressColumn(
                            "Linearity", min_value=0, max_value=100, format="%.1f%%", help=FIELD_HELP["bgt_linearity"]
                        ),
                        "pct_drift": st.column_config.ProgressColumn(
                            "Drift", min_value=0, max_value=100, format="%.1f%%", help=FIELD_HELP["bgt_drift"]
                        ),
                    }
                    st.dataframe(
                        budget_df,
                        width="stretch",
                        hide_index=True,
                        column_config=budget_col_cfg,
                        alt="Percentage variance contribution of each uncertainty source per sample group",
                    )

            _render_monte_carlo_section(batch)
            _render_step_nav(4)

# === TAB 5: EXPORT & RECIPE ===
if tab_export.open:
    with tab_export:
        if batch is None or recipe is None:
            st.error(_blocked_batch_error_message())
        else:
            readiness_rows = build_export_readiness_summary(batch, recipe, processed_ok, active_profile)
            if readiness_rows:
                with st.container(border=True):
                    st.subheader("Pre-export audit readiness")
                    st.dataframe(
                        pd.DataFrame(readiness_rows),
                        width="stretch",
                        hide_index=True,
                        alt="Pre-export ISO 17025 audit readiness checklist summarizing sequence, stages, calibration, QC, and notes",
                    )

            with st.container(border=True):
                st.subheader("Audit notes & downloads")
                st.session_state["notes"] = st.text_area(
                    "Analyst justification / audit notes (stored inside recipe.toml)",
                    value=st.session_state.get("notes", ""),
                    height=100,
                    help=FIELD_HELP["audit_notes"],
                )
                recipe.notes = st.session_state["notes"]
                recipe_toml_str = recipe.to_toml()

                custom_stds_sig = str(st.session_state["custom_standards_df"].to_dict())
                meta_sig = str(len(st.session_state["meta_bytes"])) if st.session_state.get("meta_bytes") else ""
                data_hash = hashlib.sha256(st.session_state["data_bytes"]).hexdigest()[:16]
                export_cache_key = hashlib.sha256(
                    f"{batch.filename}|{data_hash}|{recipe_toml_str}|{custom_stds_sig}|{meta_sig}".encode("utf-8")
                ).hexdigest()

                offline_html = True
                include_logo = True
                if processed_ok:
                    c_opts1, c_opts2 = st.columns(2)
                    offline_html = c_opts1.toggle(
                        "Embed offline Plotly JS inside HTML report",
                        value=True,
                        help=FIELD_HELP["offline_html"],
                    )
                    include_logo = c_opts2.toggle(
                        "Include LIH logo in HTML report",
                        value=True,
                        help=FIELD_HELP["include_logo"],
                    )

                c_e1, c_e2, c_e3 = st.columns(3)
                with c_e1:
                    st.download_button(
                        "Download reproducible recipe.toml",
                        data=recipe_toml_str.encode("utf-8"),
                        file_name=f"{batch.filename.rsplit('.', 1)[0]}_recipe.toml",
                        mime="application/toml",
                        icon=":material/download:",
                        width="stretch",
                        help=FIELD_HELP["dl_recipe"],
                    )
                    st.caption("TOML audit record for replaying this exact workflow.")

                if processed_ok:
                    lab_label = active_profile.name if active_profile else st.session_state["profile_lab_name"]
                    mc_df_cur = st.session_state.get("mc_result")
                    mc_sig = str(mc_df_cur.to_dict()) if mc_df_cur is not None else ""
                    html_cache_key = f"{export_cache_key}|{hashlib.sha256(mc_sig.encode('utf-8')).hexdigest()[:16]}"
                    with st.spinner("Preparing ISO 17025 Excel & HTML downloads..."):
                        xl_bytes = _cached_export_excel(export_cache_key, batch)
                        html_bytes = _cached_export_html(
                            html_cache_key,
                            batch,
                            offline=offline_html,
                            lab_name=lab_label,
                            include_logo=include_logo,
                            notes=recipe.notes.strip() or None,
                            _mc_result=mc_df_cur,
                        )
                    with c_e2:
                        st.download_button(
                            "Download ISO 17025 Excel (.xlsx)",
                            data=xl_bytes,
                            file_name=f"{batch.filename.rsplit('.', 1)[0]}_Report.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            type="primary",
                            icon=":material/table_view:",
                            width="stretch",
                            help=FIELD_HELP["dl_excel"],
                        )
                        st.caption("6 sheets: Results, QAQC, Uncertainty_Budget, Alerts, Replicates, Parameters.")
                    with c_e3:
                        st.download_button(
                            "Download HTML report (.html)",
                            data=html_bytes,
                            file_name=f"{batch.filename.rsplit('.', 1)[0]}_Report.html",
                            mime="text/html",
                            type="primary",
                            icon=":material/html:",
                            width="stretch",
                            help=FIELD_HELP["dl_html"],
                        )
                        st.caption("Interactive standalone Plotly dashboard for sharing or archival.")
                else:
                    c_e2.info("Process calibration in Tab 3 to export Excel/HTML.")

            with st.expander("Preview recipe.toml", expanded=True, icon=":material/code:"):
                st.code(recipe_toml_str, language="toml")

            _render_step_nav(5)
