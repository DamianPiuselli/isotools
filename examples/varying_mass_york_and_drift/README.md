# Showcase 03 — Varying-Mass Indirect Blank, Quadratic Drift & York (2004) Calibration

Demonstrates FIRMS 3rd Edition expanded regression workflows in `isotools`:
- `IndirectBlankStage` (Ohlsson & Wallmark, 1999) estimating blank area $A_{\text{blk}}$ and $\delta_{\text{blk}}$ from varying-mass standards when empty capsules are unavailable
- `QuadraticDriftStage` fitting centered polynomial drift $c_1 \Delta r + c_2 \Delta r^2$
- `YorkLinear` (York et al., 2004 errors-in-variables calibration jointly weighting anchor SEM and certified $u_{\text{true}}$) vs. OLS `MultiPointLinear`
- Automated Principle of Identical Treatment (`check_pit_matrix_alerts`) warning across mixed organic/inorganic anchors

## Run

```bash
uv run python examples/varying_mass_york_and_drift/run_showcase.py
```
