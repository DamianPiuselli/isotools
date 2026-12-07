"""
Interactive CF-IRMS Analyst Workbench built on isotools + Streamlit (runs locally & in stlite WASM).
"""

import io
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import streamlit as st

from isotools.app.helpers import (
    SYSTEM_LABELS,
    build_amplitude_triage_figure,
    build_calibration_figure,
    build_demo_sequence_bytes,
    build_drift_figure,
    build_linearity_figure,
    build_uncertainty_budget_figure,
    detect_known_standards,
    evaluate_blank_cue,
    evaluate_drift_cue,
    evaluate_linearity_cue,
    evaluate_memory_cue,
    export_excel_bytes,
    export_html_bytes,
    list_excel_sheets,
    load_batch_from_bytes,
)
from isotools.metrology import propagate_monte_carlo
from isotools.profiles.profile import LabProfile
from isotools.profiles.recipe import STRATEGY_REGISTRY, SYSTEM_CONFIGS, RunRecipe

st.set_page_config(
    page_title="isotools — Interactive CF-IRMS Workbench",
    page_icon="🧪",
    layout="wide",
)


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


def _apply_recipe_to_state(recipe: RunRecipe) -> None:
    """Synchronizes a RunRecipe into `st.session_state` widget defaults."""
    st.session_state["recipe_state"] = recipe
    st.session_state["system_key"] = recipe.system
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
        _apply_recipe_to_state(RunRecipe())
    if "data_bytes" not in st.session_state:
        st.session_state["data_bytes"] = None
        st.session_state["data_name"] = ""
    if "mc_result" not in st.session_state:
        st.session_state["mc_result"] = None


_init_defaults()

st.title("isotools — Interactive CF-IRMS Workbench")
st.caption(
    "Zero-code ISO/IEC 17025 & FIRMS 3rd Edition data reduction. "
    "Runs 100% locally on your machine or in your browser — raw data never leaves your device."
)

# --- Sidebar: Data Source, LabProfile, and Recipe Import ---
with st.sidebar:
    st.header("1. Setup & Data")
    sys_keys = list(SYSTEM_CONFIGS.keys())
    selected_sys = st.selectbox(
        "Isotope System",
        options=sys_keys,
        index=sys_keys.index(st.session_state["system_key"]),
        format_func=lambda k: SYSTEM_LABELS.get(k, k),
    )
    st.session_state["system_key"] = selected_sys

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

    st.markdown("**Or load a built-in demo:**")
    c_demo1, c_demo2 = st.columns(2)
    if c_demo1.button("Demo: EA δ15N", use_container_width=True):
        fname, dbytes, demo_recipe = build_demo_sequence_bytes("nitrogen_ea")
        st.session_state["data_bytes"] = dbytes
        st.session_state["data_name"] = fname
        _apply_recipe_to_state(demo_recipe)
        st.rerun()
    if c_demo2.button("Demo: Water δ18O", use_container_width=True):
        fname, dbytes, demo_recipe = build_demo_sequence_bytes("water_o18")
        st.session_state["data_bytes"] = dbytes
        st.session_state["data_name"] = fname
        _apply_recipe_to_state(demo_recipe)
        st.rerun()

    sheet_name: int | str = 0
    if st.session_state["data_bytes"] is not None:
        sheets = list_excel_sheets(st.session_state["data_bytes"], st.session_state["data_name"])
        if len(sheets) > 1:
            sheet_name = st.selectbox("Excel Worksheet", options=sheets, index=0)
        elif len(sheets) == 1:
            sheet_name = sheets[0]

    st.divider()
    uploaded_profile = st.file_uploader("Optional LabProfile (.toml)", type=["toml"])
    active_profile: Optional[LabProfile] = None
    if uploaded_profile is not None:
        try:
            active_profile = LabProfile.from_toml_text(
                uploaded_profile.getvalue().decode("utf-8"),
                source_name=uploaded_profile.name,
            )
            st.success(f"Loaded profile: {active_profile.name}")
        except Exception as exc:
            st.error(f"Invalid LabProfile TOML: {exc}")

    uploaded_recipe = st.file_uploader("Restore Saved Recipe (.toml)", type=["toml"])
    if uploaded_recipe is not None and st.button("Apply Uploaded Recipe", use_container_width=True):
        try:
            loaded_recipe = RunRecipe.from_toml_text(
                uploaded_recipe.getvalue().decode("utf-8"),
                source_name=uploaded_recipe.name,
            )
            _apply_recipe_to_state(loaded_recipe)
            st.success("Recipe applied.")
            st.rerun()
        except Exception as exc:
            st.error(f"Invalid Recipe TOML: {exc}")

if st.session_state["data_bytes"] is None:
    st.info(
        "Upload a CF-IRMS sequence file in the sidebar (`.xlsx`, `.xls`, `.csv`, `.tsv`) "
        "or click one of the **Demo** buttons to explore the interactive workflow."
    )
    st.stop()

# Load fresh Batch from bytes for deterministic state reconstruction
try:
    sys_cfg = SYSTEM_CONFIGS[st.session_state["system_key"]]
    batch = load_batch_from_bytes(
        st.session_state["data_bytes"],
        st.session_state["data_name"],
        config=sys_cfg,
        sheet_name=sheet_name,
        profile=active_profile,
    )
except Exception as exc:
    st.error(f"Could not read sequence '{st.session_state['data_name']}': {exc}")
    st.stop()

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

tab_triage, tab_corr, tab_cal, tab_res, tab_export = st.tabs(
    [
        "1. Triage & Exclusions",
        "2. Pre-Calibration Corrections",
        "3. Calibration & QA/QC",
        "4. Results & Uncertainty",
        "5. Export & Recipe",
    ]
)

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

    if batch.alerts.empty:
        st.success("0 active diagnostic alerts on the currently included injections.")
    else:
        st.warning(f"{len(batch.alerts)} diagnostic alert(s) detected:")
        st.dataframe(batch.alerts, use_container_width=True, hide_index=True)

    st.plotly_chart(build_amplitude_triage_figure(batch), use_container_width=True)

    c_q1, c_q2, c_q3, c_q4 = st.columns([1.2, 1.5, 1.5, 1.2])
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
        checked_rows = sorted(edited_df.loc[edited_df["excluded"].astype(bool), "row"].dropna().astype(int).tolist())
        if checked_rows != sorted(st.session_state["excluded_rows"]) and st.button(
            "Apply Table Checkbox Changes", type="primary"
        ):
            st.session_state["excluded_rows"] = checked_rows
            st.session_state["exclude_first_k"] = None
            st.rerun()

# === TAB 2: PRE-CALIBRATION CORRECTIONS ===
with tab_corr:
    st.markdown(
        "Stages always execute in canonical CF-IRMS order (`Memory → Blank → Linearity → Drift`). "
        "Each card evaluates the live data and advises whether the correction is warranted."
    )

    # 0b. Memory
    with st.expander("Stage 0b — Memory (Carryover) Correction", expanded=st.session_state["memory_enabled"]):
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
    with st.expander("Stage 1 — Blank Correction", expanded=st.session_state["blank_mode"] != "none"):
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
            blk_id_input = st.text_input("Blank Sample Identifier", value=default_blk_id)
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
    with st.expander("Stage 2 — Signal Intensity Linearity Correction", expanded=st.session_state["linearity_enabled"]):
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
                st.plotly_chart(build_linearity_figure(batch, substance_name=lin_sub), use_container_width=True)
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
    with st.expander("Stage 3 — Temporal Sequence Drift Correction", expanded=st.session_state["drift_enabled"]):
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
                build_drift_figure(batch, monitor_name=sel_mon, method=sel_dmethod), use_container_width=True
            )

        st.session_state["drift_enabled"] = st.checkbox(
            "Enable Drift Correction", value=bool(st.session_state["drift_enabled"])
        )

# === TAB 3: CALIBRATION & QA/QC ===
with tab_cal:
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

    c_opt1, c_opt2, c_opt3 = st.columns(3)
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
        notes=st.session_state.get("notes", ""),
    )

    processed_ok = False
    try:
        recipe.apply_to_batch(batch, process=True)
        if meta_df is not None:
            batch.join_metadata(meta_df)
        processed_ok = batch.summary is not None
    except Exception as exc:
        st.error(f"Calibration failed: {exc}")

    if processed_ok and batch.strategy is not None:
        st.plotly_chart(build_calibration_figure(batch), use_container_width=True)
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

        qaqc_df = batch.get_qaqc(round_decimals=3)
        st.subheader("Control Standards (QA/QC Trueness)")
        if qaqc_df.empty:
            st.info("No QC control standards selected.")
        else:
            st.dataframe(qaqc_df, use_container_width=True)

        if not batch.alerts.empty:
            st.warning("Post-calibration diagnostic alerts:")
            st.dataframe(batch.alerts, use_container_width=True, hide_index=True)

# === TAB 4: RESULTS & UNCERTAINTY ===
with tab_res:
    if not processed_ok:
        st.info("Select calibration anchors in Tab 3 to compute final results and uncertainty budgets.")
    else:
        rep_df = batch.get_report(round_decimals=3).copy()
        if "eff_dof" in rep_df.columns:
            rep_df["eff_dof"] = rep_df["eff_dof"].apply(lambda v: "∞" if pd.notna(v) and np.isinf(float(v)) else v)
        st.subheader("Calibrated Sample Results (k=1 u_c and Welch-Satterthwaite Expanded U)")
        st.dataframe(rep_df, use_container_width=True)

        st.plotly_chart(build_uncertainty_budget_figure(batch), use_container_width=True)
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
        offline_html = st.checkbox("Embed offline Plotly JS inside HTML report", value=True)
        lab_label = active_profile.name if active_profile else None
        c_e2.download_button(
            "Download ISO 17025 Excel (.xlsx)",
            data=export_excel_bytes(batch),
            file_name=f"{batch.filename.rsplit('.', 1)[0]}_Report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        c_e3.download_button(
            "Download HTML Report (.html)",
            data=export_html_bytes(batch, offline=offline_html, lab_name=lab_label),
            file_name=f"{batch.filename.rsplit('.', 1)[0]}_Report.html",
            mime="text/html",
            use_container_width=True,
        )
    else:
        c_e2.info("Process calibration in Tab 3 to export Excel/HTML.")

    with st.expander("Preview recipe.toml", expanded=True):
        st.code(recipe_toml_str, language="toml")
