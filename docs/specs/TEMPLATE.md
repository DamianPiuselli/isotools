# Metrological Specification: [Title]

- **Slice ID:** `PR X.Y`
- **Target Branch:** `feat/<slice-name>` (or `refactor/<slice-name>`)
- **Status:** Draft | Approved | Implemented
- **Author / Date:** `<name>` / `YYYY-MM-DD`

---

## 1. References & Standards

- **FIRMS Good Practice Guide (3rd Ed., 2025):** Chapter / Section / Equation reference
- **GUM / ISO:** JCGM 100:2008 / JCGM 101:2008 (GUM-S1) / ISO 13528 / ISO Guide 33 (as applicable)
- **IUPAC / IAEA / USGS Certificates:** Exact reference material citations and $1\sigma$ uncertainties

---

## 2. Mathematical Formulation & Uncertainty Convention

- **Internal Convention:** All uncertainties stored and propagated internally are $1\sigma$ ($k = 1$) standard uncertainties. Expanded uncertainties ($U = k \cdot u_c$) are computed only at output/reporting boundaries.
- **Equations:**

$$
y = f(x_1, x_2, \dots, x_n)
$$

- **Uncertainty Propagation Hook:** Describe how this method participates in joint end-to-end Kragten perturbation and/or GUM-S1 Monte Carlo propagation (e.g., `CorrectionStage.apply_with_params` or `CalibrationStrategy.predict_from_anchor_means`).

---

## 3. Public API & DataFrame Schema Contract

- **Module / Classes / Functions:** Exact signatures with Python 3.10+ type annotations.
- **New or Modified Columns:** Exact DataFrame column names, units, and dtypes (preserving raw measurements non-destructively).
- **Parameters / Audit Metadata:** Keys exported to Excel `Parameters` sheet and HTML reports.

---

## 4. Edge Cases, Guards & Diagnostic Alerts

- Minimum sample/replicate counts ($n = 1$, $n = 2$, zero variance, `NaN` handling).
- Validation failures and descriptive exception types (`ValueError`, `KeyError`).
- Any `batch.alerts` diagnostic warnings emitted (never silently inflating $u_c$ for lack-of-fit).

---

## 5. Golden Reference Example

Provide at least one hand-verified or published worked example (exact numeric inputs $\rightarrow$ expected outputs to full floating-point precision) to be encoded directly as a deterministic unit/golden test.

| Input | Value |
|---|---|
| `...` | `...` |

Expected output: `...`

---

## 6. Backward Compatibility & Deprecation Plan

- Impact on existing `v0.1.0` public APIs, defaults, or `tests/golden/`.
- Any `DeprecationWarning` shims retained through `v0.x` (removed in `v1.0`).

---

## 7. Acceptance Criteria

- [ ] Spec reviewed against FIRMS GPG (3rd Ed.) and GUM conventions.
- [ ] Implementation added in target module(s) with full type annotations.
- [ ] Unit tests + golden reference test pass.
- [ ] Existing `tests/golden/` suite passes unchanged (within `1e-12`).
- [ ] `make check` (`ruff`, `mypy`, `pytest`) passes with 0 errors.
