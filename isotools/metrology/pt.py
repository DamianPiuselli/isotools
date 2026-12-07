"""
ISO 13528:2022 Proficiency Testing (PT) scoring helpers: z, z', zeta, and E_n scores.
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PTScoreResult:
    """ISO 13528 proficiency testing performance scores for a single result."""

    sample_name: str
    x_lab: float
    x_pt: float
    u_lab: Optional[float]
    u_pt: Optional[float]
    sigma_pt: Optional[float]
    bias: float
    z_score: Optional[float]
    z_prime_score: Optional[float]
    zeta_score: Optional[float]
    en_score: Optional[float]
    z_classification: Optional[str]
    en_classification: Optional[str]


def _classify_z(score: float) -> str:
    abs_s = abs(score)
    if abs_s <= 2.0:
        return "satisfactory"
    if abs_s < 3.0:
        return "questionable"
    return "unsatisfactory"


def compute_pt_scores(
    x_lab: float,
    x_pt: float,
    sigma_pt: Optional[float] = None,
    u_lab: Optional[float] = None,
    u_pt: Optional[float] = None,
    k_lab: float = 2.0,
    k_pt: float = 2.0,
    sample_name: str = "",
) -> PTScoreResult:
    """
    Computes ISO 13528:2022 proficiency testing performance scores (`z`, `z'`, `zeta`, `E_n`)
    where `u_lab` and `u_pt` are 1-sigma standard uncertainties and `k_lab`, `k_pt` are
    their coverage factors for `E_n`.
    """
    if k_lab <= 0.0 or k_pt <= 0.0:
        raise ValueError("Coverage factors k_lab and k_pt must be positive.")

    x_lab_f = float(x_lab)
    x_pt_f = float(x_pt)
    bias = x_lab_f - x_pt_f

    sigma_f: Optional[float] = None
    z_score: Optional[float] = None
    if sigma_pt is not None:
        sigma_val = float(sigma_pt)
        if not np.isnan(sigma_val):
            if sigma_val <= 0.0:
                raise ValueError(f"sigma_pt must be positive (got {sigma_pt}).")
            sigma_f = sigma_val
            z_score = bias / sigma_f if np.isfinite(bias) else float("nan")

    u_lab_f: Optional[float] = None
    if u_lab is not None:
        u_lab_val = float(u_lab)
        if not np.isnan(u_lab_val):
            if u_lab_val < 0.0:
                raise ValueError(f"u_lab cannot be negative (got {u_lab}).")
            u_lab_f = u_lab_val

    u_pt_f: Optional[float] = None
    if u_pt is not None:
        u_pt_val = float(u_pt)
        if not np.isnan(u_pt_val):
            if u_pt_val < 0.0:
                raise ValueError(f"u_pt cannot be negative (got {u_pt}).")
            u_pt_f = u_pt_val

    z_prime_score: Optional[float] = None
    if sigma_f is not None and u_pt_f is not None:
        denom_zp = float(np.sqrt(sigma_f**2 + u_pt_f**2))
        z_prime_score = bias / denom_zp if np.isfinite(bias) else float("nan")

    zeta_score: Optional[float] = None
    en_score: Optional[float] = None
    if u_lab_f is not None and u_pt_f is not None:
        if not np.isfinite(bias):
            zeta_score = float("nan")
            en_score = float("nan")
        else:
            denom_zeta = float(np.sqrt(u_lab_f**2 + u_pt_f**2))
            if denom_zeta > 0.0:
                zeta_score = bias / denom_zeta
            elif bias == 0.0:
                zeta_score = 0.0
            else:
                zeta_score = float(np.copysign(np.inf, bias))

            denom_en = float(np.sqrt((k_lab * u_lab_f) ** 2 + (k_pt * u_pt_f) ** 2))
            if denom_en > 0.0:
                en_score = bias / denom_en
            elif bias == 0.0:
                en_score = 0.0
            else:
                en_score = float(np.copysign(np.inf, bias))

    primary_z: Optional[float]
    if z_prime_score is not None and sigma_f is not None and u_pt_f is not None and u_pt_f > 0.3 * sigma_f:
        primary_z = z_prime_score
    elif z_score is not None:
        primary_z = z_score
    else:
        primary_z = zeta_score

    z_class = _classify_z(primary_z) if (primary_z is not None and not np.isnan(primary_z)) else None
    en_class = (
        ("satisfactory" if abs(en_score) <= 1.0 else "unsatisfactory")
        if (en_score is not None and not np.isnan(en_score))
        else None
    )

    return PTScoreResult(
        sample_name=sample_name,
        x_lab=x_lab_f,
        x_pt=x_pt_f,
        u_lab=u_lab_f,
        u_pt=u_pt_f,
        sigma_pt=sigma_f,
        bias=bias,
        z_score=z_score,
        z_prime_score=z_prime_score,
        zeta_score=zeta_score,
        en_score=en_score,
        z_classification=z_class,
        en_classification=en_class,
    )


def _find_first_col(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    lower_map = {str(c).lower(): str(c) for c in df.columns}
    for cand in candidates:
        if cand.lower() in lower_map:
            return lower_map[cand.lower()]
    return None


def evaluate_pt_table(
    df: pd.DataFrame,
    x_lab_col: Optional[str] = None,
    x_pt_col: Optional[str] = None,
    sigma_pt_col: Optional[str] = None,
    u_lab_col: Optional[str] = None,
    u_pt_col: Optional[str] = None,
    sample_col: Optional[str] = None,
    sigma_pt: Optional[float] = None,
    u_pt: Optional[float] = None,
    k_lab: Optional[float] = None,
    k_pt: float = 2.0,
) -> pd.DataFrame:
    """
    Evaluates ISO 13528 PT scores across every row of a results DataFrame (including tables
    returned by `Batch.get_qaqc(round_decimals=None)`).
    """
    if df.empty:
        return pd.DataFrame(
            columns=[
                "sample_name",
                "x_lab",
                "x_pt",
                "u_lab",
                "u_pt",
                "sigma_pt",
                "bias",
                "z_score",
                "z_prime_score",
                "zeta_score",
                "en_score",
                "z_classification",
                "en_classification",
            ]
        )

    resolved_x_lab = x_lab_col or _find_first_col(df, ["x_lab", "measured_value", "value"])
    if resolved_x_lab is None:
        corrected_cols = [str(c) for c in df.columns if str(c).startswith("corrected_")]
        if corrected_cols:
            resolved_x_lab = corrected_cols[0]
    if resolved_x_lab is None or resolved_x_lab not in df.columns:
        raise KeyError("Could not locate laboratory value column; specify `x_lab_col`.")

    resolved_x_pt = x_pt_col or _find_first_col(df, ["x_pt", "true_value", "assigned_value"])
    if resolved_x_pt is None or resolved_x_pt not in df.columns:
        raise KeyError("Could not locate PT assigned value column; specify `x_pt_col`.")

    resolved_sigma = sigma_pt_col or _find_first_col(df, ["sigma_pt"])
    resolved_u_lab = u_lab_col or _find_first_col(df, ["u_lab", "combined_uncertainty"])
    resolved_u_pt = u_pt_col or _find_first_col(df, ["u_pt", "u_true"])
    resolved_k_lab = _find_first_col(df, ["coverage_factor", "k_lab"])
    resolved_sample = sample_col or _find_first_col(df, ["sample_name", "standard_name", "group_name"])

    records: List[Dict[str, Any]] = []
    for idx, row in df.iterrows():
        s_name = str(row[resolved_sample]) if resolved_sample else str(idx)
        s_pt = float(row[resolved_sigma]) if resolved_sigma and pd.notna(row[resolved_sigma]) else sigma_pt
        u_l = float(row[resolved_u_lab]) if resolved_u_lab and pd.notna(row[resolved_u_lab]) else None
        u_p = float(row[resolved_u_pt]) if resolved_u_pt and pd.notna(row[resolved_u_pt]) else u_pt
        if k_lab is not None:
            k_l = float(k_lab)
        elif resolved_k_lab and pd.notna(row[resolved_k_lab]):
            k_cand = float(row[resolved_k_lab])
            k_l = k_cand if (np.isfinite(k_cand) and k_cand > 0.0) else 2.0
        else:
            k_l = 2.0

        res = compute_pt_scores(
            x_lab=float(row[resolved_x_lab]),
            x_pt=float(row[resolved_x_pt]),
            sigma_pt=s_pt,
            u_lab=u_l,
            u_pt=u_p,
            k_lab=k_l,
            k_pt=k_pt,
            sample_name=s_name,
        )
        records.append(
            {
                "sample_name": res.sample_name,
                "x_lab": res.x_lab,
                "x_pt": res.x_pt,
                "u_lab": res.u_lab,
                "u_pt": res.u_pt,
                "sigma_pt": res.sigma_pt,
                "bias": res.bias,
                "z_score": res.z_score,
                "z_prime_score": res.z_prime_score,
                "zeta_score": res.zeta_score,
                "en_score": res.en_score,
                "z_classification": res.z_classification,
                "en_classification": res.en_classification,
            }
        )
    return pd.DataFrame(records)
