.PHONY: help install install-dev install-evm models app sandbox test lint format typecheck check web windows-app site recording screenshots demo clean

PY ?= python

help:  ## list targets
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

install:  ## what the app and the command line need, pinned to the tested versions
	$(PY) -m pip install -r requirements-web.txt -c constraints.txt

install-dev:  ## + lint, types, web API test deps (pure wheels; contract tests will SKIP)
	$(PY) -m pip install -r requirements-dev.txt -c constraints.txt

install-evm:  ## + in-process EVM for the contract tests (needs a C toolchain on Windows; use Linux/WSL)
	$(PY) -m pip install -r requirements-evm.txt -c constraints.txt

models:  ## download the permissively licensed OpenCV Zoo models (checksum-verified)
	$(PY) scripts/fetch_models.py

app:  ## run the app and open it in the browser (needs `make web` once)
	$(PY) -m src.web --open

sandbox:  ## the app with a temporary locker and a simulated Bitcoin; nothing is sent anywhere
	$(PY) scripts/sandbox.py

test:  ## hermetic test suite (no network, keys, wallet or gas)
	$(PY) -m pytest tests -q

lint:  ## ruff lint + format check
	$(PY) -m ruff check src tests scripts
	$(PY) -m ruff format --check src tests scripts

format:  ## apply ruff formatting and safe fixes
	$(PY) -m ruff check --fix src tests scripts
	$(PY) -m ruff format src tests scripts

typecheck:  ## mypy
	$(PY) -m mypy

check: lint typecheck test  ## everything CI runs for the Python side

web:  ## build the desk, the proof checker and the website's front page
	cd web && npm ci && npm run build && npm run build:verifier && npm run build:site

windows-app:  ## build and test dist/FaceProof for Windows (needs requirements-build.txt, `make models` and `make web`)
	$(PY) scripts/build_app.py
	$(PY) -m pytest tests/test_windows_app.py -q

site:  ## assemble the public website into _site/ (needs `make web` once)
	$(PY) scripts/build_site.py

recording:  ## play the built-in example and record it for the website (sends nothing)
	$(PY) scripts/record_example.py

screenshots:  ## retake the screenshots in the README and on the website (needs playwright and `make web`)
	$(PY) scripts/capture_screenshots.py

demo:  ## local-only demo: no network, no keys, no gas
	$(PY) -m src.main register --image tests/data/query.png --fixture tests/data/candidates.json \
		--engine stub --allow-offline-stub --dry-run
	$(PY) -m src.main verify --record output/verification.json --dry-run

clean:  ## remove caches and build output (never touches records, evidence or models)
	rm -rf .pytest_cache .mypy_cache .ruff_cache web/dist web/dist-verifier web/dist-site _site
	find . -name __pycache__ -type d -not -path "./web/node_modules/*" -prune -exec rm -rf {} +
