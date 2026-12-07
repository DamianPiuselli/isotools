# Showcase 04 — Bulk Sulfur ($\delta^{34}\text{S}$ vs. VCDT) Workflow

Demonstrates bulk $\delta^{34}\text{S}$ processing using `SULFUR_34S` (`m/z 64/66`, `VCDT` scale), certified international sulfur reference materials (`IAEA-S-1`, `IAEA-S-2`, `IAEA-S-3`, `IAEA-SO-5`), memory carryover compensation (`MemoryStage`), `%S` weight-percent elemental calibration (`weight_pct_S`), and inverse-variance `WeightedLinear` regression.

## Run

```bash
uv run python examples/sulfur_vcdt_workflow/run_showcase.py
```
