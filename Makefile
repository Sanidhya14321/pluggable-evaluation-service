VENV     ?= .venv
PY       ?= $(VENV)/bin/python
EVALCORE ?= $(VENV)/bin/evalcore

ECHO_PORT ?= 8765

RAG_PORT ?= 8001
ML_PORT  ?= 8002
CHAT_PORT ?= 8003

.PHONY: serve-assistant run-rag run-ml run-chat chat-eval chat-fetch chat-gate chat-tune serve-chat rag-ingest rag-index serve-rag install test lint fmt serve serve-echo run-echo run-echo-broken stack-up stack-test stack-down

install:
	uv venv --allow-existing --python 3.11 $(VENV)
	uv pip install --python $(PY) -e ".[dev,ml]"
	uv pip install --python $(PY) -r apps/rag_bot/requirements.txt
	uv pip install --python $(PY) -r apps/ml_target/requirements.txt
	uv pip install --python $(PY) -r apps/chat_bot/requirements.txt

test:
	$(PY) -m pytest

lint:
	$(VENV)/bin/ruff check .
	$(VENV)/bin/ruff format --check .

fmt:
	$(VENV)/bin/ruff check --fix .
	$(VENV)/bin/ruff format .

# ---- Frontend (web/: Next.js; talks to evalcore at EVALCORE_URL, default :8000) ----
.PHONY: web-install web-dev web-check web-api-types
web-install:
	cd web && npm ci
web-dev:                          # needs `make serve` (evalcore on :8000) in another shell
	cd web && npm run dev
web-check:                        # typecheck + eslint (no HTML sinks) + vitest + production build
	cd web && npm run check && npm run build
web-api-types:                    # regenerate web/lib/openapi.d.ts after an API change
	cd web && EVALCORE_PYTHON=$(abspath $(PY)) npm run gen:api
web-e2e:                          # Playwright + axe against a seeded stack (needs `npm run build`)
	cd web && E2E_PYTHON=$(abspath $(PY)) npm run e2e

# ---- Security scans (docs/SECURITY.md "Scan results"; the same commands run in CI) ----
.PHONY: security bandit pip-audit npm-audit
security: bandit pip-audit npm-audit
bandit:                           # medium and high severity fail
	uvx bandit -q -r evalcore common plugins apps scripts -x tests -ll
pip-audit:                        # per service; reviewed exceptions in scripts/security/
	scripts/security/audit_python.sh
npm-audit:
	cd web && npm audit --audit-level=high

serve:
	$(VENV)/bin/uvicorn evalcore.api:create_app --factory --reload --port 8000

serve-echo:
	$(VENV)/bin/uvicorn --app-dir apps/echo_target main:app --port $(ECHO_PORT)

# Start echo_target in the background, run echo@latest against it, stop it, keep the exit code.
# FAULT=1 makes /ok return 503 (the not-certified run).
define run_echo
	@mkdir -p docs/examples/echo
	@ECHO_FAULT=$(1) $(VENV)/bin/uvicorn --app-dir apps/echo_target main:app --port $(2) \
		--log-level warning & echo $$! > .echo.pid; \
	for i in 1 2 3 4 5 6 7 8 9 10; do curl -sf localhost:$(2)/health >/dev/null && break; sleep 0.5; done; \
	$(EVALCORE) run --plugin echo --set echo@latest --target http://127.0.0.1:$(2) \
		--target-version $(3) --out docs/examples/echo/$(4).json; rc=$$?; \
	kill `cat .echo.pid`; rm -f .echo.pid; echo "exit code: $$rc"; exit $$rc
endef

run-echo:
	$(call run_echo,0,$(ECHO_PORT),healthy,certified)

run-echo-broken:
	$(call run_echo,1,$(shell expr $(ECHO_PORT) + 1),faulty,not_certified)

# Local container stack (Apple `container`): Postgres + API + echo targets, same images as Render.
stack-up:
	deploy/stack.sh up

stack-test:
	deploy/stack.sh test

stack-down:
	deploy/stack.sh down

# ---- Option A: rag_bot ----
CORPUS ?= synthetic

rag-ingest:                       # make rag-ingest CORPUS=real  (prints the corpus report)
	cd apps/rag_bot && ../../$(PY) -m rag_bot.ingest --corpus $(CORPUS)

rag-index:
	cd apps/rag_bot && ../../$(PY) -m rag_bot.index --corpus $(CORPUS)

rag-eval:                         # Part 2 step 5: baseline (exit 0) / naive (exit 1) / rerun
	$(PY) scripts/eval/rag_eval.py --corpus synthetic --expect baseline=0,naive=1

rag-eval-real:                    # Part 2b step 4: same bot, same plugin, real corpus
	$(PY) scripts/eval/rag_eval.py --corpus real

fetch-real:                       # GitLab + GitHub policy pages at pinned commits (Part 2b)
	$(PY) scripts/data/fetch_real_corpus.py

serve-rag:
	cd apps/rag_bot && ../../$(VENV)/bin/uvicorn rag_bot.app:app --port $(RAG_PORT)

# ---- Option C (Part 3)
ml-fetch:                         # UCI Adult → .cache/raw (sha256-pinned)
	$(PY) scripts/data/fetch_adult.py

ml-data: ml-fetch                 # clean + split → .cache/ml/*.parquet + manifest.json
	cd apps/ml_target && ../../$(PY) -m ml_target.data

# ---- How accurate is the evaluator? (seeded fault injection; conformance/meta)
meta-eval: ml-data                # rebuild conformance/meta/report.json
	$(PY) -m conformance.meta.report

meta-eval-check: ml-data          # CI: the committed report must rebuild byte-identically
	$(PY) -m conformance.meta.report --check

ml-train:                         # gbm + logreg → apps/ml_target/models/ (train/valid only)
	cd apps/ml_target && ../../$(PY) -m ml_target.train

serve-ml:
	cd apps/ml_target && ../../$(VENV)/bin/uvicorn ml_target.app:app --port $(ML_PORT)

# ---- Option B (Part 4)
chat-fetch:                       # BANKING77 + CLINC150 → .cache/raw/banking (pinned, sha256)
	$(PY) scripts/data/fetch_banking_data.py --check

chat-gate: chat-fetch             # scope-gate centroids → apps/chat_bot/.cache/scope_gate
	cd apps/chat_bot && ../../$(PY) -m chat_bot.scope_gate

chat-tune:                        # re-derive the gate thresholds on DEV data (prints only)
	cd apps/chat_bot && ../../$(PY) tuning/gate_dev.py

run-rag:                          # one run against the local bot (make serve-rag)
	$(VENV)/bin/evalcore run --plugin rag --set rag/policies --target "http://localhost:$(RAG_PORT)?profile=baseline"

run-ml:                           # one run against the local target (make serve-ml), gbm
	$(VENV)/bin/evalcore run --plugin ml --set ml/adult_test --target "http://localhost:$(ML_PORT)?model=gbm"

run-chat:                         # one run against the local bot (CHAT_LLM_SEED= make serve-chat)
	$(VENV)/bin/evalcore run --plugin chat --set chat/banking --target "http://localhost:$(CHAT_PORT)/v1?model=northwind-faq"

chat-eval:                        # Part 4 step 5: faq (cold) / rerun / naive / external → docs/examples/chat
	$(PY) scripts/eval/chat_eval.py

serve-assistant:                  # Part 5 orchestrator on :8004 (needs rag :8001, ml :8002, chat :8003)
	cd apps/assistant && ../../$(VENV)/bin/uvicorn assistant.app:app --port 8004

serve-chat:
	cd apps/chat_bot && ../../$(VENV)/bin/uvicorn chat_bot.app:app --port $(CHAT_PORT)
