"""
Excel reporting module for exporting Batch results and metadata to multi-sheet Excel workbooks.
"""
from typing import Optional
import pandas as pd


def _build_parameters_dict(batch) -> dict:
    """Builds the Parameters / Metadata dictionary for Excel audit export."""
    mem_applied = getattr(batch, "memory_correction_applied", False)
    blank_applied = batch.blank_correction_applied
    lin_applied = batch.linearity_correction_applied
    drift_applied = batch.drift_correction_applied
    elem_applied = getattr(batch, "elemental_calibration_applied", False)

    excluded_list = getattr(batch, "excluded_rows_list", [])
    params = {
        "System": batch.config.name,
        "International Scale": getattr(batch.config, "scale", "N/A") or "N/A",
        "Strategy": batch.strategy.__class__.__name__ if batch.strategy else "None",
        "Target Column": batch.config.target_column,
        "Filepath": batch.filepath,
        "Acquisition Date": getattr(batch, "acquisition_date", "N/A"),
        "Excluded Rows": ", ".join(map(str, excluded_list)) if excluded_list else "None",
        "Use Method Precision": getattr(batch, "use_method_precision", False),
        "Method Precision (1-sigma)": getattr(batch.config, "method_precision", 0.0),
        "Anchors": ", ".join(batch.anchors.keys()),
        "Controls": ", ".join(batch.controls.keys()),
        "Drift Monitors": ", ".join(batch.drift_monitors.keys()),
        "Memory Correction Applied": mem_applied,
        "Memory Coefficients": (
            str(batch.memory_coefficients)
            if mem_applied and batch.memory_coefficients
            else "None"
        ),
        "Blank Correction Applied": blank_applied,
        "Blank Identifier": (
            batch.blank_info["identifier"] if blank_applied and batch.blank_info else "None"
        ),
        "Linearity Correction Applied": lin_applied,
        "Linearity Slope": batch.linearity_slope if lin_applied else "None",
        "Linearity Slope 95% CI": (
            getattr(batch, "linearity_ci95", "None") if lin_applied else "None"
        ),
        "Linearity Slope Source": (
            getattr(batch, "linearity_source", "None") if lin_applied else "None"
        ),
        "Linearity Reference Substance": (
            batch.linearity_substance_used if lin_applied else "None"
        ),
        "Linearity Ref Area": batch.linearity_area_ref if lin_applied else "None",
        "Drift Correction Applied": drift_applied,
        "Drift Monitor Used": batch.drift_monitor_used if drift_applied else "None",
        "Drift Slope": getattr(batch, "drift_slope", "None") if drift_applied else "None",
        "Drift Slope 95% CI": (
            getattr(batch, "drift_ci95", "None") if drift_applied else "None"
        ),
        "Elemental Calibration Applied": elem_applied,
    }

    if blank_applied and batch.blank_info:
        params["Blank Mean Area"] = batch.blank_info.get("mean_area", "N/A")
        params["Blank Mean Delta"] = batch.blank_info.get("mean_delta", "N/A")
        params["Blank n"] = batch.blank_info.get("n", "N/A")

    if elem_applied and getattr(batch, "elemental_info", None):
        params["Elemental Response Factor (k)"] = batch.elemental_info.get("k_factor", "N/A")
        params["Elemental Rel Unc (u_k/k)"] = batch.elemental_info.get("rel_u_k", "N/A")

    if batch.strategy:
        params["Slope"] = getattr(batch.strategy, "slope", "N/A")
        params["Intercept"] = getattr(batch.strategy, "intercept", "N/A")
        params["R_squared"] = getattr(batch.strategy, "r_squared", "N/A")
        if hasattr(batch.strategy, "residual_std_err"):
            params["Residual Std Err (s_y/x)"] = getattr(
                batch.strategy, "residual_std_err", "N/A"
            )
            params["Lack-of-Fit Reduced Chi2"] = getattr(
                batch.strategy, "reduced_chi_squared", "N/A"
            )
            params["Lack-of-Fit p-value"] = getattr(
                batch.strategy, "lack_of_fit_pvalue", "N/A"
            )

    return params


def export_batch_to_excel(
    batch, filepath: str, round_decimals: Optional[int] = None
):
    """
    Exports Results, QAQC, Uncertainty_Budget, Alerts, Replicates, and Parameters
    tables of a Batch object to a multi-sheet ISO 17025 Excel workbook.

    Args:
        batch: Processed isotools Batch object.
        filepath: Target file path for the .xlsx file.
        round_decimals: Optional decimal precision for Results and QAQC sheets.
            Defaults to None (full floating-point precision).
    """
    if batch.summary is None:
        raise RuntimeError("Run .process() before exporting the report.")

    results_df = (
        batch.get_report(round_decimals=round_decimals)
        if hasattr(batch, "get_report")
        else batch.report
    )
    qaqc_df = (
        batch.get_qaqc(round_decimals=round_decimals)
        if hasattr(batch, "get_qaqc")
        else batch.qaqc
    )
    budget_df = batch.uncertainty_budget
    alerts_df = getattr(batch, "alerts", pd.DataFrame())
    replicates_df = getattr(batch, "replicates", pd.DataFrame())

    with pd.ExcelWriter(filepath, engine="openpyxl") as writer:
        # 1. Results Sheet
        results_df.to_excel(writer, sheet_name="Results")

        # 2. QAQC Sheet
        if not qaqc_df.empty:
            qaqc_df.to_excel(writer, sheet_name="QAQC")

        # 3. Uncertainty Budget Sheet
        if not budget_df.empty:
            budget_df.to_excel(writer, sheet_name="Uncertainty_Budget")

        # 4. Alerts Sheet
        if isinstance(alerts_df, pd.DataFrame) and not alerts_df.empty:
            alerts_df.to_excel(writer, sheet_name="Alerts", index=False)

        # 5. Replicates Sheet (raw-to-corrected audit trail)
        if isinstance(replicates_df, pd.DataFrame) and not replicates_df.empty:
            replicates_df.to_excel(writer, sheet_name="Replicates", index=False)

        # 6. Parameters / Metadata Sheet
        params = _build_parameters_dict(batch)
        pd.Series(params).to_frame("Value").to_excel(writer, sheet_name="Parameters")
