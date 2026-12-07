.PHONY: check lint typecheck test format examples app build-wasm

format:
	uv run ruff format .
	uv run ruff check --fix .

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy isotools

test:
	uv run pytest

examples:
	uv run python examples/dual_isotope_water/process_and_report_water.py
	uv run python examples/solid_ea_cn_stoichiometry/run_showcase.py
	uv run python examples/varying_mass_york_and_drift/run_showcase.py
	uv run python examples/sulfur_vcdt_workflow/run_showcase.py
	uv run python examples/longitudinal_qaqc_and_metrology/run_showcase.py

app:
	uv run --extra app isotools-app

build-wasm:
	uv run python scripts/build_wasm_site.py --output-dir _site

check: lint typecheck test
