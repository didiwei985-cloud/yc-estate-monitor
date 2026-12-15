PYTHON ?= python3
PY := .venv/bin/python
export ESTATE_DATA_DIR := $(CURDIR)/data
export ESTATE_FRONTEND_DIR := $(CURDIR)/frontend/dist
export ESTATE_ALLOW_LIVE := 0
export ESTATE_SCHEDULER := 0

.PHONY: setup backend build start demo test browsers e2e
setup: backend build

backend:
	$(PYTHON) -m venv .venv
	$(PY) -m pip install -e 'backend[test]'

build:
	cd frontend && pnpm install --frozen-lockfile && pnpm build

start:
	@test -f frontend/dist/index.html || (echo 'Run make setup first' && exit 1)
	$(PY) -m uvicorn app.main:app --host 127.0.0.1 --port 17940

demo: setup
	$(MAKE) start

test:
	$(PY) -m pytest -q backend/tests

browsers:
	cd frontend && pnpm exec playwright install chromium webkit

e2e:
	$(PY) tests/run_browser_tests.py
