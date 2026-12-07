"""
Elemental mass fraction (%C, %N) calibration helpers for weighed EA-IRMS runs.
"""

import warnings
from typing import Callable, Dict, Optional

import numpy as np


def execute_elemental_calibration(  # pylint: disable=too-many-locals
    batch,
    standards: Optional[Dict[str, float]] = None,
    area_column: Optional[str] = None,
    get_standard_fn: Optional[Callable] = None,
):
    """Computes elemental response factor k and replicate-level weight percentages."""
    if "amount" not in batch.replicates.columns:
        batch.elemental_calibration_applied = False
        raise KeyError("Data does not contain 'amount' (sample weight) column.")

    if area_column is None:
        if batch.blank_correction_applied and "area_net" in batch.replicates.columns:
            area_col = "area_net"
        else:
            area_col = batch.detect_area_column()
    else:
        area_col = area_column

    valid = batch.replicates[~batch.replicates["excluded"]].copy()
    valid = valid[~batch.is_blank_mask(valid)].copy()
    weighed = valid[
        valid["amount"].notna() & (valid["amount"] > 0) & valid[area_col].notna() & (valid[area_col] > 0)
    ].copy()

    if weighed.empty:
        batch.elemental_calibration_applied = False
        raise ValueError("No valid weighed rows with positive 'amount' and peak area.")

    cal_reg = {**batch.anchors, **batch.drift_monitors}
    custom_stds = getattr(batch, "custom_standards", None)

    def lookup_mass_info(sname: str):
        if standards is not None:
            for k, v in standards.items():
                std_k = (
                    get_standard_fn(
                        k,
                        target_column=batch.config.target_column,
                        custom_standards=custom_stds,
                    )
                    if get_standard_fn is not None
                    else None
                )
                if k.strip().lower() == sname.strip().lower() or (std_k and std_k.matches(sname)):
                    u_m = float(std_k.u_mass_fraction) if std_k is not None else 0.0
                    return float(v), u_m
            return None, 0.0

        can = batch.get_canonical_name(sname, cal_reg)
        if can and cal_reg[can].mass_fraction is not None:
            return (
                float(cal_reg[can].mass_fraction),
                float(cal_reg[can].u_mass_fraction),
            )
        return None, 0.0

    mass_info = weighed["sample_name"].apply(lookup_mass_info)
    weighed["known_mass_pct"] = [m[0] for m in mass_info]
    weighed["known_u_mass_pct"] = [m[1] for m in mass_info]
    cal_rows = weighed[weighed["known_mass_pct"].notna()].copy()

    if cal_rows.empty:
        batch.elemental_calibration_applied = False
        raise ValueError("No standards with known elemental mass_fraction found in weighed replicates.")

    cal_rows["elem_mass"] = cal_rows["amount"] * (cal_rows["known_mass_pct"] / 100.0)

    areas_std = cal_rows[area_col].values.astype(float)
    masses_std = cal_rows["elem_mass"].values.astype(float)
    k_factor = float(np.sum(areas_std * masses_std) / np.sum(areas_std**2))

    indiv_k = masses_std / areas_std
    if len(indiv_k) > 1 and k_factor > 0:
        rel_u_rep = float(np.std(indiv_k, ddof=1) / (np.sqrt(len(indiv_k)) * k_factor))
    else:
        warnings.warn(
            "Only 1 weighed standard replicate available for elemental calibration; "
            "defaulting relative repeatability uncertainty to 1% (0.01).",
            UserWarning,
            stacklevel=3,
        )
        rel_u_rep = 0.01
    rel_u_cert = float(
        np.sqrt(
            np.mean(
                (cal_rows["known_u_mass_pct"].values.astype(float) / cal_rows["known_mass_pct"].values.astype(float))
                ** 2
            )
        )
    )
    rel_u_k = float(np.sqrt(rel_u_rep**2 + rel_u_cert**2))

    elem_sym = batch.config.element_symbol or "Element"
    pct_col = f"weight_pct_{elem_sym}"

    valid_amt = (batch.replicates["amount"] > 0) & (batch.replicates[area_col] > 0)
    est_mass = batch.replicates[area_col] * k_factor
    batch.replicates[pct_col] = np.where(valid_amt, (est_mass / batch.replicates["amount"]) * 100.0, np.nan)

    info = {
        "element_symbol": elem_sym,
        "pct_column": pct_col,
        "area_column": area_col,
        "k_factor": k_factor,
        "rel_u_k": rel_u_k,
        "n_standards": len(cal_rows),
    }
    batch.elemental_info = info
    return info


def attach_elemental_to_summary(batch):
    """Aggregates elemental weight percent into batch.summary when active."""
    if not batch.elemental_calibration_applied or not batch.elemental_info or batch.summary is None:
        return

    pct_col = batch.elemental_info["pct_column"]
    u_pct_col = f"u_{pct_col}"
    rel_u_k = batch.elemental_info["rel_u_k"]

    if pct_col not in batch.replicates.columns:
        return

    summary_data = batch.replicates[~batch.replicates["excluded"]].copy()
    summary_data = summary_data[~batch.is_blank_mask(summary_data)].copy()
    summary_data["group_name"] = summary_data["sample_name"].apply(batch.get_group_name)

    elem_agg = summary_data.groupby("group_name")[pct_col].agg(["mean", "sem"])
    batch.summary[pct_col] = elem_agg["mean"]
    sem_filled = elem_agg["sem"].fillna(0.0)
    u_cal = elem_agg["mean"].abs() * rel_u_k
    batch.summary[u_pct_col] = np.sqrt(sem_filled**2 + u_cal**2)
