PYTHON ?= python3.12
ENV = .venv/bin/python
PIP_CACHE_DIR := $(CURDIR)/build/pip-cache
export PIP_CACHE_DIR

.PHONY: install quality test consistency audit build installed-check demo
install:
	$(PYTHON) -m venv .venv
	$(ENV) -m pip install -r requirements-dev.txt
	$(ENV) -m pip install --no-deps --no-build-isolation -e .

quality:
	.venv/bin/ruff check src tests scripts
	.venv/bin/ruff format --check src tests scripts

test:
	$(ENV) -m pytest --cov=p100sync --cov-branch --cov-report=term-missing --cov-report=json:build/coverage.json --cov-report=xml:build/coverage.xml

consistency:
	$(ENV) -m pip check

audit:
	.venv/bin/pip-audit -r requirements-dev.txt --no-deps --disable-pip --strict --progress-spinner off --cache-dir build/audit-cache --format json --output build/audit.json

build:
	$(ENV) -m build --no-isolation

installed-check:
	$(ENV) scripts/installed_check.py

demo:
	$(ENV) tests/demo.py
