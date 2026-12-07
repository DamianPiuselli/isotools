"""
Reusable ground-truth synthetic CF-IRMS workflow scenarios spanning all supported
isotopes, pre-calibration stages, calibration strategies, and metrological QA/QC suites.
"""

from pathlib import Path
from typing import Any, Dict, List, Literal, Tuple

import numpy as np
import pandas as pd

from isotools.config import CARBON_13C, NITROGEN, SULFUR_34S, WATER_H, WATER_O
from isotools.qaqc_log import QualityControlLog

from .simulator import (
    AnomalySpec,
    BlankDistortion,
    DriftDistortion,
    InjectionSpec,
    LinearityDistortion,
    MemoryDistortion,
    ScaleDistortion,
    SimulatedSequence,
    SyntheticRunSpec,
    simulate_sequence,
)


def build_dual_water_scenario(
    noise: bool = False,
    with_anomalies: bool = False,
    seed: int = 42,
) -> Tuple[SimulatedSequence, SimulatedSequence, Dict[str, float]]:
    """
    Simulates a paired 2H / 18O water isotope run using the LIH LabProfile working
    standards, contiguous 5-injection blocks with Gröning memory carryover + linear drift,
    and optional injected QA/QC failure modes (delta spike, low amplitude, double drop, missing peak).
    """
    # Contiguous blocks of >= 5 injections with inter-block steps > 5.0 ‰ (18O) and > 20.0 ‰ (2H)
    blocks_meta = [
        ("Mar", -0.49, -0.027, 5),
        ("Buenos Aires", -36.92, -5.442, 5),
        ("Mendoza", -72.07, -11.362, 5),
        ("River_Water_01", -45.0, -6.2, 5),
        ("Rain_Water_01", -15.0, -0.5, 5),
        ("Antartida", -94.89, -12.78, 5),
        ("Buenos Aires", -36.92, -5.442, 5),
    ]

    injs_h: List[InjectionSpec] = []
    injs_o: List[InjectionSpec] = []
    row_counter = 0
    # Track 1-based row indices for safe anomaly placement in non-tail positions
    block_rows: Dict[str, List[int]] = {}
    for base_name, d2h_true, d18o_true, count in blocks_meta:
        is_std = base_name in {"Mar", "Buenos Aires", "Mendoza", "Antartida"}
        name_h = f"{base_name}_H" if is_std else base_name
        name_o = f"{base_name}_O" if is_std else base_name
        rows_for_name: List[int] = []
        for _ in range(count):
            row_counter += 1
            rows_for_name.append(row_counter)
            injs_h.append(InjectionSpec(sample_name=name_h, d_true=d2h_true, net_area=25.0))
            injs_o.append(InjectionSpec(sample_name=name_o, d_true=d18o_true, net_area=55.0))
        block_rows.setdefault(base_name, []).extend(rows_for_name)

    anoms_h: List[AnomalySpec] = []
    anoms_o: List[AnomalySpec] = []
    if with_anomalies:
        # Place anomalies on early/middle replicates so trailing tail means stay clean after exclusion
        rw_rows = block_rows["River_Water_01"]
        rain_rows = block_rows["Rain_Water_01"]
        anoms_h.extend(
            [
                AnomalySpec(row=rw_rows[1], kind="low_amplitude", value=45.0),
                AnomalySpec(row=rain_rows[1], kind="area_multiplier", factor=2.4),
            ]
        )
        anoms_o.extend(
            [
                AnomalySpec(row=rw_rows[2], kind="delta_spike", value=38.5),
                AnomalySpec(row=rain_rows[2], kind="missing_peak"),
            ]
        )

    spec_h = SyntheticRunSpec(
        config=WATER_H,
        injections=injs_h,
        scale=ScaleDistortion(slope=0.985, intercept=2.5),
        drift=DriftDistortion(method="linear", slope=0.045, r_ref=0.0),
        memory=MemoryDistortion(coefficients=(0.06, 0.02)),
        noise_sd=0.35 if noise else 0.0,
        amp_per_area=110.0,
        anomalies=anoms_h,
        seed=seed,
    )
    spec_o = SyntheticRunSpec(
        config=WATER_O,
        injections=injs_o,
        scale=ScaleDistortion(slope=1.020, intercept=-1.2),
        drift=DriftDistortion(method="linear", slope=0.008, r_ref=0.0),
        memory=MemoryDistortion(coefficients=(0.05, 0.015)),
        noise_sd=0.06 if noise else 0.0,
        amp_per_area=90.0,
        anomalies=anoms_o,
        seed=seed + 1,
    )

    seq_h = simulate_sequence(spec_h)
    seq_o = simulate_sequence(spec_o)
    true_d_excess = {
        "River_Water_01": -45.0 - 8.0 * (-6.2),
        "Rain_Water_01": -15.0 - 8.0 * (-0.5),
    }
    return seq_h, seq_o, true_d_excess


def build_solid_ea_cn_scenario(
    noise: bool = False,
    seed: int = 42,
) -> Tuple[SimulatedSequence, SimulatedSequence, pd.DataFrame, Dict[str, float]]:
    """
    Simulates a weighed solid EA-IRMS C/N dual-isotope sequence (`CARBON_13C` + `NITROGEN`)
    with direct empty-capsule blanks, intensity linearity, elemental `%C`/`%N`, and sample metadata.
    """
    # Blank area & deltas (zero drift so LinearityStage fitting is unconfounded)
    b_area_c, b_delta_c = 0.6, -24.0
    b_area_n, b_delta_n = 0.35, -3.0
    k_c, k_n = 0.0020, 0.0018  # element mg per unit net area

    injs_c: List[InjectionSpec] = []
    injs_n: List[InjectionSpec] = []

    # 3 direct Tin_Blank injections
    for _ in range(3):
        injs_c.append(InjectionSpec(sample_name="Tin_Blank", d_true=b_delta_c, is_blank=True))
        injs_n.append(InjectionSpec(sample_name="Tin_Blank", d_true=b_delta_n, is_blank=True))

    # Anchors (USGS40, USGS41a), Linearity/Control (IAEA-600 at 4 masses), and Unknown Soils
    sequence_entries = [
        # Anchors
        ("USGS40", -26.39, -4.52, 40.82, 9.52, 0.110),
        ("USGS40", -26.39, -4.52, 40.82, 9.52, 0.115),
        ("USGS40", -26.39, -4.52, 40.82, 9.52, 0.105),
        ("USGS41a", 36.55, 47.55, 40.82, 9.52, 0.110),
        ("USGS41a", 36.55, 47.55, 40.82, 9.52, 0.112),
        ("USGS41a", 36.55, 47.55, 40.82, 9.52, 0.108),
        # IAEA-600 across varying masses (creates wide area span for LinearityStage + trueness Control)
        ("IAEA-600", -27.771, 1.0, 49.48, 28.85, 0.045),
        ("IAEA-600", -27.771, 1.0, 49.48, 28.85, 0.080),
        ("IAEA-600", -27.771, 1.0, 49.48, 28.85, 0.120),
        ("IAEA-600", -27.771, 1.0, 49.48, 28.85, 0.160),
        # Environmental Soil samples
        ("Soil_Forest_01", -28.40, 3.20, 4.50, 0.35, 1.10),
        ("Soil_Forest_01", -28.40, 3.20, 4.50, 0.35, 1.15),
        ("Soil_Forest_01", -28.40, 3.20, 4.50, 0.35, 1.05),
        ("Soil_Estuary_02", -21.10, 8.60, 2.40, 0.24, 1.60),
        ("Soil_Estuary_02", -21.10, 8.60, 2.40, 0.24, 1.55),
        ("Soil_Estuary_02", -21.10, 8.60, 2.40, 0.24, 1.65),
    ]

    for sname, dc, dn, pct_c, pct_n, amt in sequence_entries:
        injs_c.append(InjectionSpec(sample_name=sname, d_true=dc, amount=amt, true_mass_pct=pct_c))
        injs_n.append(InjectionSpec(sample_name=sname, d_true=dn, amount=amt, true_mass_pct=pct_n))

    seq_c = simulate_sequence(
        SyntheticRunSpec(
            config=CARBON_13C,
            injections=injs_c,
            scale=ScaleDistortion(slope=1.015, intercept=-0.8),
            linearity=LinearityDistortion(slope=0.040, area_ref=22.0),
            blank=BlankDistortion(
                area=b_area_c,
                delta=b_delta_c,
                area_sd=0.03 if noise else 0.0,
                delta_sd=0.35 if noise else 0.0,
            ),
            elemental_k_factor=k_c,
            noise_sd=0.08 if noise else 0.0,
            amp_per_area=85.0,
            seed=seed,
        )
    )
    seq_n = simulate_sequence(
        SyntheticRunSpec(
            config=NITROGEN,
            injections=injs_n,
            scale=ScaleDistortion(slope=0.992, intercept=1.4),
            linearity=LinearityDistortion(slope=0.065, area_ref=6.0),
            blank=BlankDistortion(
                area=b_area_n,
                delta=b_delta_n,
                area_sd=0.02 if noise else 0.0,
                delta_sd=0.25 if noise else 0.0,
            ),
            elemental_k_factor=k_n,
            noise_sd=0.10 if noise else 0.0,
            amp_per_area=120.0,
            seed=seed + 10,
        )
    )

    metadata_df = pd.DataFrame(
        {
            "sample_name": ["Soil_Forest_01", "Soil_Estuary_02"],
            "Ecosystem": ["Forest", "Estuary"],
            "Depth_cm": [10, 5],
        }
    )
    true_cn_atomic = {
        "Soil_Forest_01": (4.50 / 0.35) * (14.0067 / 12.011),
        "Soil_Estuary_02": (2.40 / 0.24) * (14.0067 / 12.011),
    }
    return seq_c, seq_n, metadata_df, true_cn_atomic


def build_indirect_blank_york_scenario(
    mode: Literal["indirect_only", "quadratic", "bracketing"] = "indirect_only",
    noise: bool = False,
    seed: int = 42,
) -> SimulatedSequence:
    """
    Simulates NITROGEN sequences tailored for Ohlsson & Wallmark IndirectBlankStage,
    QuadraticDriftStage, or BracketingDriftStage combined with YorkLinear calibration.
    """
    if mode == "indirect_only":
        injs = [
            InjectionSpec("USGS40", -4.52, net_area=6.0),
            InjectionSpec("USGS40", -4.52, net_area=18.0),
            InjectionSpec("IAEA-N1", 0.4, net_area=8.0),
            InjectionSpec("IAEA-N1", 0.4, net_area=22.0),
            InjectionSpec("USGS41a", 47.55, net_area=7.0),
            InjectionSpec("USGS41a", 47.55, net_area=20.0),
            InjectionSpec("Unknown_IB_1", 11.20, net_area=9.5),
            InjectionSpec("Unknown_IB_1", 11.20, net_area=15.0),
            InjectionSpec("Unknown_IB_2", 24.80, net_area=12.0),
            InjectionSpec("Unknown_IB_2", 24.80, net_area=18.0),
        ]
        # Scale slope = 1.0 makes IndirectBlankStage exact (c = intercept = +1.25)
        return simulate_sequence(
            SyntheticRunSpec(
                config=NITROGEN,
                injections=injs,
                scale=ScaleDistortion(slope=1.0, intercept=1.25),
                blank=BlankDistortion(area=0.45, delta=-18.0),
                noise_sd=0.05 if noise else 0.0,
                seed=seed,
            )
        )

    if mode == "quadratic":
        # Spaced monitor IAEA-600 at rows 1, 5, 9, 13 around mean r_ref = 7.0
        injs = [
            InjectionSpec("IAEA-600", 1.0, net_area=20.0),  # r=1
            InjectionSpec("USGS40", -4.52, net_area=20.0),
            InjectionSpec("USGS40", -4.52, net_area=20.0),
            InjectionSpec("Unknown_Q1", 14.50, net_area=20.0),
            InjectionSpec("IAEA-600", 1.0, net_area=20.0),  # r=5
            InjectionSpec("IAEA-N1", 0.4, net_area=20.0),
            InjectionSpec("IAEA-N1", 0.4, net_area=20.0),
            InjectionSpec("Unknown_Q2", 28.40, net_area=20.0),
            InjectionSpec("IAEA-600", 1.0, net_area=20.0),  # r=9
            InjectionSpec("Unknown_Q1", 14.50, net_area=20.0),
            InjectionSpec("USGS41a", 47.55, net_area=20.0),
            InjectionSpec("USGS41a", 47.55, net_area=20.0),
            InjectionSpec("IAEA-600", 1.0, net_area=20.0),  # r=13
        ]
        return simulate_sequence(
            SyntheticRunSpec(
                config=NITROGEN,
                injections=injs,
                scale=ScaleDistortion(slope=0.988, intercept=2.10),
                drift=DriftDistortion(method="quadratic", slope=0.08, c2=0.012, r_ref=7.0),
                noise_sd=0.05 if noise else 0.0,
                seed=seed,
            )
        )

    if mode == "bracketing":
        # Three single-injection monitor checkpoints at rows 1, 7, 13 for exact knot recovery
        injs = [
            InjectionSpec("IAEA-600", 1.0, net_area=20.0),  # r=1 -> offset 0.0
            InjectionSpec("USGS40", -4.52, net_area=20.0),
            InjectionSpec("USGS40", -4.52, net_area=20.0),
            InjectionSpec("Unknown_B1", 9.80, net_area=20.0),
            InjectionSpec("Unknown_B2", 22.10, net_area=20.0),
            InjectionSpec("USGS41a", 47.55, net_area=20.0),
            InjectionSpec("IAEA-600", 1.0, net_area=20.0),  # r=7 -> offset +0.60
            InjectionSpec("IAEA-N1", 0.4, net_area=20.0),
            InjectionSpec("IAEA-N1", 0.4, net_area=20.0),
            InjectionSpec("Unknown_B1", 9.80, net_area=20.0),
            InjectionSpec("Unknown_B2", 22.10, net_area=20.0),
            InjectionSpec("USGS41a", 47.55, net_area=20.0),
            InjectionSpec("IAEA-600", 1.0, net_area=20.0),  # r=13 -> offset +0.30
        ]
        return simulate_sequence(
            SyntheticRunSpec(
                config=NITROGEN,
                injections=injs,
                scale=ScaleDistortion(slope=1.010, intercept=-1.50),
                drift=DriftDistortion(
                    method="bracketing",
                    knot_rows=(1.0, 7.0, 13.0),
                    knot_offsets=(0.0, 0.60, 0.30),
                ),
                noise_sd=0.05 if noise else 0.0,
                seed=seed,
            )
        )

    raise ValueError(f"Unsupported scenario mode: {mode}")


def build_sulfur_workflow_scenario(
    noise: bool = False,
    seed: int = 42,
) -> SimulatedSequence:
    """
    Simulates a bulk Sulfur (`SULFUR_34S`) EA-IRMS run vs. VCDT with certified anchors
    (`IAEA-S-1`, `IAEA-S-2`, `IAEA-S-3`), control (`IAEA-SO-5`), memory carryover, and `%S`.
    """
    k_s = 0.0025
    injs: List[InjectionSpec] = [
        # 5-injection contiguous blocks for MemoryStage
        *(InjectionSpec("IAEA-S-1", -0.30, amount=1.0, true_mass_pct=12.94) for _ in range(5)),
        *(InjectionSpec("IAEA-S-2", 22.62, amount=1.0, true_mass_pct=12.94) for _ in range(5)),
        *(InjectionSpec("IAEA-S-3", -32.49, amount=1.0, true_mass_pct=12.94) for _ in range(5)),
        *(InjectionSpec("IAEA-SO-5", 0.49, amount=1.0, true_mass_pct=13.74) for _ in range(5)),
        *(InjectionSpec("Pyrite_Ore_A", 8.40, amount=0.85, true_mass_pct=18.50) for _ in range(5)),
        *(InjectionSpec("Gypsum_B", -14.20, amount=1.20, true_mass_pct=16.20) for _ in range(5)),
    ]
    return simulate_sequence(
        SyntheticRunSpec(
            config=SULFUR_34S,
            injections=injs,
            scale=ScaleDistortion(slope=0.975, intercept=1.8),
            memory=MemoryDistortion(coefficients=(0.04, 0.01)),
            elemental_k_factor=k_s,
            noise_sd=0.15 if noise else 0.0,
            amp_per_area=80.0,
            seed=seed,
        )
    )


def build_longitudinal_qc_campaign(
    log_path: Path,
    n_baseline: int = 10,
    n_shifted: int = 12,
    true_value: float = 1.0,
    baseline_sd: float = 0.08,
    shift_sigma: float = 1.5,
    seed: int = 42,
) -> Tuple[QualityControlLog, Dict[str, Any]]:
    """
    Creates a longitudinal QC CSV log with `n_baseline` centered runs followed by
    `n_shifted` runs shifted by `shift_sigma * baseline_sd`.
    """
    rng = np.random.default_rng(seed)
    base_noise = rng.normal(0.0, baseline_sd * 0.25, size=n_baseline)
    base_noise = base_noise - np.mean(base_noise)
    base_vals = true_value + base_noise
    shift_vals = true_value + shift_sigma * baseline_sd + rng.normal(0.0, baseline_sd * 0.20, size=n_shifted)
    all_vals = np.concatenate([base_vals, shift_vals])

    n_total = len(all_vals)
    u_true = 0.04
    u_c = 0.05
    df = pd.DataFrame(
        {
            "timestamp": [f"2026-02-{i + 1:02d}T10:00:00" for i in range(n_total)],
            "filename": [f"batch_{i + 1:02d}.xls" for i in range(n_total)],
            "acquisition_date": [f"2026-02-{i + 1:02d}" for i in range(n_total)],
            "system_name": ["Nitrogen (N2)"] * n_total,
            "target_column": ["d15n"] * n_total,
            "scale": ["AIR-N2"] * n_total,
            "standard_name": ["IAEA-600"] * n_total,
            "true_value": [true_value] * n_total,
            "u_true": [u_true] * n_total,
            "measured_value": all_vals,
            "combined_uncertainty": [u_c] * n_total,
            "bias": all_vals - true_value,
            "en_score": np.abs(all_vals - true_value) / (2.0 * np.sqrt(u_c**2 + u_true**2)),
            "within_unc": np.abs(all_vals - true_value) <= (2.0 * np.sqrt(u_c**2 + u_true**2)),
        }
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(log_path, index=False)

    truth = {
        "n_baseline": n_baseline,
        "n_shifted": n_shifted,
        "true_value": true_value,
        "u_true": u_true,
        "baseline_sd": baseline_sd,
        "shift_sigma": shift_sigma,
        "measured_values": all_vals,
    }
    return QualityControlLog(str(log_path)), truth


def build_homogeneity_and_pt_scenario(
    n_units: int = 12,
    n_reps: int = 2,
    true_mean: float = -15.0,
    true_s_bb: float = 0.20,
    true_s_w: float = 0.04,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    Generates synthetic homogeneity ANOVA data, outlier test vectors (Cochran, Grubbs, Dixon Q),
    and an ISO 13528 proficiency testing round table with known classifications.
    """
    rng = np.random.default_rng(seed)
    unit_offsets = rng.normal(0.0, true_s_bb, size=n_units)
    within_noise = rng.normal(0.0, true_s_w, size=(n_units, n_reps))
    hom_matrix = true_mean + unit_offsets[:, None] + within_noise

    cochran_groups = np.array(
        [
            [10.0, 10.05, 9.95, 10.02],
            [10.1, 10.08, 10.12, 10.09],
            [10.0, 14.2, 5.8, 10.1],  # Flagged variance outlier at index 2
            [9.9, 9.94, 9.88, 9.91],
        ]
    )
    grubbs_values = np.array([-15.02, -14.98, -15.05, -14.95, -15.01, -9.20])  # Outlier at index 5
    dixon_values = np.array([10.0, 10.1, 10.05, 10.15, 12.60])  # Outlier at index 4

    pt_df = pd.DataFrame(
        {
            "sample_name": ["PT_Satisfactory", "PT_Questionable", "PT_Unsatisfactory"],
            "x_lab": [10.15, 10.45, 10.75],
            "x_pt": [10.00, 10.00, 10.00],
            "sigma_pt": [0.20, 0.20, 0.20],
            "u_lab": [0.10, 0.12, 0.14],
            "u_pt": [0.05, 0.06, 0.05],
        }
    )

    return {
        "homogeneity_matrix": hom_matrix,
        "true_mean": true_mean,
        "true_s_bb": true_s_bb,
        "true_s_w": true_s_w,
        "cochran_groups": cochran_groups,
        "cochran_outlier_idx": 2,
        "grubbs_values": grubbs_values,
        "grubbs_outlier_idx": 5,
        "dixon_values": dixon_values,
        "dixon_outlier_idx": 4,
        "pt_table": pt_df,
        "pt_expected_classes": ["satisfactory", "questionable", "unsatisfactory"],
    }
