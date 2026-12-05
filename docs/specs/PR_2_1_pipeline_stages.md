# Metrological Specification: Composable Pipeline Stages (`isotools/pipeline/`)

- **Slice ID:** `PR 2.1`
- **Target Branch:** `refactor/pipeline-stages`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Data Handling and Calibration Pipeline — strict canonical sequence of pre-calibration corrections prior to scale normalization.
- **GUM (JCGM 100:2008) & GUM-S1 (JCGM 101:2008):** Joint end-to-end propagation of pre-calibration model parameter uncertainties (`blank`, `linearity`, `drift`) across both anchor and sample replicates.

---

## 2. Mathematical Formulation & Uncertainty Convention

- **Canonical Order of Operations:** Stages execute deterministically in ascending `order` regardless of registration order:
  1. `MemoryStage` (`order = 10`) — Gröning sample-to-sample carryover correction
  2. `BlankStage` (`order = 20`) — mass-balance blank subtraction
  3. `LinearityStage` (`order = 30`) — signal intensity / peak area regression correction
  4. `DriftStage` (`order = 40`) — temporal sequence row regression correction
- **Joint End-to-End Kragten Propagation:** Each stage with `order > 10` exposes `PerturbationParam` items (`name`, `category`, `value`, `uncertainty`, `max_step`) and a vectorized `apply_with_params(values, summary_data, params)` hook. `Batch._compute_precalibration_uncertainties()` perturbs each parameter via central finite differences:

$$
\Delta y_i = \frac{f(\theta_0 + h_i e_i) - f(\theta_0 - h_i e_i)}{2} \times \frac{u_i}{h_i}
$$

and accumulates $\Delta y_i^2$ by `category` (`"blank"`, `"linearity"`, `"drift"`). When `max_step` is `None`, $h_i = u_i$ and the scaling factor equals $1$.

---

## 3. Public API & DataFrame Schema Contract

### `isotools/pipeline/base.py`
- `PerturbationParam(name: str, category: str, value: float, uncertainty: float, max_step: Optional[float] = None)`
- `CorrectionStage(ABC)`:
  - `name: str`, `order: int`, `output_columns: Tuple[str, ...] = ()`
  - `fit(self, batch: Any) -> CorrectionStage`
  - `apply(self, batch: Any) -> None`
  - `export_params(self) -> Dict[str, Any]`
  - `get_perturbation_params(self, summary_data: pd.DataFrame) -> List[PerturbationParam]`
  - `apply_with_params(self, values: np.ndarray, summary_data: pd.DataFrame, params: Dict[str, float]) -> np.ndarray`
  - `compute_legacy_uncertainty(self, group_df: pd.DataFrame, pre_stage_col: str, anchor_rows: pd.DataFrame) -> float`
  - `sync_batch_state(self, batch: Any) -> None`
  - `clear_batch_state(cls, batch: Any) -> None`

### Built-In Stages
- `MemoryStage(coefficients=None, max_injections=3)` (`isotools/pipeline/memory.py`) -> writes `d_memory_corrected`
- `BlankStage(blank_identifier, area_column=None)` (`isotools/pipeline/blank.py`) -> writes `area_net`, `d_blank_corrected`
- `LinearityStage(slope=None, substance_name=None, area_ref=None, area_column=None, slope_std_err=0.0)` (`isotools/pipeline/linearity.py`) -> writes `pre_linearity_working_value`, `d_linearity_corrected`
- `DriftStage(monitor_name)` (`isotools/pipeline/drift.py`) -> writes `pre_drift_working_value`, `d_drift_corrected`

### `Batch` Orchestrator (`isotools/core.py`)
- `batch.stages: Dict[str, CorrectionStage]`
- `batch.add_stage(stage: CorrectionStage) -> None` (atomic rollback on exception)
- `batch.remove_stage(name: str) -> None`

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Failed `add_stage()` restores the previous `batch.stages` mapping and recomputes `working_value` cleanly.
- `remove_stage(name)` clears intermediate columns and legacy `Batch` state flags (`blank_correction_applied`, etc.).
- Preserves non-positive net peak area warning (`area_net <= 0`), blank-row exclusion during `LinearityStage` reference area median, and `NaN` guards identically to `v0.1.0`.

---

## 5. Golden Reference Example

All four frozen golden pipelines in `tests/golden/test_golden_pipelines.py` (`water_2h`, `water_18o`, `nitrogen_twopoint_elemental`, `carbon_full_canonical`) must match `tests/golden/snapshots.json` within `1e-12` without modification.

---

## 6. Backward Compatibility & Deprecation Plan

- `Batch.apply_memory_correction()`, `apply_blank_correction()`, `apply_linearity_correction()`, and `apply_drift_correction()` remain unchanged public methods delegating to `add_stage()`.
- All `Batch` stage inspection attributes (`memory_info`, `blank_info`, `linearity_*`, `drift_*`, `*_correction_applied`) are kept synchronized by `sync_batch_state()` / `clear_batch_state()`.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `isotools/pipeline/` (`base.py`, `memory.py`, `blank.py`, `linearity.py`, `drift.py`, `__init__.py`) implemented with strict typing (`mypy`).
- [x] `Batch` delegates pre-calibration execution and joint Kragten perturbation to `batch.stages`.
- [x] Temporary `isotools.core` `mypy` override removed; `mypy isotools` passes with 0 errors.
- [x] `tests/test_pipeline.py` and untouched `tests/golden/` pass; `make check` exits 0.
