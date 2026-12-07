"""
Automated QA/QC diagnostics and outlier detection for isotools Batch objects.
"""

from typing import Dict, List

import pandas as pd

from .pipeline.drift import BracketingDriftStage


def format_row_id(val) -> str:
    """Formats a row identifier cleanly as an integer string when numeric."""
    try:
        return str(int(val))
    except (TypeError, ValueError):
        return str(val)


def check_extrapolation_alerts(batch, valid: pd.DataFrame, norm_col: str) -> List[Dict]:
    """Checks if normalized unknown samples fall outside the calibrated true span of anchors."""
    extrap_alerts: List[Dict] = []
    if len(batch.anchors) < 2 or norm_col not in valid.columns:
        return extrap_alerts

    anchor_trues = [std.d_true for std in batch.anchors.values()]
    a_min, a_max = min(anchor_trues), max(anchor_trues)

    for _, row in valid.iterrows():
        sname = row["sample_name"]
        if batch.get_canonical_name(sname, batch.anchors):
            continue
        val = row[norm_col]
        if pd.notna(val) and (val < a_min or val > a_max):
            extrap_alerts.append(
                {
                    "row": row.get("row", -1),
                    "sample_name": sname,
                    "reason": (
                        f"Scale Extrapolation: Normalized value ({val:.2f} ‰) is outside "
                        f"the calibrated anchor span [{a_min:.2f}, {a_max:.2f}] ‰."
                    ),
                }
            )
    return extrap_alerts


def check_area_anomaly_alerts(valid: pd.DataFrame, area_col: str, missing_rows_list: List[int]) -> List[Dict]:
    """Checks for abnormal peak area (>1.5x or <0.5x run median) when sample weight is absent."""
    area_alerts: List[Dict] = []
    area_valid = valid[valid[area_col].notna()].copy()
    if area_valid.empty:
        return area_alerts
    median_area = area_valid[area_col].median()
    if median_area <= 0:
        return area_alerts
    bad_area = area_valid[(area_valid[area_col] < 0.5 * median_area) | (area_valid[area_col] > 1.5 * median_area)]
    for _, row in bad_area.iterrows():
        r_num = row.get("row", -1)
        area_val = row[area_col]
        if area_val > 1.5 * median_area:
            if r_num - 1 in missing_rows_list or r_num - 2 in missing_rows_list:
                reason = (
                    f"Double Drop Suspected: Unusually high peak area "
                    f"({area_val:.1f} vs median {median_area:.1f}) following missing sample peak."
                )
            else:
                reason = (
                    f"Abnormal Peak Area: Area ({area_val:.1f}) > "
                    f"1.5x run median ({median_area:.1f}). Suspected double drop or injection anomaly."
                )
        else:
            reason = (
                f"Abnormal Peak Area: Area ({area_val:.1f}) < "
                f"0.5x run median ({median_area:.1f}). Suspected partial injection or signal loss."
            )
        area_alerts.append(
            {
                "row": r_num,
                "sample_name": row["sample_name"],
                "reason": reason,
            }
        )
    return area_alerts


def _detect_weighed_response_alerts(valid: pd.DataFrame, area_col: str, missing_rows_list: List[int]) -> List[Dict]:
    """Checks Area/Amount response factors per canonical group (or global median if n=1)."""
    weighed = valid[valid["amount"].notna() & (valid["amount"] > 0) & valid[area_col].notna()].copy()
    if weighed.empty:
        return []

    weighed["response"] = weighed[area_col] / weighed["amount"]
    global_median_resp = weighed["response"].median()
    group_medians = weighed.groupby("_group_name")["response"].median()
    group_counts = weighed.groupby("_group_name")["response"].count()

    resp_alerts: List[Dict] = []
    for _, row in weighed.iterrows():
        gname = row["_group_name"]
        n_grp = int(group_counts[gname])
        ref_resp = float(group_medians[gname]) if n_grp >= 2 else float(global_median_resp)
        resp_val = float(row["response"])
        r_num = row.get("row", -1)
        near_missing = (r_num - 1 in missing_rows_list) or (r_num - 2 in missing_rows_list)

        if n_grp >= 2 and ref_resp > 0:
            if resp_val > 1.5 * ref_resp:
                reason = (
                    f"Double Drop Suspected: Unusually high response factor ({resp_val:.0f} vs median {ref_resp:.0f}) "
                    "following missing sample peak."
                    if near_missing
                    else f"Abnormal Area/Amount Ratio: Response factor ({resp_val:.0f}) > 1.5x group median "
                    f"({ref_resp:.0f}). Suspected double drop or weighing error."
                )
                resp_alerts.append({"row": r_num, "sample_name": row["sample_name"], "reason": reason})
            elif resp_val < 0.5 * ref_resp:
                resp_alerts.append(
                    {
                        "row": r_num,
                        "sample_name": row["sample_name"],
                        "reason": (
                            f"Abnormal Area/Amount Ratio: Response factor ({resp_val:.0f}) < 0.5x group median "
                            f"({ref_resp:.0f}). Suspected incomplete combustion, leak, or weighing error."
                        ),
                    }
                )
        elif n_grp == 1 and near_missing and ref_resp > 0 and resp_val > 1.5 * ref_resp:
            resp_alerts.append(
                {
                    "row": r_num,
                    "sample_name": row["sample_name"],
                    "reason": (
                        f"Double Drop Suspected: Unusually high response factor "
                        f"({resp_val:.0f} vs median {ref_resp:.0f}) following missing sample peak."
                    ),
                }
            )
    return resp_alerts


def detect_precision_alerts(batch, valid: pd.DataFrame) -> List[Dict]:
    """Flags groups whose working-value SD exceeds 3x method_precision."""
    if batch.config.method_precision <= 0:
        return []
    threshold = 3 * batch.config.method_precision
    precision_stats = valid.groupby("_group_name")["working_value"].std().reset_index()
    flagged_samples = precision_stats[precision_stats["working_value"] > threshold]["_group_name"]
    prec_alerts: List[Dict] = []
    for name in flagged_samples:
        sample_rows = valid[valid["_group_name"] == name]
        val_std = precision_stats[precision_stats["_group_name"] == name]["working_value"].values[0]

        flyer_suffix = ""
        if len(sample_rows) >= 3:
            med_val = sample_rows["working_value"].median()
            flyers = sample_rows[(sample_rows["working_value"] - med_val).abs() > threshold]
            if not flyers.empty and "row" in flyers.columns:
                flyer_parts = [format_row_id(r) for r in flyers["row"].dropna().tolist()]
                if flyer_parts:
                    flyer_suffix = f" (Suspected flyer: Row {', '.join(flyer_parts)})"

        for _, row in sample_rows.iterrows():
            prec_alerts.append(
                {
                    "row": row.get("row", -1),
                    "sample_name": name,
                    "reason": (
                        f"High Variance: SD ({val_std:.2f}) > 3x method precision ({threshold:.2f}){flyer_suffix}"
                    ),
                }
            )
    return prec_alerts


def check_pit_matrix_alerts(batch, valid: pd.DataFrame) -> List[Dict]:
    """
    Checks Principle of Identical Treatment (PIT) matrix consistency across calibration
    anchors and optional sample metadata (`matrix` column).
    """
    pit_alerts: List[Dict] = []
    if not batch.anchors:
        return pit_alerts

    anchor_matrices = sorted(
        {
            str(std.matrix).strip().lower()
            for std in batch.anchors.values()
            if getattr(std, "matrix", None) and str(std.matrix).strip()
        }
    )
    if not anchor_matrices:
        return pit_alerts

    if len(anchor_matrices) >= 2:
        pit_alerts.append(
            {
                "row": -1,
                "sample_name": "Calibration Anchors",
                "reason": (
                    "PIT Advisory: Calibration anchors mix distinct chemical matrices "
                    f"({', '.join(anchor_matrices)}). Verify Principle of Identical Treatment."
                ),
            }
        )

    matrix_col = next((c for c in valid.columns if str(c).strip().lower() == "matrix"), None)
    if matrix_col:
        anchor_set = set(anchor_matrices)
        for _, row in valid.iterrows():
            sname = row["sample_name"]
            if batch.get_canonical_name(sname, batch.anchors) or batch.get_canonical_name(sname, batch.controls):
                continue
            raw_mat = row[matrix_col]
            if pd.notna(raw_mat) and str(raw_mat).strip():
                mat_norm = str(raw_mat).strip().lower()
                if mat_norm not in anchor_set:
                    pit_alerts.append(
                        {
                            "row": row.get("row", -1),
                            "sample_name": sname,
                            "reason": (
                                f"PIT Advisory: Sample matrix '{str(raw_mat).strip()}' differs from "
                                f"calibration anchor matrix ({', '.join(anchor_matrices)})."
                            ),
                        }
                    )
    return pit_alerts


def detect_batch_outliers(batch) -> pd.DataFrame:  # pylint: disable=too-many-locals,too-many-branches
    """
    Runs automatic QA/QC diagnostics on a Batch instance and returns an alerts DataFrame.
    """
    alerts: List[Dict] = []
    valid = batch.replicates[~batch.replicates["excluded"]].copy()
    valid = valid[~batch.is_blank_mask(valid)].copy()

    # 0. Missing Sample Peak Check
    missing_info = batch.missing_sample_rows_info
    missing_rows_list = sorted(list(missing_info.keys()))
    for r, name in missing_info.items():
        alerts.append(
            {
                "row": r,
                "sample_name": name,
                "reason": (
                    f"Missing Sample Peak: No sample peak detected for Row {r} ({name}). "
                    "Suspected autosampler drop failure."
                ),
            }
        )

    if valid.empty:
        return (
            pd.DataFrame(alerts).drop_duplicates() if alerts else pd.DataFrame(columns=["row", "sample_name", "reason"])
        )

    valid["_group_name"] = valid["sample_name"].apply(batch.get_group_name)

    # 0b. Blank Subtraction Singularity Check
    if batch.blank_correction_applied and "area_net" in valid.columns:
        bad_blank = valid[valid["area_net"].notna() & (valid["area_net"] <= 0)]
        for _, row in bad_blank.iterrows():
            alerts.append(
                {
                    "row": row.get("row", -1),
                    "sample_name": row["sample_name"],
                    "reason": (
                        "Blank Subtraction Invalid: Raw peak area <= mean blank area (net area <= 0). Delta set to NaN."
                    ),
                }
            )

    # 0c. Double Drop / Response Anomaly Check
    area_col = batch.find_preferred_area_column(valid)
    if area_col:
        if "amount" in valid.columns and valid["amount"].notna().any():
            weighed_alerts = _detect_weighed_response_alerts(valid, area_col, missing_rows_list)
            if weighed_alerts:
                alerts.extend(weighed_alerts)
            elif not (valid["amount"].notna() & (valid["amount"] > 0)).any():
                alerts.extend(check_area_anomaly_alerts(valid, area_col, missing_rows_list))
        else:
            alerts.extend(check_area_anomaly_alerts(valid, area_col, missing_rows_list))

    # 1. Range Check & Anchor Extrapolation Check (Normalized only)
    norm_col = f"corrected_{batch.config.target_column}"
    if norm_col in valid.columns:
        r_min, r_max = batch.config.absolute_range
        out_of_range = valid[(valid[norm_col] < r_min) | (valid[norm_col] > r_max)]
        for _, row in out_of_range.iterrows():
            sname = row["sample_name"]
            if batch.get_canonical_name(sname, batch.anchors) or batch.get_canonical_name(sname, batch.controls):
                continue
            alerts.append(
                {
                    "row": row.get("row", -1),
                    "sample_name": sname,
                    "reason": (f"Value {row[norm_col]:.2f} is outside expected range ({r_min}, {r_max})"),
                }
            )
        alerts.extend(check_extrapolation_alerts(batch, valid, norm_col))

    # 1b. Calibration Lack-of-Fit Check (Multi-Point OLS Chi-Squared)
    if (
        batch.summary is not None
        and batch.strategy is not None
        and len(batch.anchors) >= 3
        and getattr(batch.strategy, "lack_of_fit_pvalue", 1.0) < 0.05
    ):
        alerts.append(
            {
                "row": -1,
                "sample_name": "Calibration Curve",
                "reason": (
                    "Calibration Lack-of-Fit: Multi-point anchor residuals "
                    f"(s_y/x = {batch.strategy.residual_std_err:.3f} ‰, "
                    f"reduced χ² = {batch.strategy.reduced_chi_squared:.2f}, "
                    f"p = {batch.strategy.lack_of_fit_pvalue:.4g}) exceed stated anchor "
                    "uncertainties. Inspect anchors, nonlinearity, or pre-calibration corrections."
                ),
            }
        )

    # 1c. Principle of Identical Treatment (PIT) Matrix Advisory
    alerts.extend(check_pit_matrix_alerts(batch, valid))

    # 1d. Bracketing Drift Clamping Advisory
    drift_stage = batch.stages.get("drift") if hasattr(batch, "stages") else None
    if isinstance(drift_stage, BracketingDriftStage) and len(drift_stage.block_rows) >= 2 and "row" in valid.columns:
        r_lo, r_hi = float(drift_stage.block_rows[0]), float(drift_stage.block_rows[-1])
        clamped = valid[(valid["row"] < r_lo) | (valid["row"] > r_hi)]
        for _, row in clamped.iterrows():
            alerts.append(
                {
                    "row": row.get("row", -1),
                    "sample_name": row["sample_name"],
                    "reason": (
                        f"Bracketing Drift Clamped: Injection row {format_row_id(row.get('row', -1))} falls outside "
                        f"monitor bracket [{r_lo:.1f}, {r_hi:.1f}] and was clamped to endpoint offset."
                    ),
                }
            )

    # 2. Precision Check (Variance) & Small-N Flyer Pinpointing
    alerts.extend(detect_precision_alerts(batch, valid))

    # 3. Amplitude Check
    amp_col = batch.config.amplitude_column
    if amp_col and amp_col in valid.columns:
        median_amp = valid[amp_col].median()
        if pd.notna(median_amp) and median_amp > 0:
            bad_amp = valid[(valid[amp_col] < 0.5 * median_amp) | (valid[amp_col] > 2.0 * median_amp)]
            for _, row in bad_amp.iterrows():
                alerts.append(
                    {
                        "row": row.get("row", -1),
                        "sample_name": row["sample_name"],
                        "reason": (f"Amplitude Anomaly: {row[amp_col]:.0f} is far from run median ({median_amp:.0f})"),
                    }
                )

    # 4. Single Replicate Check (n=1)
    if not getattr(batch, "use_method_precision", False):
        prec = batch.config.method_precision if batch.config.method_precision > 0 else 0.10
        counts = valid.groupby("_group_name")["working_value"].count()
        for sname in counts[counts == 1].index.tolist():
            sample_rows = valid[valid["_group_name"] == sname]
            r_num = sample_rows["row"].iloc[0] if not sample_rows.empty else -1
            alerts.append(
                {
                    "row": r_num,
                    "sample_name": sname,
                    "reason": (
                        f"Single Replicate (n=1): Defaulted to instrumental method precision "
                        f"(1-σ = {prec:.2f} ‰) for uncertainty propagation."
                    ),
                }
            )

    return pd.DataFrame(alerts).drop_duplicates() if alerts else pd.DataFrame(columns=["row", "sample_name", "reason"])
