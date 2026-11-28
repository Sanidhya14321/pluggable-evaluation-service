# Pluggable Evaluation Service

One evaluation **core** (`evalcore/`) that certifies AI applications, plus **plugins**
(connector + checks) per application type. The core never knows what kind of app it is
testing; adding a plugin requires zero edits to `evalcore/`.

## Option chosen
All three options, built in order **core → A (RAG) → C (ML) → B (Chat)**.

| Option | Plugin | Target app | Status |
|---|---|---|---|
| Core + echo reference plugin | `plugins/echo` | static HTTP server | ✅ scaffolded |
| A · RAG bot (40 policy docs) | `plugins/rag` | `apps/rag_bot` | ⏳ not started |
| C · Tabular classifiers (UCI Adult) | `plugins/ml` | `apps/ml_target` | ⏳ not started |
| B · Scoped chatbot | `plugins/chat` | `apps/chat_bot` | ⏳ not started |

## Live URLs
| Service | URL |
|---|---|
| evalcore (API + report UI) | _TBD_ |
| rag_bot | _TBD_ |
| ml_target | _TBD_ |
| chat_bot | _TBD_ |

## Run locally
```bash
make install                # uv venv (Python 3.11) + editable install with dev deps
cp .env.example .env        # optional; defaults work locally
evalcore plugins            # list registered plugins (entry-point discovery)

# Test sets: draft → human review → publish (frozen, checksummed)
evalcore testset list echo
evalcore testset review echo --all-after-reading   # humans only, after reading the cases
evalcore testset publish echo

make run-echo               # serves plugins/echo/static and runs echo@latest against it
make serve                  # report UI at http://localhost:8000/runs/<run_id>
```

`evalcore run --plugin <p> --set <name>@<version|latest> --target <url> [--out report.json]`
exits **0** when certified, **1** when not certified, and **2** when it cannot run (unknown
plugin, unpublished set, bad config).

## Example runs
### Certified
_To be filled from `docs/examples/<plugin>/` once each option is built._

### Not certified
_To be filled from `docs/examples/<plugin>/` once each option is built._

## Setup / API dependencies
- Python 3.11 (managed by `uv`), dependencies in `pyproject.toml`.
- SQLite by default; set `DATABASE_URL` for Postgres in production.
- An OpenAI-compatible LLM endpoint (`EVAL_LLM_MODEL`, `EVAL_LLM_BASE_URL`, `EVAL_LLM_API_KEY`)
  is used only where code cannot decide (simulated users, optional judges). See `.env.example`.

## How to run tests
```bash
make lint test
```
`tests/test_architecture.py` fails the build if `evalcore/` imports from `plugins/` or `apps/`,
or uses app-specific words.

## Docs
- [`docs/TECHNICAL.md`](docs/TECHNICAL.md) — decisions, assumptions, trade-offs
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — core/plugin boundary and run flow
- [`docs/REFLECTION.md`](docs/REFLECTION.md)
- [`AI_LOG.md`](AI_LOG.md) — how AI was used, and where it was wrong

## Future work
- Options A, C, B (see `CLAUDE.md` for requirements).
- Deploy evalcore + each target as separate services (Render/Fly).
- Postgres migrations (currently `create_all`).
- Report diff view between two runs of the same test set.
