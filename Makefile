VENV     ?= .venv
PY       ?= $(VENV)/bin/python
EVALCORE ?= $(VENV)/bin/evalcore

.PHONY: install test lint fmt serve run-echo

install:
	uv venv --allow-existing --python 3.11 $(VENV)
	uv pip install --python $(PY) -e ".[dev]"

test:
	$(PY) -m pytest

lint:
	$(VENV)/bin/ruff check .
	$(VENV)/bin/ruff format --check .

fmt:
	$(VENV)/bin/ruff check --fix .
	$(VENV)/bin/ruff format .

serve:
	$(VENV)/bin/uvicorn evalcore.api:create_app --factory --reload --port 8000

run-echo:
	@echo "echo plugin not built yet (Part 1, step 4)"; exit 2
