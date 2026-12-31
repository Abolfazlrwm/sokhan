# Common development tasks. Python tools come from .venv (create it with
# `make install`); web tasks run inside web/. Windows without make: run the
# commands shown after each target by hand.

PY ?= .venv/bin/python
ifeq ($(OS),Windows_NT)
PY := .venv/Scripts/python.exe
endif
PYDIRS := backend bot mcp-server training benchmarks space deploy scripts
TESTS := backend/tests bot/tests mcp-server/tests training/tests space/gradio/tests

.PHONY: help install lint format typecheck test test-postgres cov web-check web-build e2e check lock up down logs migrate stats bench

help: ## list the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-14s %s\n", $$1, $$2}'

install: ## create .venv and install every Python package plus the web deps
	python -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e "backend[dev]" -e "bot[dev]" -e "mcp-server[dev]" pre-commit
	cd web && npm ci

lint: ## ruff lint
	$(PY) -m ruff check $(PYDIRS)

format: ## ruff format (writes)
	$(PY) -m ruff format $(PYDIRS)

typecheck: ## mypy for backend, bot and MCP server
	$(PY) -m mypy --config-file backend/pyproject.toml backend/sokhan
	$(PY) -m mypy --config-file bot/pyproject.toml bot/sokhan_bot
	$(PY) -m mypy --config-file mcp-server/pyproject.toml mcp-server/sokhan_mcp

test: ## the Python suite on SQLite
	CELERY_ENABLED=false $(PY) -m pytest -m "not gpu_optional" $(TESTS)

test-postgres: ## the backend suite on a dedicated Postgres test instance
	@test -n "$$SOKHAN_TEST_DATABASE_URL" || { echo "Set SOKHAN_TEST_DATABASE_URL to the sokhan_test control database"; exit 2; }
	CELERY_ENABLED=false $(PY) -m pytest -m "not gpu_optional" backend/tests

cov: ## the suite with branch coverage (CI floor: 82 %)
	CELERY_ENABLED=false $(PY) -m pytest -m "not gpu_optional" $(TESTS) --cov=sokhan --cov=sokhan_bot --cov=sokhan_mcp --cov-branch --cov-report=term-missing:skip-covered

web-check: ## ESLint, tsc and message-catalogue parity
	cd web && npm run check

web-build: ## production build of the dashboard
	cd web && npm run build

e2e: ## Playwright journey (builds the dashboard against the E2E API first)
	cd web && API_PROXY_TARGET=http://127.0.0.1:8765 npm run build && E2E_PYTHON=../$(PY) npm run e2e

check: lint typecheck test web-check ## everything CI checks except E2E and Postgres

LOCK := uv pip compile --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --generate-hashes --custom-compile-command "make lock"

lock: ## re-pin the hash-locked dependency sets (needs uv)
	$(LOCK) backend/pyproject.toml -o backend/requirements.txt
	$(LOCK) backend/requirements-test.in --constraint backend/requirements.txt -o backend/requirements-test.txt
	$(LOCK) deploy/requirements-sync.in -o deploy/requirements-sync.txt
	$(LOCK) bot/pyproject.toml -o bot/requirements.txt
	$(LOCK) backend/fuzz/requirements.in -o backend/fuzz/requirements.txt
	$(LOCK) --index-strategy unsafe-best-match --emit-index-url training/requirements-convert.in -o training/requirements-convert.txt

up: ## start the compose stack (needs deploy/.env)
	docker compose -f deploy/docker-compose.yml up -d --build

down: ## stop the compose stack
	docker compose -f deploy/docker-compose.yml down

logs: ## follow api and worker logs
	docker compose -f deploy/docker-compose.yml logs -f api worker

migrate: ## upgrade the database schema (inside the api container)
	docker compose -f deploy/docker-compose.yml run --rm api sokhan migrate

stats: ## jobs, accounts and transcribed hours
	docker compose -f deploy/docker-compose.yml run --rm api sokhan stats

bench: ## WER benchmark with confidence intervals (downloads models)
	$(PY) benchmarks/benchmark_wer.py --models small
	$(PY) benchmarks/stats.py benchmarks/results/results.json
