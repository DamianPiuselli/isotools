.PHONY: check lint typecheck test format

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

check: lint typecheck test
