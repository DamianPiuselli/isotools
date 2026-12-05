---
name: isotools-dev-workflow
description: >-
  Developer workflow for extending and maintaining the isotools codebase across
  v1.0 PR slices (Steps 1-3). Enforces spec-first FIRMS 3rd Edition alignment,
  v1.0 architectural invariants, golden numerical regression protection, and
  automated quality checks (make check).
---

# `isotools` Developer & Metrology Workflow Skill

Use this skill whenever **modifying, refactoring, or extending the `isotools` library** (not for running routine lab analyses—use `isotools-data-processing` for those).

## Vertical-Slice PR Workflow

1. **Select Slice & Create Branch**
   - Pick the next unblocked slice from [`BACKLOG.md`](../../BACKLOG.md).
   - Create a dedicated branch from `main` matching the backlog slice (e.g., `feat/standards-and-lab-profiles`, `refactor/pipeline-stages`).
   - Do not bundle unrelated slices into one PR.

2. **Spec First (`docs/specs/`)**
   - Before writing any new FIRMS mathematical method, calibration model, uncertainty estimator, or public schema change, write or review its 1-page spec in `docs/specs/` using [`docs/specs/TEMPLATE.md`](../../docs/specs/TEMPLATE.md).
   - Pin exact equations, $1\sigma$ ($k=1$) internal conventions, column names, edge cases, and at least one hand-verified or published worked example.

3. **Respect v1.0 Architectural Invariants**
   - **No monolith bloat:** Once `isotools/pipeline/` exists (PR 2.1), never add new pre-calibration math directly inside `Batch`; implement a composable `CorrectionStage`.
   - **International-only core standards:** `DEFAULT_STANDARDS` in `isotools/standards.py` holds only certified primary/secondary reference materials (IAEA/USGS/NIST/IUPAC) with verified $1\sigma$ uncertainties and citations. Lab-specific working standards, peak numbers, method precisions, blank names, and logos belong in external TOML `LabProfile` files.
   - **Backward compatibility through `v0.x`:** Keep deprecated `v0.1.0` aliases/shims functional with `DeprecationWarning` until `v1.0`.
   - **Strict typing on new modules:** All modules under `isotools.profiles`, `isotools.readers`, `isotools.pipeline`, and `isotools.metrology` must have full type annotations (`disallow_untyped_defs = true`, `no_implicit_optional = true` in `pyproject.toml`).

4. **Test & Protect Golden Outputs**
   - Add unit tests in `tests/` covering normal behavior, edge cases ($n=1$, `NaN`, zero variance), and the spec's worked reference example.
   - Never break `tests/golden/test_golden_pipelines.py` unless an intentional, explicitly documented bug fix changes an output.

5. **Sync Reporting & Documentation**
   - Expose new parameters, metrics, and uncertainty columns cleanly in `isotools/reporting/excel.py` and `isotools/reporting/html.py` when relevant.
   - Update `docs/`, `BACKLOG.md`, and `file_structure.md` to reflect completed slices and new modules.

6. **Verify Everything Before Finishing**
   - Run `make check` (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy isotools`, `uv run pytest`).
   - All checks must exit `0` with no unapproved skips.
