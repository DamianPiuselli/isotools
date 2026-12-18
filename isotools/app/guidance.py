"""
Pure-Python guidance, tooltips, glossaries, templates, and guardrail helpers
for the interactive CF-IRMS workbench (zero Streamlit dependency).
"""

from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from ..standards import DEFAULT_STANDARDS, scales_compatible

AUTHOR_NAME: str = "Damian Piuselli"
AUTHOR_EMAIL: str = "damianpiuselli@gmail.com"
GITHUB_PROFILE_URL: str = "https://github.com/DamianPiuselli"
GITHUB_REPO_URL: str = "https://github.com/DamianPiuselli/isotools"
GITHUB_ISSUES_URL: str = "https://github.com/DamianPiuselli/isotools/issues"

FIELD_HELP: Dict[str, str] = {
    # --- Sidebar ---
    "sequence_upload": (
        "Upload a raw spectrometer export (.xlsx, .xls, .csv, .tsv, or .txt). "
        "All parsing and calibration run 100% locally in Python; files never leave your device."
    ),
    "excel_sheet": (
        "Choose which worksheet tab inside the Excel workbook holds the sequence table "
        "(for example, '18O.wke' or 'Sheet1')."
    ),
    "lab_profile_upload": (
        "Optional TOML file defining your laboratory's in-house working standards, method precision (1σ), "
        "blank identifier, column mappings, and report branding."
    ),
    "recipe_upload": (
        "Restore a previously exported *_recipe.toml file to replay identical exclusions, pre-calibration "
        "stages, anchors, and calibration settings on this sequence."
    ),
    "demo_nitrogen_ea": (
        "Load a synthetic EA-IRMS δ15N run with empty-capsule blanks, varying-area linearity, drift, %N, "
        "and a deliberate replicate flyer on row 13."
    ),
    "demo_water_o18": (
        "Load a synthetic TC/EA liquid-water δ18O run (VSMOW-SLAP) with 5-injection vial blocks, memory "
        "carryover, and first-k exclusion."
    ),
    "demo_carbonate_gasbench": (
        "Load a synthetic GasBench-II carbonate δ18O run (VPDB) featuring 2 preamble rows, non-Isodat headers, "
        "and 5 peaks per vial (target Peak 5)."
    ),
    "reset_home": (
        "Clear the current sequence and return to the landing page to upload a new file or launch another demo."
    ),
    # --- Tab 0: Method & Import ---
    "technique": (
        "Select the analytical inlet/preparation mode. This adjusts default hints and highlights which "
        "pre-calibration cues (Memory, Blank, Linearity, Drift) are typically relevant."
    ),
    "system_key": (
        "Select the target isotope ratio being calibrated in this sequence, or choose 'Custom Analyte…' "
        "for non-standard delta columns."
    ),
    "scale": (
        "International reference scale (e.g., AIR-N2, VPDB, VSMOW-SLAP, VCDT). Certified standards are "
        "filtered strictly to compatible scales so VPDB carbonate and VSMOW-SLAP water anchors cannot mix."
    ),
    "custom_analyte_name": "Human-readable display name for your custom isotope system (shown in headers and charts).",
    "custom_target_column": (
        "Lowercase internal column identifier used for the calibrated result column (e.g., 'd_custom' -> 'corrected_d_custom')."
    ),
    "custom_element_symbol": (
        "Optional chemical symbol (e.g., C, N, S) used when labeling elemental % composition calibration."
    ),
    "header_row": (
        "0-based row index of the column header line: 0 = row 1 in Excel. Increase this if your file has "
        "instrument metadata or preamble lines above the table headers."
    ),
    "delimiter": (
        "Field separator for text exports (Auto detects comma, semicolon, or tab). Disabled for Excel workbooks."
    ),
    "decimal": ("Decimal mark in text exports. Choose ',' for European locale CSVs where numbers look like '-24,812'."),
    "vendor_preset": (
        "Synonym dictionary used during column auto-detection (Thermo Isodat, Elementar ionOS, Sercon Callisto, "
        "or Generic). You can still override any column manually below."
    ),
    "auto_detect_btn": ("Re-scan the file to infer the delimiter, header row, and column role mappings automatically."),
    "col_sample_name": (
        "Required. Column identifying each injection (samples, standards, and blanks, e.g., 'Identifier 1' or 'Sample')."
    ),
    "col_raw_delta": ("Required. Column containing the uncalibrated machine delta value (‰) for this isotope system."),
    "col_row": (
        "Optional. Sequential injection index used for drift regression and exclusion tracking. If omitted, "
        "sequential 1..N row numbers are synthesized automatically."
    ),
    "col_peak_nr": (
        "Optional. Peak or component number column used when multi-peak files (e.g., reference gas pulses + "
        "sample CO2) require filtering to the sample peak."
    ),
    "col_area": (
        "Optional. Integrated peak area (e.g., V s). Enables blank correction, signal linearity, %Element "
        "calibration, and peak-area anomaly alerts."
    ),
    "col_amplitude": (
        "Optional. Peak signal height/amplitude (e.g., mV). Enables signal triage plots and amplitude-drop alerts."
    ),
    "col_amount": (
        "Optional. Weighed sample mass (e.g., mg). Enables indirect varying-mass blank regression, weighed "
        "response-factor alerts, and %Element calibration."
    ),
    "col_comment": "Optional. Operator comment or vial note column preserved for audit context.",
    "peak_filter_mode": (
        "'System preset' keeps the default Isodat sample peak; 'Specific peak(s)' filters to selected values "
        "below (e.g., GasBench Peak 5); 'No filter' treats every row as a valid injection."
    ),
    "peak_filter_values": (
        "Select which peak/component value(s) represent the sample measurement rather than flush or reference pulses."
    ),
    "peak_col_value": "Distinct peak/component identifier found in the mapped peak column.",
    "peak_col_count": "Number of rows in the raw file matching this peak value.",
    "peak_col_median_amp": "Median signal amplitude for this peak (helpful to distinguish sample peaks from reference pulses).",
    "peak_col_samples": "Example sample names appearing with this peak value.",
    "rm_name": "Canonical name of the in-house working reference material as written in your sequence (or matched via Aliases).",
    "rm_d_true": "Certified or consensus true delta value in per mil (‰) on the active reference scale.",
    "rm_u_true": (
        "Strict 1σ (k = 1) standard uncertainty in ‰ — NOT 2σ / 95% expanded U. If a certificate lists U (k = 2), divide by 2."
    ),
    "rm_scale": "Reference scale for this material (e.g., AIR-N2, VPDB, VSMOW-SLAP, VCDT).",
    "rm_aliases": "Comma-separated alternative names used in raw run tables that should resolve to this material.",
    "rm_mass_fraction": (
        "Certified elemental weight percent on a 0–100 scale (e.g., enter 9.52 for 9.52% N, NOT 0.0952). "
        "Used for %Element calibration."
    ),
    "rm_u_mass_fraction": "Strict 1σ (k = 1) standard uncertainty on %Element (in wt% units, 0–100 scale).",
    "profile_lab_name": "Laboratory name embedded in the exported LabProfile.toml and standalone HTML reports.",
    "profile_method_precision": (
        "Long-term 1σ (k = 1) instrument repeatability in ‰ for this method. Acts as the minimum floor for "
        "measurement uncertainty and scales action-cue significance thresholds."
    ),
    "download_lab_profile": (
        "Download a reusable LabProfile.toml capturing your working standards, method precision, ingestion layout, "
        "and column mapping for future batches."
    ),
    # --- Tab 1: Triage & Exclusions ---
    "kpi_total_inj": "Total injections remaining after peak/component filtering.",
    "kpi_included_inj": "Valid injections currently included in pre-calibration, calibration, and reporting.",
    "kpi_excluded_inj": "Injections flagged as excluded (non-destructive; retained in audit logs and recipe.toml).",
    "kpi_active_alerts": "Automated diagnostic alerts (missing peaks, amplitude/area anomalies, or replicate flyers) on included rows.",
    "first_k_input": (
        "Number of initial injections to drop per contiguous sample/standard block (common in water TC/EA runs "
        "to discard memory carryover)."
    ),
    "btn_exclude_first_k": "Non-destructively exclude the first k injections of every contiguous block.",
    "btn_exclude_alerted": "Add all currently alerted row numbers to the exclusion list.",
    "btn_reset_exclusions": "Clear all manual row exclusions and first-k block exclusions.",
    "triage_excluded": "Check to exclude this injection from calculations (non-destructive).",
    "triage_row": "Sequential injection row number.",
    "triage_sample": "Raw sample or standard identifier from the sequence.",
    "triage_raw_delta": "Uncalibrated raw delta measurement (‰) prior to pre-calibration corrections.",
    "triage_signal": "Peak amplitude/intensity used for signal-drop and saturation screening.",
    "triage_area": "Integrated peak area used for blank, linearity, and elemental calibration.",
    "triage_amount": "Weighed sample mass (used for %Element and response-factor checks).",
    # --- Tab 2: Pre-Calibration ---
    "memory_enable": "Apply Gröning sequential carryover correction using the coefficients below (or auto-estimated values).",
    "memory_max_inj": "Maximum number of consecutive injections per block used to estimate/correct carryover.",
    "memory_coeffs_text": (
        "Optional comma-separated carryover fractions m1, m2, ... between 0 and 1 (e.g., 0.05, 0.02). "
        "Leave blank to estimate automatically from contiguous standard transitions."
    ),
    "blank_mode": (
        "Off: no blank subtraction. Direct: mass-balance subtraction using measured blank capsules/vials. "
        "Indirect: 1/Area regression across ≥2 standards run at varying masses."
    ),
    "blank_identifier": "Sample name (or substring) identifying empty-capsule or procedural blank injections.",
    "indirect_blank_stds": (
        "Select ≥2 distinct reference materials measured across varying masses/areas for 1/Area indirect blank regression."
    ),
    "linearity_mode": (
        "Inferred: estimate δ vs. area slope from a substance run at varying intensities in this batch. "
        "Manual: enter a previously characterized slope and 1σ standard error."
    ),
    "linearity_substance": "Repeated material measured across a range of peak areas to quantify intensity-dependent δ bias.",
    "linearity_slope": "Linearity sensitivity in ‰ per area unit (applied relative to reference area).",
    "linearity_slope_se": "1σ standard error of the transferred linearity slope (propagated into the uncertainty budget).",
    "linearity_enable": "Apply peak-area linearity normalization before drift correction and scale calibration.",
    "drift_monitor": "Repeated standard injected across the sequence to track temporal baseline drift.",
    "drift_method": (
        "Linear: OLS trend over row order. Bracketing: piecewise linear interpolation between consecutive monitor "
        "blocks. Quadratic: 2nd-order polynomial over row order."
    ),
    "drift_enable": "Apply temporal sequence drift correction prior to scale normalization.",
    # --- Tab 3: Calibration & QA/QC ---
    "anchors": (
        "Primary/secondary standards with known certified values used to fit the scale normalization curve "
        "(select ≥2 spanning your sample range, or 1 for SinglePointOffset)."
    ),
    "controls": (
        "Independent check standards treated as unknowns to evaluate trueness (|E_n| ≤ 1.0). "
        "Avoid reusing an Anchor as a QC Control."
    ),
    "drift_monitors": "Standards registered as temporal drift monitors for diagnostic tracking and recipe export.",
    "rm_status": "Whether the material resolved from the built-in international registry or your custom/profile table.",
    "rm_alias_of": "Optional: copy certified values and aliases from an existing compatible standard.",
    "strategy": (
        "Mathematical model mapping measured working deltas to the international scale. "
        "WLS and York propagate anchor uncertainties directly during fitting; all strategies use Kragten for budgets."
    ),
    "use_method_precision": (
        "OFF (recommended): uses max(SEM, σ_method / √n) with σ_method fallback when n = 1. "
        "ON: ignores within-run replicate scatter and forces σ_method / √n for all groups."
    ),
    "elemental_enabled": (
        "Calibrate elemental weight percent (%C, %N, or %S) from peak area per unit mass using standards with "
        "certified %Element values."
    ),
    "meta_csv": (
        "Optional CSV containing sample-level metadata (must include a matching sample identifier column) "
        "to merge into final Excel and HTML reports."
    ),
    "kpi_slope": "Calibration curve slope (measured δ vs. certified δ; ideal IRMS stretcher ≈ 1.0).",
    "kpi_intercept": "Calibration curve intercept in ‰.",
    "kpi_r2": "Coefficient of determination (R²) across anchor replicate means.",
    "qaqc_status": "Pass when |E_n| ≤ 1.0 (measured value agrees with certified value within combined k=2 uncertainty).",
    "qaqc_true": "Certified δ value of the control standard (‰).",
    "qaqc_u_cert": "Certified 1σ (k = 1) standard uncertainty of the control standard (‰).",
    "qaqc_measured": "Calibrated mean δ value obtained for the control standard (‰).",
    "qaqc_uc": "Combined 1σ (k = 1) uncertainty of the calibrated control result (‰).",
    "qaqc_bias": "Measured minus certified δ value (‰).",
    "qaqc_en": (
        "ISO Guide 33 normalized error: |Bias| / (2 × √(u_c² + u_cert²)). Values ≤ 1.0 indicate satisfactory "
        "trueness within 95% expanded uncertainty."
    ),
    # --- Tab 4: Results & Uncertainty ---
    "kpi_groups": "Number of distinct sample/standard groups reported in the calibrated summary.",
    "kpi_med_uc": "Median combined standard uncertainty u_c (k = 1, 1σ) across all reported groups.",
    "kpi_med_u_exp": "Median 95% expanded uncertainty U = k × u_c (via Welch-Satterthwaite effective DoF).",
    "res_delta": "Final scale-normalized δ value (‰) averaged across included replicates.",
    "res_uc": "Combined standard uncertainty u_c (k = 1, 1σ, ‰) via joint Kragten propagation across all active stages.",
    "res_u_exp": "Expanded uncertainty U = k × u_c (~95% confidence, ‰) using Student-t coverage factor k.",
    "res_k": "Student-t coverage factor for ~95% confidence derived from Welch-Satterthwaite effective degrees of freedom.",
    "res_dof": "Welch-Satterthwaite effective degrees of freedom (ν_eff); ∞ indicates large-sample normal regime.",
    "res_n": "Number of included replicate injections in this group.",
    "bgt_measurement": "Share of combined variance from sample replicate repeatability / method precision floor.",
    "bgt_anchors": "Share of combined variance from anchor measurement scatter and certified anchor uncertainties.",
    "bgt_blank": "Share of combined variance from blank area/delta or indirect blank regression uncertainty.",
    "bgt_linearity": "Share of combined variance from intensity-linearity slope uncertainty.",
    "bgt_drift": "Share of combined variance from temporal drift parameter uncertainty.",
    "mc_distribution": (
        "Normal samples Gaussian errors; Student-t uses finite degrees of freedom for heavier-tailed small-N intervals."
    ),
    "mc_run_btn": "Run 5,000 GUM Supplement 1 vectorized trials across all active stages to cross-check Kragten u_c.",
    # --- Tab 5: Export & Recipe ---
    "audit_notes": "Free-text justification for exclusions, correction choices, or anomalies saved inside recipe.toml.",
    "offline_html": "Embed Plotly JavaScript inside the HTML file (~3.5 MB larger, works completely offline without internet).",
    "include_logo": "Include the laboratory badge logo in the standalone HTML report header.",
    "dl_recipe": "Download a deterministic TOML recipe capturing every ingestion, exclusion, stage, and calibration choice.",
    "dl_excel": (
        "Download a 6-sheet ISO/IEC 17025 Excel workbook (Results, QAQC, Uncertainty_Budget, Alerts, Replicates, "
        "Parameters) with unrounded values."
    ),
    "dl_html": "Download a self-contained interactive Plotly HTML report for sharing or archival.",
    "dl_template_csv": (
        "Download a minimal, ready-to-run EA-IRMS δ15N CSV file demonstrating the expected headers and standard names."
    ),
}

STRATEGY_DESCRIPTIONS: Dict[str, str] = {
    "TwoPointLinear": (
        "Exact two-anchor affine normalization (requires 2 anchors). Recommended default when two well-characterized "
        "anchors bracket your sample range."
    ),
    "MultiPointLinear": (
        "Unweighted ordinary least-squares fit across ≥ 2 anchors (evaluates χ² lack-of-fit alert when ≥ 3 anchors are used)."
    ),
    "WeightedLinear": (
        "Weighted least-squares (WLS) weighting each anchor by 1 / (u_meas² + u_cert²). Ideal when anchors have "
        "unequal precision or certificate uncertainties."
    ),
    "YorkLinear": (
        "York (2004) errors-in-variables regression propagating both anchor measurement SEM (y) and certified "
        "uncertainty u_true (x) into the slope and intercept."
    ),
    "SinglePointOffset": (
        "Zero-slope additive shift using 1 anchor (assumes scale contraction/stretching factor = 1.0). Use only "
        "when a single standard is available."
    ),
}

DRIFT_MODEL_DESCRIPTIONS: Dict[str, str] = {
    "linear": "Fits a single straight trend across all monitor injections vs. row order (best for steady instrumental drift).",
    "bracketing": "Piecewise linear interpolation between consecutive monitor blocks (best for non-monotonic or step drift).",
    "quadratic": "Fits a 2nd-order polynomial vs. row order (requires ≥ 4 monitor injections across ≥ 3 rows).",
}

BLANK_MODE_DESCRIPTIONS: Dict[str, str] = {
    "none": "No blank correction applied.",
    "direct": "Mass-balance subtraction using measured blank peak area and δ from empty capsules or procedural blanks.",
    "indirect": "Infers blank size and δ from a δ vs. 1/Area regression across ≥ 2 standards weighed at varying masses.",
}

WORKFLOW_STEPS: List[Dict[str, str]] = [
    {
        "step": "0. Method & import",
        "icon": ":material/tune:",
        "title": "0. Method & import",
        "summary": "Pick technique, isotope & scale, verify headers/column mapping, pick sample peaks, and define working standards.",
    },
    {
        "step": "1. Triage & exclusions",
        "icon": ":material/checklist:",
        "title": "1. Triage & exclusions",
        "summary": "Inspect amplitude/area alerts, drop first-k vial injections, and toggle bad runs non-destructively.",
    },
    {
        "step": "2. Pre-calibration",
        "icon": ":material/auto_fix_high:",
        "title": "2. Pre-calibration",
        "summary": "Follow statistical action cues to apply Memory, Blank, Linearity, and Drift corrections in canonical order.",
    },
    {
        "step": "3. Calibration & QA/QC",
        "icon": ":material/straighten:",
        "title": "3. Calibration & QA/QC",
        "summary": "Assign Anchors and QC Controls, choose a normalization strategy (OLS/WLS/York), and verify |E_n| ≤ 1.0.",
    },
    {
        "step": "4. Results & uncertainty",
        "icon": ":material/analytics:",
        "title": "4. Results & uncertainty",
        "summary": "Review calibrated means, Kragten u_c, Welch-Satterthwaite expanded U, variance budgets, and Monte Carlo checks.",
    },
    {
        "step": "5. Export & recipe",
        "icon": ":material/download:",
        "title": "5. Export & recipe",
        "summary": "Record audit notes and download ISO 17025 Excel workbooks, standalone HTML dashboards, and recipe.toml.",
    },
]

DEMO_CARDS_META: Dict[str, Dict[str, Any]] = {
    "nitrogen_ea": {
        "title": "EA-IRMS δ15N",
        "icon": ":material/air:",
        "badges": [("EA-IRMS · AIR-N2", "blue"), ("Blank · Linearity · Drift · %N", "gray")],
        "summary": (
            "Combustion nitrogen run with empty-capsule blanks, varying-area linearity, spaced drift monitor, "
            "and elemental %N calibration."
        ),
        "highlights": "Showcases: Row 13 replicate flyer triage & full 5-component Kragten budget.",
        "button_label": "Load EA δ15N demo",
        "button_key": "hero_demo_n",
        "help_key": "demo_nitrogen_ea",
    },
    "water_o18": {
        "title": "TC/EA water δ18O",
        "icon": ":material/water_drop:",
        "badges": [("TC/EA · VSMOW-SLAP", "blue"), ("First-k · Memory · Drift", "gray")],
        "summary": (
            "Pyrolysis liquid-water run on VSMOW-SLAP with 5-injection vial blocks, 5.5% carryover, and GISP "
            "trueness verification."
        ),
        "highlights": "Showcases: First-k injection exclusion vs. Gröning memory carryover cues.",
        "button_label": "Load water δ18O demo",
        "button_key": "hero_demo_o",
        "help_key": "demo_water_o18",
    },
    "carbonate_gasbench": {
        "title": "GasBench carbonate δ18O",
        "icon": ":material/bubble_chart:",
        "badges": [("GasBench · VPDB", "blue"), ("Preamble · Peak 5 · Drift", "gray")],
        "summary": (
            "Carbonate equilibration CSV with 2 preamble lines, non-Isodat headers, 5 peaks per vial, and "
            "NBS19/NBS18 anchors."
        ),
        "highlights": "Showcases: Visual Peak 5 selection, header-row auto-detection & VPDB scale filtering.",
        "button_label": "Load carbonate demo",
        "button_key": "hero_demo_carb",
        "help_key": "demo_carbonate_gasbench",
    },
}

EXPECTED_COLUMNS_GUIDE: List[Dict[str, str]] = [
    {
        "Role": "Sample Name",
        "Requirement": "Required",
        "Typical Headers": "Identifier 1, Sample, Sample ID, Name",
        "Enables": "Grouping replicates, matching standards, and identifying blanks.",
    },
    {
        "Role": "Raw δ Value",
        "Requirement": "Required",
        "Typical Headers": "d 15N/14N, d 13C/12C, d 18O/16O, d13C_raw",
        "Enables": "All pre-calibration corrections, calibration, and uncertainty propagation.",
    },
    {
        "Role": "Row / Run Order",
        "Requirement": "Optional (auto-synthesized 1..N)",
        "Typical Headers": "Row, Run, Index, Order, #",
        "Enables": "Temporal drift regression and row-level exclusion tracking.",
    },
    {
        "Role": "Peak Nr / Component",
        "Requirement": "Optional",
        "Typical Headers": "Peak Nr, Peak, Component, Species",
        "Enables": "Filtering multi-peak files (e.g., GasBench flush vs. sample CO2 peak).",
    },
    {
        "Role": "Peak Area",
        "Requirement": "Optional",
        "Typical Headers": "Area All, Area 28, Area 44, Peak Area",
        "Enables": "Blank correction, signal linearity, %Element calibration, and area alerts.",
    },
    {
        "Role": "Signal / Amplitude",
        "Requirement": "Optional",
        "Typical Headers": "Ampl 28, Ampl 44, Height, Signal",
        "Enables": "Signal triage scatter plot and partial/dropped-peak alerts.",
    },
    {
        "Role": "Sample Mass / Amount",
        "Requirement": "Optional",
        "Typical Headers": "Amount, Weight, Mass",
        "Enables": "Indirect (1/Area) blank, weighed response-factor checks, and %Element.",
    },
]

GLOSSARY_ENTRIES: List[Dict[str, str]] = [
    {
        "term": "1σ (k = 1) vs. 2σ",
        "definition": (
            "All standard uncertainties (u_true, method precision, u_c) are entered and stored at k = 1 (1σ). "
            "If a certificate reports expanded 95% uncertainty (k = 2), divide by 2 before entering."
        ),
    },
    {
        "term": "Combined uncertainty (u_c)",
        "definition": (
            "1σ uncertainty computed by joint Kragten numerical differentiation across sample repeatability, "
            "anchor uncertainties, and active Blank/Linearity/Drift stage parameters."
        ),
    },
    {
        "term": "Expanded U (95%) & Eff. DoF (ν_eff)",
        "definition": (
            "U = k × u_c, where the coverage factor k comes from the two-tailed 95% Student-t quantile at "
            "the Welch-Satterthwaite effective degrees of freedom ν_eff."
        ),
    },
    {
        "term": "|E_n| score (QA/QC Trueness)",
        "definition": (
            "|Bias| / (2 × √(u_c² + u_cert²)) per ISO Guide 33. A control standard passes when |E_n| ≤ 1.0."
        ),
    },
    {
        "term": "Direct vs. Indirect Blank",
        "definition": (
            "Direct subtracts measured empty-capsule/blank peak areas via mass balance. Indirect estimates "
            "the blank from a δ vs. 1/Area regression across ≥ 2 standards run at varying masses."
        ),
    },
    {
        "term": "First-k exclusion vs. Memory (Gröning)",
        "definition": (
            "Both address inter-sample carryover. First-k drops the initial injections of each block; "
            "Gröning memory models carryover mathematically from those transition injections (do not enable both)."
        ),
    },
    {
        "term": "York vs. OLS / WLS calibration",
        "definition": (
            "TwoPointLinear/MultiPointLinear use unweighted OLS; WeightedLinear weights by total anchor variance; "
            "YorkLinear fits errors-in-variables accounting for both measured SEM (y) and certified u_true (x)."
        ),
    },
    {
        "term": "LabProfile.toml vs. recipe.toml",
        "definition": (
            "LabProfile.toml stores reusable laboratory defaults (in-house standards, precision, column maps). "
            "recipe.toml records every decision for one specific batch so it can be re-executed identically."
        ),
    },
]


def build_template_csv_bytes() -> bytes:
    """
    Generates a clean, ready-to-run starter EA-IRMS δ15N CSV template demonstrating
    the expected Isodat-compatible headers, blanks, standards, and unknown samples.
    """
    rows = [
        ("Tin_Blank", 2, 0.0, -3.50, 0.42, 45.0),
        ("Tin_Blank", 2, 0.0, -3.45, 0.44, 47.0),
        ("USGS40", 2, 0.25, -4.92, 12.10, 1320.0),
        ("USGS40", 2, 0.25, -4.88, 12.05, 1315.0),
        ("USGS41a", 2, 0.25, 47.18, 12.15, 1325.0),
        ("USGS41a", 2, 0.25, 47.22, 12.08, 1318.0),
        ("IAEA-600", 2, 0.15, 0.62, 21.80, 2380.0),
        ("IAEA-600", 2, 0.15, 0.65, 21.75, 2375.0),
        ("Sample_01", 2, 1.80, 4.12, 14.20, 1550.0),
        ("Sample_01", 2, 1.82, 4.18, 14.35, 1565.0),
        ("Sample_01", 2, 1.79, 4.15, 14.15, 1545.0),
    ]
    df = pd.DataFrame(
        [
            {
                "Row": idx,
                "Identifier 1": name,
                "Peak Nr": peak,
                "Amount": amt,
                "d 15N/14N": d_val,
                "Area 28": area,
                "Ampl 28": ampl,
            }
            for idx, (name, peak, amt, d_val, area, ampl) in enumerate(rows, start=1)
        ]
    )
    return df.to_csv(index=False).encode("utf-8")


def build_builtin_standards_catalog_df(
    target_column: Optional[str] = None,
    scale: Optional[str] = None,
) -> pd.DataFrame:
    """
    Returns a read-only reference DataFrame of certified international Reference Materials
    from `DEFAULT_STANDARDS`, optionally filtered by `target_column` and compatible `scale`.
    """
    cols = [
        "Material",
        "Isotope",
        "Scale",
        "d_true (‰)",
        "u_true (1σ, ‰)",
        "Category",
        "Matrix",
        "%Element",
        "Aliases",
        "Citation",
    ]
    rows: List[Dict[str, Any]] = []
    req_tc = target_column.strip().lower() if target_column else None
    req_scale = scale.strip() if scale else None

    for std in DEFAULT_STANDARDS:
        if req_tc and std.target_column.strip().lower() != req_tc:
            continue
        if req_scale and not scales_compatible(std.scale, req_scale):
            continue
        rows.append(
            {
                "Material": std.name,
                "Isotope": std.target_column,
                "Scale": std.scale or "",
                "d_true (‰)": float(std.d_true),
                "u_true (1σ, ‰)": float(std.u_true),
                "Category": (std.category or "").title(),
                "Matrix": std.matrix or "",
                "%Element": float(std.mass_fraction) if std.mass_fraction is not None else np.nan,
                "Aliases": ", ".join(std.aliases),
                "Citation": std.citation or "",
            }
        )

    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows, columns=cols)
    return df.sort_values(["Isotope", "Scale", "d_true (‰)", "Material"]).reset_index(drop=True)


def check_workflow_guardrails(
    *,
    strategy: str,
    anchors: Sequence[str],
    controls: Sequence[str],
    exclude_first_k: Optional[int],
    memory_enabled: bool,
) -> Dict[str, List[str]]:
    """
    Evaluates non-blocking workflow guardrails so analysts catch configuration conflicts
    or anchor/strategy mismatches early.
    """
    precal_warnings: List[str] = []
    cal_warnings: List[str] = []

    if memory_enabled and exclude_first_k is not None and int(exclude_first_k) >= 1:
        precal_warnings.append(
            "Both First-k exclusion (Tab 1) and Memory correction (Stage 0b) are active. "
            "Dropping first injections removes the inter-vial transitions that Gröning's memory model uses; "
            "typically choose one or the other."
        )

    anc_clean = [a.strip() for a in anchors if str(a).strip()]
    ctrl_clean = [c.strip() for c in controls if str(c).strip()]
    overlap = sorted({a for a in anc_clean if a.lower() in {c.lower() for c in ctrl_clean}})
    if overlap:
        cal_warnings.append(
            f"Standard(s) {', '.join(overlap)} appear in both Calibration Anchors and QC Controls. "
            "Use independent standards as QC Controls so trueness (|E_n|) is not evaluated on a fitted anchor."
        )

    n_anc = len(anc_clean)
    if strategy == "TwoPointLinear" and n_anc > 0 and n_anc != 2:
        cal_warnings.append(
            f"TwoPointLinear requires exactly 2 Calibration Anchors (currently {n_anc} selected). "
            "Select 2 anchors or switch to MultiPointLinear, WeightedLinear, or YorkLinear."
        )
    elif strategy == "SinglePointOffset" and n_anc > 1:
        cal_warnings.append(
            f"SinglePointOffset expects 1 Calibration Anchor (currently {n_anc} selected). "
            "Switch to TwoPointLinear/MultiPointLinear for two- or multi-anchor scale stretching."
        )
    elif strategy in {"MultiPointLinear", "WeightedLinear", "YorkLinear"} and 0 < n_anc < 2:
        cal_warnings.append(
            f"{strategy} requires at least 2 Calibration Anchors (currently {n_anc} selected). "
            "Add another anchor or switch to SinglePointOffset."
        )

    return {"precal": precal_warnings, "calibration": cal_warnings}


def summarize_mc_vs_kragten(batch: Any, mc_df: pd.DataFrame) -> Optional[Dict[str, float]]:
    """
    Compares GUM-S1 Monte Carlo standard deviations (`mc_std`) against Kragten
    combined uncertainties (`combined_uncertainty`) across matching sample groups.
    """
    if batch is None or getattr(batch, "summary", None) is None or mc_df is None or mc_df.empty:
        return None
    if "mc_std" not in mc_df.columns:
        return None

    rep = batch.get_report(round_decimals=None)
    if "combined_uncertainty" not in rep.columns or rep.empty:
        return None

    joined = rep[["combined_uncertainty"]].join(mc_df[["mc_std"]], how="inner").dropna()
    if joined.empty:
        return None

    abs_diff = (joined["mc_std"] - joined["combined_uncertainty"]).abs()
    denom = joined["combined_uncertainty"].replace(0.0, np.nan)
    rel_diff_pct = (abs_diff / denom * 100.0).dropna()

    return {
        "n_groups": float(len(joined)),
        "max_abs_diff_uc": float(abs_diff.max()),
        "median_abs_diff_uc": float(abs_diff.median()),
        "max_rel_diff_pct": float(rel_diff_pct.max()) if not rel_diff_pct.empty else 0.0,
    }


def build_export_readiness_summary(
    batch: Any,
    recipe: Any,
    processed_ok: bool,
    active_profile: Optional[Any],
) -> List[Dict[str, str]]:
    """
    Builds a concise pre-export ISO 17025 audit summary checklist for Tab 5.
    """
    if batch is None or recipe is None:
        return []

    total_n = len(batch.replicates) if not batch.replicates.empty else 0
    excl_n = int(batch.replicates["excluded"].sum()) if "excluded" in batch.replicates.columns else 0
    valid_n = total_n - excl_n

    stages: List[str] = []
    if recipe.memory_enabled:
        stages.append("Memory")
    if recipe.blank_mode != "none":
        stages.append(f"Blank ({recipe.blank_mode})")
    if recipe.linearity_enabled:
        stages.append(f"Linearity ({recipe.linearity_mode})")
    if recipe.drift_enabled:
        stages.append(f"Drift ({recipe.drift_method})")
    stages_text = ", ".join(stages) if stages else "None (raw working values)"

    if processed_ok and getattr(batch, "strategy", None) is not None:
        cal_status = "Ready"
        cal_detail = f"{recipe.strategy} · R² = {float(batch.strategy.r_squared):.5f} · {len(batch.anchors)} anchor(s)"
    else:
        cal_status = "Pending"
        cal_detail = "Complete anchor selection & calibration in Tab 3 to enable Excel/HTML exports."

    qc_status = "Not run"
    qc_detail = "No QC control standards configured."
    if processed_ok:
        try:
            qaqc_df = batch.get_qaqc(round_decimals=None)
            if not qaqc_df.empty and "Within_Unc" in qaqc_df.columns:
                n_pass = int(qaqc_df["Within_Unc"].astype(bool).sum())
                n_tot = len(qaqc_df)
                qc_status = "Pass" if n_pass == n_tot else "Check failures"
                qc_detail = f"{n_pass}/{n_tot} control(s) within |E_n| ≤ 1.0"
        except Exception:
            pass

    n_alerts = len(batch.alerts) if getattr(batch, "alerts", None) is not None else 0
    notes_txt = str(getattr(recipe, "notes", "") or "").strip()

    return [
        {
            "Audit Item": "Sequence & Exclusions",
            "Status": "Ready" if valid_n > 0 else "Empty",
            "Details": f"{batch.filename} · {valid_n}/{total_n} valid injections ({excl_n} excluded)",
        },
        {
            "Audit Item": "Pre-calibration Stages",
            "Status": "Configured",
            "Details": stages_text,
        },
        {
            "Audit Item": "Scale Calibration",
            "Status": cal_status,
            "Details": cal_detail,
        },
        {
            "Audit Item": "QC Controls (|E_n|)",
            "Status": qc_status,
            "Details": qc_detail,
        },
        {
            "Audit Item": "Diagnostic Alerts",
            "Status": "Clear" if n_alerts == 0 else f"{n_alerts} alert(s)",
            "Details": "0 active alerts" if n_alerts == 0 else "Review Alerts sheet / Tab 1 & Tab 3 tables.",
        },
        {
            "Audit Item": "Lab Profile",
            "Status": "Loaded" if active_profile is not None else "Session default",
            "Details": active_profile.name if active_profile is not None else "No external LabProfile.toml attached",
        },
        {
            "Audit Item": "Analyst Audit Notes",
            "Status": "Recorded" if notes_txt else "Optional / Blank",
            "Details": notes_txt[:90] + ("…" if len(notes_txt) > 90 else "")
            if notes_txt
            else "Add justification above if rows were excluded or overridden.",
        },
    ]
