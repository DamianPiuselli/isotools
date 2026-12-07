```text
isotools/
├── .agents/
│   └── skills/
│       ├── isotools-data-processing/
│       │   └── SKILL.md          # Agent CF-IRMS data-processing runbook
│       └── isotools-dev-workflow/
│           └── SKILL.md          # Agent library development & FIRMS PR workflow
├── .github/
│   └── workflows/
│       ├── main.yml            # CI test runner (pytest across Python 3.10–3.13)
│       ├── lint.yml            # CI lint & typecheck (ruff + mypy)
│       └── pages.yml           # Build & deploy zero-install stlite WASM workbench
├── .streamlit/
│   └── config.toml             # Lab Bench Light workbench theme configuration
├── docs/                       # Conceptual, mathematical & spec documentation
│   ├── specs/
│   │   ├── PR_1_1_standards_and_lab_profiles.md
│   │   ├── PR_1_2_pluggable_readers.md
│   │   ├── PR_1_3_sulfur_d34s.md
│   │   ├── PR_2_1_pipeline_stages.md
│   │   ├── PR_2_2_indirect_blank_and_drift.md
│   │   ├── PR_2_3_weighted_york_and_pit.md
│   │   ├── PR_3_1_expanded_and_mc_uncertainty.md
│   │   ├── PR_3_2_homogeneity_and_outliers.md
│   │   ├── PR_3_3_westgard_cusum_pt.md
│   │   ├── PR_4_1_interactive_workbench_and_recipes.md
│   │   ├── PR_4_2_flexible_cfirms_ingestion.md
│   │   └── TEMPLATE.md         # 1-page FIRMS/GUM metrological spec template
│   ├── calibration_and_uncertainty.md
│   ├── concepts_and_workflow.md
│   ├── firms_compliance_matrix.md
│   ├── lab_profiles_and_readers.md
│   ├── managing_standards.md
│   ├── migration_v0_to_v1.md
│   ├── qaqc_and_metrology.md
│   └── recipes_and_api_reference.md
├── examples/
│   ├── README.md               # Showcase gallery & runner instructions
│   ├── dual_isotope_water/     # Showcase 01: Dual-isotope water (2H / 18O + d-excess)
│   │   ├── README.md
│   │   ├── generate_synthetic_water_data.py
│   │   ├── process_and_report_water.py
│   │   ├── synthetic_water_sequence.xlsx
│   │   ├── Synthetic_Water_2H_Report.html
│   │   ├── Synthetic_Water_2H_Report.xlsx
│   │   ├── Synthetic_Water_18O_Report.html
│   │   ├── Synthetic_Water_18O_Report.xlsx
│   │   └── Synthetic_Water_Dual_Isotope_Report.html
│   ├── longitudinal_qaqc_and_metrology/  # Showcase 05: Shewhart/Westgard/CUSUM/Nordtest/ANOVA/PT
│   │   ├── README.md
│   │   ├── run_showcase.py
│   │   ├── qc_campaign_log.csv
│   │   ├── QAQC_Shewhart_Dashboard.html
│   │   ├── QAQC_CUSUM_Dashboard.html
│   │   └── Metrology_QAQC_Report.xlsx
│   ├── profiles/               # External TOML LabProfile examples & branding assets
│   │   ├── assets/
│   │   │   └── isologo_lih.jpg
│   │   ├── example_lab_profile.toml
│   │   └── lih_profile.toml
│   ├── solid_ea_cn_stoichiometry/       # Showcase 02: Solid EA 13C/15N, %C/%N, atomic C/N & MC
│   │   ├── README.md
│   │   ├── run_showcase.py
│   │   ├── solid_ea_carbon.csv
│   │   ├── solid_ea_nitrogen.csv
│   │   ├── Solid_EA_13C_Report.xlsx
│   │   ├── Solid_EA_15N_Report.xlsx
│   │   └── Solid_EA_Dual_CN_Report.html
│   ├── sulfur_vcdt_workflow/            # Showcase 04: Bulk 34S vs VCDT, memory, %S, WeightedLinear
│   │   ├── README.md
│   │   ├── run_showcase.py
│   │   ├── sulfur_vcdt_sequence.csv
│   │   ├── Sulfur_34S_Report.xlsx
│   │   └── Sulfur_34S_Report.html
│   └── varying_mass_york_and_drift/     # Showcase 03: IndirectBlankStage, QuadraticDrift, YorkLinear
│       ├── README.md
│       ├── run_showcase.py
│       ├── Indirect_York_15N_Report.xlsx
│       └── Indirect_York_15N_Report.html
├── isotools/                   # Main package source
│   ├── __init__.py
│   ├── app/                    # Interactive Streamlit / stlite WASM analyst workbench
│   │   ├── __init__.py
│   │   ├── assets/
│   │   │   └── isologo_lih.png # Optimized LIH logo for sidebar header
│   │   ├── cli.py              # `isotools-app` local launcher
│   │   ├── helpers.py          # Pure-Python cues, Plotly figures, byte I/O, demos
│   │   └── streamlit_app.py    # Guided 6-tab CF-IRMS workbench UI (incl. Method & Column Mapper)
│   ├── core.py                 # The 'Batch' controller & canonical CF-IRMS pipeline
│   ├── config.py               # System configurations (NITROGEN, WATER_H, WATER_O, CARBON_13C, CARBONATE_O, SULFUR_34S)
│   ├── diagnostics.py          # Automated outlier, area/amplitude, and extrapolation diagnostics
│   ├── elemental.py            # Elemental composition (%C/%N) calibration stage
│   ├── metrology/              # FIRMS 3rd Ed. expanded, MC, and top-down metrology helpers
│   │   ├── __init__.py
│   │   ├── homogeneity.py
│   │   ├── pt.py
│   │   └── uncertainty.py
│   ├── models.py               # Data classes (ReferenceMaterial)
│   ├── pipeline/               # Composable CF-IRMS pre-calibration correction stages
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── blank.py
│   │   ├── drift.py
│   │   ├── linearity.py
│   │   └── memory.py
│   ├── plotting.py             # Matplotlib drift and calibration diagnostic plots
│   ├── profiles/               # External TOML LabProfile, IngestionSpec & RunRecipe loaders
│   │   ├── __init__.py
│   │   ├── ingestion.py        # Vendor presets, header/delimiter detection, peak & column mapping
│   │   ├── profile.py
│   │   └── recipe.py
│   ├── qaqc_log.py             # Long-term QA/QC CSV logger & Shewhart control charts
│   ├── readers/                # Pluggable sequence readers (Isodat Excel, CSV/TSV, DataFrame)
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── csv_reader.py
│   │   ├── dataframe.py
│   │   └── isodat.py
│   ├── standards.py            # Registry of certified international RMs & v0.x shims
│   ├── reporting/              # Export and visualization modules
│   │   ├── __init__.py
│   │   ├── excel.py            # Multi-sheet Excel exporter (Results, QAQC, Uncertainty_Budget, Alerts, Replicates, Parameters)
│   │   ├── html.py             # Standalone Plotly + Jinja2 HTML report generators
│   │   └── templates/          # Jinja2 HTML report templates
│   │       ├── base.html
│   │       ├── single_isotope.html
│   │       └── dual_isotope.html
│   ├── strategies/             # Mathematical calibration & uncertainty propagation logic
│   │   ├── __init__.py
│   │   ├── abstract.py
│   │   ├── normalization.py    # SinglePointOffset, TwoPointLinear, MultiPointLinear
│   │   └── weighted.py         # WeightedLinear, YorkLinear (errors-in-variables)
│   └── utils/
│       ├── __init__.py
│       ├── readers.py          # Deprecated v0.x shim forwarding IsodatReader
│       └── kragten.py          # Numerical Kragten uncertainty propagation & variance budgets
├── scripts/
│   └── build_wasm_site.py      # Builds wheel + static stlite WASM bundle (_site/)
├── web/
│   └── index.html              # stlite WASM browser entrypoint template
├── tests/                      # Unit, golden & integration test suite
│   ├── __init__.py
│   ├── golden/
│   │   ├── __init__.py
│   │   ├── snapshots.json      # Frozen v0.1.0 numerical outputs (1e-12 oracle)
│   │   └── test_golden_pipelines.py
│   ├── synthetic/              # Physics-based forward simulator & workflow scenarios
│   │   ├── __init__.py
│   │   ├── scenarios.py
│   │   └── simulator.py
│   ├── test_carbon.py
│   ├── test_core.py
│   ├── test_drift.py
│   ├── test_examples_smoke.py
│   ├── test_flexible_ingestion.py
│   ├── test_homogeneity_and_outliers.py
│   ├── test_indirect_blank_and_drift.py
│   ├── test_linearity.py
│   ├── test_memory_and_elemental.py
│   ├── test_metrology_uncertainty.py
│   ├── test_pipeline.py
│   ├── test_pluggable_readers.py
│   ├── test_profiles.py
│   ├── test_qaqc_and_log.py
│   ├── test_readers.py
│   ├── test_report_parameters.py
│   ├── test_reporting.py
│   ├── test_standards_expanded.py
│   ├── test_strategies.py
│   ├── test_sulfur.py
│   ├── test_synthetic_workflows.py
│   ├── test_uncertainty_budget.py
│   ├── test_weighted_york_and_pit.py
│   └── test_westgard_cusum_pt.py
├── AGENTS.md                   # AI Agents architecture & style guide
├── BACKLOG.md                  # Project roadmap and completed/pending tasks
├── file_structure.md           # Repository directory structure overview
├── LICENSE                     # GNU GPLv3 License
├── Makefile                    # Local verification shortcuts (make check)
├── pyproject.toml              # Package metadata, dependencies, ruff & mypy config
├── README.md                   # Project overview and quickstart
├── uv.lock                     # Deterministic uv dependency lockfile
└── .gitignore
```
