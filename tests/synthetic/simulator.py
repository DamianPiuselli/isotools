"""
Composable physics-based forward CF-IRMS simulator with ground-truth tracking.

Applies instrument effects in the exact reverse order of isotools' canonical inverse pipeline:
    True delta -> Scale -> Drift -> Linearity -> Blank Mixing -> Memory Carryover -> Noise -> Anomalies
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

from isotools.config import SystemConfig


@dataclass(frozen=True)
class InjectionSpec:
    """Specification for a single analytical injection (blank, monitor, anchor, control, or sample)."""

    sample_name: str
    d_true: float
    net_area: Optional[float] = None
    amount: Optional[float] = None
    true_mass_pct: Optional[float] = None
    is_blank: bool = False
    sample_id_2: Optional[str] = None
    comment: Optional[str] = None


@dataclass(frozen=True)
class ScaleDistortion:
    """Instrument calibration stretch and offset: d_scale = slope * d_true + intercept."""

    slope: float = 1.0
    intercept: float = 0.0


@dataclass(frozen=True)
class DriftDistortion:
    """Sequence drift model matching linear, quadratic, or piecewise bracketing inverse stages."""

    method: Literal["linear", "quadratic", "bracketing"] = "linear"
    slope: float = 0.0
    c2: float = 0.0
    r_ref: float = 0.0
    knot_rows: Tuple[float, ...] = ()
    knot_offsets: Tuple[float, ...] = ()


@dataclass(frozen=True)
class LinearityDistortion:
    """Peak-area / signal-intensity linearity dependence relative to `area_ref`."""

    slope: float = 0.0
    area_ref: float = 20.0


@dataclass(frozen=True)
class BlankDistortion:
    """Mass-balance blank contamination model (constant or noisy blank capsule)."""

    area: float = 0.0
    delta: float = 0.0
    area_sd: float = 0.0
    delta_sd: float = 0.0


@dataclass(frozen=True)
class MemoryDistortion:
    """Gröning injection-to-injection carryover coefficients [m_1, m_2, ...]."""

    coefficients: Tuple[float, ...] = ()


@dataclass(frozen=True)
class AnomalySpec:
    """Injected analytical failure mode at a 1-based sequence row."""

    row: int
    kind: Literal["delta_spike", "low_amplitude", "area_multiplier", "missing_peak"]
    value: Optional[float] = None
    factor: Optional[float] = None


@dataclass
class SyntheticRunSpec:
    """Full parameter specification for simulating a single CF-IRMS sequence."""

    config: SystemConfig
    injections: Sequence[InjectionSpec]
    scale: ScaleDistortion = field(default_factory=ScaleDistortion)
    drift: Optional[DriftDistortion] = None
    linearity: Optional[LinearityDistortion] = None
    blank: Optional[BlankDistortion] = None
    memory: Optional[MemoryDistortion] = None
    elemental_k_factor: Optional[float] = None
    noise_sd: float = 0.0
    area_noise_rel: float = 0.0
    amp_per_area: float = 100.0
    anomalies: Sequence[AnomalySpec] = field(default_factory=tuple)
    seed: Optional[int] = None
    acquisition_date: str = "08/19/2026"


@dataclass
class SimulatedSequence:
    """Simulated sequence paired with vendor/canonical emitters and exact ground truth."""

    raw_df: pd.DataFrame
    isodat_df: pd.DataFrame
    ground_truth: Dict[str, Any]
    config: SystemConfig
    missing_peak_rows: Tuple[int, ...] = ()

    def to_dataframe(self) -> pd.DataFrame:
        """Returns a copy of the canonical internal DataFrame for `Batch.from_dataframe()`."""
        return self.raw_df.copy()

    def to_csv(
        self,
        path: Union[str, Path],
        sep: str = ",",
        use_isodat_headers: bool = False,
    ) -> Path:
        """Writes the simulated sequence as a CSV/TSV file for `Batch` / `CsvReader` ingestion."""
        out_path = Path(path)
        df = self.isodat_df if use_isodat_headers else self.raw_df
        df.to_csv(out_path, sep=sep, index=False)
        return out_path

    def to_isodat_excel(
        self,
        path: Union[str, Path],
        sheet_name: str = "Sheet1",
        include_ref_peaks: bool = True,
    ) -> Path:
        """
        Writes an Isodat-formatted `.xlsx` file. When `include_ref_peaks=True`, adds
        reference-gas `Peak Nr = 1` rows and omits the sample peak row on `missing_peak`
        anomalies so `IsodatReader`'s peak filter and missing-peak checks are exercised.
        """
        out_path = Path(path)
        if not include_ref_peaks:
            self.isodat_df.to_excel(out_path, sheet_name=sheet_name, index=False)
            return out_path

        peak_col = _reverse_column_name(self.config, "peak_nr") or "Peak Nr"
        target_col = _reverse_column_name(self.config, self.config.target_column) or self.config.target_column
        amp_col = (
            _reverse_column_name(self.config, self.config.amplitude_column) if self.config.amplitude_column else None
        )
        row_col = _reverse_column_name(self.config, "row") or "Row"

        missing_set = set(self.missing_peak_rows)
        expanded_rows: List[Dict[str, Any]] = []
        for _, rec in self.isodat_df.iterrows():
            rec_dict = rec.to_dict()
            ref_row = dict(rec_dict)
            ref_row[peak_col] = 1
            ref_row[target_col] = 0.0
            if amp_col and amp_col in ref_row:
                ref_row[amp_col] = 3000.0
            expanded_rows.append(ref_row)

            row_num = int(rec_dict[row_col])
            if row_num not in missing_set:
                expanded_rows.append(rec_dict)

        pd.DataFrame(expanded_rows).to_excel(out_path, sheet_name=sheet_name, index=False)
        return out_path


def _reverse_column_name(config: SystemConfig, internal_name: str) -> Optional[str]:
    """Returns the first vendor column header mapped to `internal_name` in `config.column_mapping`."""
    for vendor_col, mapped in config.column_mapping.items():
        if mapped == internal_name:
            return vendor_col
    return None


def _compute_drift_offset(drift: Optional[DriftDistortion], row_num: float) -> float:
    if drift is None:
        return 0.0
    if drift.method == "linear":
        return drift.slope * (row_num - drift.r_ref)
    if drift.method == "quadratic":
        dr = row_num - drift.r_ref
        return drift.slope * dr + drift.c2 * (dr**2)
    if drift.method == "bracketing":
        return float(np.interp(row_num, drift.knot_rows, drift.knot_offsets))
    raise ValueError(f"Unsupported drift method: {drift.method}")


def simulate_sequence(spec: SyntheticRunSpec) -> SimulatedSequence:
    """
    Simulates a complete CF-IRMS sequence from known ground-truth values using the exact
    forward physical model matching `isotools`'s canonical inverse correction pipeline.
    """
    rng = np.random.default_rng(spec.seed)
    cfg = spec.config
    target_col = cfg.target_column
    amp_col = cfg.amplitude_column or "amp_28"
    suffix = amp_col.split("_")[-1] if "_" in amp_col else "all"
    area_col = f"area_{suffix}"
    sample_peak_nr = cfg.sample_peak_nr if cfg.sample_peak_nr is not None else 2

    anomalies_by_row: Dict[int, List[AnomalySpec]] = {}
    for anom in spec.anomalies:
        anomalies_by_row.setdefault(anom.row, []).append(anom)

    n = len(spec.injections)
    if n == 0:
        raise ValueError("SyntheticRunSpec.injections cannot be empty.")

    row_nums = list(range(1, n + 1))
    areas_net = np.zeros(n, dtype=float)
    areas_raw = np.zeros(n, dtype=float)
    pre_mem_deltas = np.zeros(n, dtype=float)

    blank_area_mean = spec.blank.area if spec.blank is not None else 0.0
    blank_delta_mean = spec.blank.delta if spec.blank is not None else 0.0

    # 1. Compute areas & pre-memory deltas: Scale -> Drift -> Linearity -> Blank
    for idx, inj in enumerate(spec.injections):
        r_num = float(row_nums[idx])
        if inj.is_blank:
            a_blk_i = blank_area_mean
            if spec.blank is not None and spec.blank.area_sd > 0:
                a_blk_i = max(1e-6, a_blk_i + float(rng.normal(0.0, spec.blank.area_sd)))
            d_blk_i = blank_delta_mean
            if spec.blank is not None and spec.blank.delta_sd > 0:
                d_blk_i = d_blk_i + float(rng.normal(0.0, spec.blank.delta_sd))
            areas_net[idx] = 0.0
            areas_raw[idx] = a_blk_i
            pre_mem_deltas[idx] = d_blk_i
            continue

        if inj.net_area is not None:
            a_net = float(inj.net_area)
        elif inj.amount is not None and inj.true_mass_pct is not None and spec.elemental_k_factor:
            a_net = (float(inj.amount) * float(inj.true_mass_pct) / 100.0) / float(spec.elemental_k_factor)
        else:
            a_net = 20.0

        if spec.area_noise_rel > 0:
            a_net = max(1e-6, a_net * (1.0 + float(rng.normal(0.0, spec.area_noise_rel))))

        a_raw = a_net + blank_area_mean
        areas_net[idx] = a_net
        areas_raw[idx] = a_raw

        d_val = spec.scale.slope * inj.d_true + spec.scale.intercept
        d_val += _compute_drift_offset(spec.drift, r_num)
        if spec.linearity is not None:
            d_val += spec.linearity.slope * (a_raw - spec.linearity.area_ref)
        if spec.blank is not None and blank_area_mean > 0.0:
            d_val = (a_net * d_val + blank_area_mean * blank_delta_mean) / a_raw

        pre_mem_deltas[idx] = d_val

    # 2. Forward Gröning memory carryover across contiguous identical-sample blocks
    meas_deltas = pre_mem_deltas.copy()
    if spec.memory is not None and spec.memory.coefficients:
        coeffs = spec.memory.coefficients
        blocks: List[List[int]] = []
        current_block: List[int] = [0]
        for idx in range(1, n):
            if spec.injections[idx].sample_name == spec.injections[idx - 1].sample_name:
                current_block.append(idx)
            else:
                blocks.append(current_block)
                current_block = [idx]
        blocks.append(current_block)

        prev_final: Optional[float] = None
        for blk in blocks:
            if prev_final is not None:
                for j, idx in enumerate(blk):
                    if j < len(coeffs) and 0.0 < coeffs[j] < 1.0 and not spec.injections[idx].is_blank:
                        m_j = coeffs[j]
                        meas_deltas[idx] = (1.0 - m_j) * pre_mem_deltas[idx] + m_j * prev_final
            tail = blk[-min(2, len(blk)) :]
            prev_final = float(np.mean(pre_mem_deltas[tail]))

    # 3. Noise + Amplitudes + Anomalies
    amps = areas_raw * spec.amp_per_area
    missing_rows: List[int] = []

    for idx, inj in enumerate(spec.injections):
        r_num = row_nums[idx]
        if not inj.is_blank and spec.noise_sd > 0:
            meas_deltas[idx] += float(rng.normal(0.0, spec.noise_sd))

        for anom in anomalies_by_row.get(r_num, []):
            if anom.kind == "delta_spike":
                meas_deltas[idx] = anom.value if anom.value is not None else meas_deltas[idx] + 30.0
            elif anom.kind == "low_amplitude":
                amps[idx] = anom.value if anom.value is not None else 40.0
            elif anom.kind == "area_multiplier":
                fac = anom.factor if anom.factor is not None else 2.5
                areas_raw[idx] *= fac
                amps[idx] *= fac
            elif anom.kind == "missing_peak":
                missing_rows.append(r_num)

    # 4. Assemble canonical raw_df and vendor-header isodat_df
    has_amounts = any(inj.amount is not None for inj in spec.injections)
    has_id2 = any(inj.sample_id_2 is not None for inj in spec.injections)
    has_comment = any(inj.comment is not None for inj in spec.injections)

    raw_rows: List[Dict[str, Any]] = []
    for idx, inj in enumerate(spec.injections):
        rec: Dict[str, Any] = {
            "row": row_nums[idx],
            "sample_name": inj.sample_name,
            "peak_nr": sample_peak_nr,
            target_col: float(meas_deltas[idx]),
            amp_col: float(amps[idx]),
            area_col: float(areas_raw[idx]),
        }
        if has_amounts:
            rec["amount"] = inj.amount
        if has_id2:
            rec["sample_id_2"] = inj.sample_id_2
        if has_comment:
            rec["comment"] = inj.comment
        raw_rows.append(rec)

    raw_df = pd.DataFrame(raw_rows)

    isodat_rows: List[Dict[str, Any]] = []
    for idx, rec in enumerate(raw_rows):
        iso_rec: Dict[str, Any] = {}
        for internal_col, val in rec.items():
            vendor_col = _reverse_column_name(cfg, internal_col) or internal_col
            iso_rec[vendor_col] = val
        iso_rec["Date"] = spec.acquisition_date
        iso_rec["Time"] = f"{10 + idx // 60:02d}:{idx % 60:02d}:00"
        isodat_rows.append(iso_rec)
    isodat_df = pd.DataFrame(isodat_rows)

    samples_truth: Dict[str, Dict[str, Any]] = {}
    for inj in spec.injections:
        if not inj.is_blank and inj.sample_name not in samples_truth:
            samples_truth[inj.sample_name] = {
                "d_true": inj.d_true,
                "true_mass_pct": inj.true_mass_pct,
            }

    ground_truth: Dict[str, Any] = {
        "samples": samples_truth,
        "scale": {"slope": spec.scale.slope, "intercept": spec.scale.intercept},
        "drift": spec.drift,
        "linearity": spec.linearity,
        "blank": spec.blank,
        "memory": spec.memory,
        "elemental_k_factor": spec.elemental_k_factor,
        "noise_sd": spec.noise_sd,
        "anomaly_rows": sorted({a.row for a in spec.anomalies}),
        "missing_peak_rows": tuple(sorted(set(missing_rows))),
    }

    return SimulatedSequence(
        raw_df=raw_df,
        isodat_df=isodat_df,
        ground_truth=ground_truth,
        config=cfg,
        missing_peak_rows=tuple(sorted(set(missing_rows))),
    )
