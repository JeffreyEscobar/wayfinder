.PHONY: install test lint bench serve

install:
	python -m venv .venv && .venv/bin/pip install -e ".[dev]"
	.venv/bin/python -m playwright install chromium || echo "Playwright Chromium not installed; Google Chrome will be used if present"

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests && .venv/bin/mypy src

bench:
	.venv/bin/wayfinder bench

serve:
	.venv/bin/wayfinder serve
