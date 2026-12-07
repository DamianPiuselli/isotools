# Metrological Specification: Indirect (Varying-Mass) Blank & Bracketing / Quadratic Drift

- **Slice ID:** `PR 2.2`
- **Target Branch:** `feat/indirect-blank-and-drift`
- **Status:** Approved
- **Author / Date:** `isotools` / `2026-12-05`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Blank correction via varying-mass reference material analysis (Ohlsson & Wallmark, 1999) and temporal drift correction models (bracketing interpolation and non-linear / polynomial drift).
- **GUM (JCGM 100:2008):** Delta-method variance propagation for derived blank parameters ($A_{\text{blk}}, \delta_{\text{blk}}$) and joint end-to-end Kragten perturbation across anchor and sample replicates.

---

## 2. Mathematical Formulation & Uncertainty Convention

### Indirect (Varying-Mass) Blank (`IndirectBlankStage`)
For reference material measurements $i = 1 \dots n$ spanning $\ge 2$ distinct certified values $T_i$ and varying peak areas $A_i$, with raw-to-true affine instrument scale $(m, c)$ ($\delta_{\text{true,raw}} = c + m T_i$):

$$
\delta_i = c + m T_i + \theta_1 \frac{1}{A_i} + \theta_2 \left(-\frac{T_i}{A_i}\right)
$$

where $\theta_2 = m A_{\text{blk}}$ and $\theta_1 = A_{\text{blk}}(\delta_{\text{blk}} - c)$. Ordinary least squares yields $\hat\beta = [\hat c, \hat m, \hat\theta_1, \hat\theta_2]$ and covariance $\Sigma_\beta = s^2 (X^T X)^{-1}$ with $s^2 = \text{RSS}/(n - 4)$:

$$
\hat A_{\text{blk}} = \frac{\hat\theta_2}{\hat m}, \qquad \hat\delta_{\text{blk}} = \hat c + \frac{\hat\theta_1}{\hat A_{\text{blk}}}
$$

The $2 \times 2$ parameter covariance $\Sigma_{\text{blk}} = J \Sigma_\beta J^T$ (via the exact Jacobian $J = \partial(A_{\text{blk}}, \delta_{\text{blk}})/\partial\beta$) captures the correlation between $\hat A_{\text{blk}}$ and $\hat\delta_{\text{blk}}$ in joint Kragten and Monte Carlo propagation. Blank subtraction then proceeds identically to direct `BlankStage`:

$$
A_{\text{net}} = A_{\text{raw}} - \hat A_{\text{blk}}, \qquad \delta_{\text{corr}} = \frac{A_{\text{raw}}\delta_{\text{raw}} - \hat A_{\text{blk}}\hat\delta_{\text{blk}}}{A_{\text{net}}}
$$

### Bracketing Drift (`BracketingDriftStage`)
Monitor blocks $k = 0 \dots K-1$ ($K \ge 2$) at mean rows $\bar r_k$ and mean working values $\bar y_k$ define a piecewise-linear drift offset anchored at $\bar y_0$:

$$
\delta_{\text{corr}}(r) = \delta_{\text{pre}}(r) - \left(\text{interp}(r; \bar r_0 \dots \bar r_{K-1}, \bar y_0 \dots \bar y_{K-1}) - \bar y_0\right)
$$

Each block mean $\bar y_k$ is exposed as a `PerturbationParam` with its block SEM $u_k$.

### Quadratic Drift (`QuadraticDriftStage`)
Across $n \ge 4$ valid monitor injections centered at $r_0 = \bar r_{\text{mon}}$:

$$
y(r) = c_0 + c_1 (r - r_0) + c_2 (r - r_0)^2, \qquad \delta_{\text{corr}}(r) = \delta_{\text{pre}}(r) - \left[c_1 (r - r_0) + c_2 (r - r_0)^2\right]
$$

Parameters $c_1, c_2$ and their OLS standard errors are propagated jointly via Kragten.

---

## 3. Public API & DataFrame Schema Contract

- `IndirectBlankStage(standards: Sequence[str | ReferenceMaterial], area_column: Optional[str] = None)` (`order = 20`)
- `BracketingDriftStage(monitor_name: str)` (`order = 40`)
- `QuadraticDriftStage(monitor_name: str)` (`order = 40`)
- `Batch.apply_indirect_blank_correction(self, standards: Sequence[str | ReferenceMaterial], area_column: Optional[str] = None) -> None`
- `Batch.apply_drift_correction(self, monitor_name: str, method: str = "linear") -> None` (`"linear" | "bracketing" | "quadratic"`)

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- `IndirectBlankStage`: raises `ValueError` if fewer than 4 matching rows, fewer than 2 distinct `d_true` values, rank $\lt 4$ (e.g., constant area), zero scale slope $|\hat m| \lt 10^{-12}$, or estimated $\hat A_{\text{blk}} \le 0$.
- `BracketingDriftStage`: raises `ValueError` if fewer than 2 distinct monitor blocks exist or block rows are not strictly increasing.
- `QuadraticDriftStage`: raises `ValueError` if fewer than 4 valid monitor injections or fewer than 3 distinct row values exist.

---

## 5. Golden Reference Example

Synthetic varying-mass standard run with known $A_{\text{blk}} = 2.5$, $\delta_{\text{blk}} = -26.0\ \text{‰}$, machine offset $c = -1.2\ \text{‰}$ across two standards (`USGS40_C` and `IAEA-CH-6`) at multiple peak areas recovers $\hat A_{\text{blk}} = 2.5$ and $\hat\delta_{\text{blk}} = -26.0$ within `1e-9`.

---

## 6. Backward Compatibility & Deprecation Plan

- Purely additive stages; `Batch.apply_drift_correction(monitor_name)` defaults to `method="linear"`, preserving exact `v0.1.0` behavior.

---

## 7. Acceptance Criteria

- [x] Spec written against `docs/specs/TEMPLATE.md`.
- [x] `IndirectBlankStage`, `BracketingDriftStage`, `QuadraticDriftStage` implemented with strict typing (`mypy`).
- [x] `Batch` helpers and exports wired cleanly.
- [x] `tests/test_indirect_blank_and_drift.py` and untouched `tests/golden/` pass; `make check` exits 0.
