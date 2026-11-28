# Pluggable Evaluation Service

One evaluation **core** (`evalcore/`) certifies AI applications. Each application type gets a
**plugin**: a connector that calls the target and checks that judge what came back. The
core never knows what kind of app it is testing, so adding a plugin needs **zero** edits to
`evalcore/`.

## Option chosen
All three options, built in order **core → A (RAG) → C (ML) → B (Chat)**.

| Part | Plugin | Target app | Status |
|---|---|---|---|
| Core + `echo` reference plugin | `plugins/echo` | `apps/echo_target` | ✅ built, awaiting deploy |
| A · RAG bot (40 policy docs) | `plugins/rag` | `apps/rag_bot` | ⏳ Part 2 |
| C · Tabular classifiers (UCI Adult) | `plugins/ml` | `apps/ml_target` | ⏳ |
| B · Scoped chatbot | `plugins/chat` | `apps/chat_bot` | ⏳ |

## Live URLs
| Service | URL |
|---|---|
| evalcore API + report UI | _TBD after Render deploy_ (`/ui/runs`, `/docs`) |
| echo-target (healthy) | _TBD_ |
| echo-target-faulty (`ECHO_FAULT=1`) | _TBD_ |

## Honesty rules the core enforces
- **Four verdict states:** `pass | fail | na | error`. Each verdict has a reason and an evidence
  pointer (`run/<id>/case/<case>`).
- **NA is never 0.** An `na` or `error` verdict cannot carry a value, and that rule is
  re-checked on everything a check returns. NA cases are left out of pass rates. A check where
  every case is NA has status NA.
- **Crashes are `error`, and `error` counts as fail.** This holds for connector and check
  exceptions, invalid return values, and NaN or inf metrics.
- **Latency is p50/p95 only.** It is computed automatically for every run and can be gated in
  the thresholds YAML.
- **Published test sets are frozen:**
  - The checksum is a canonical sha256.
  - Files are read-only and verified on load.
  - The database copy acts as a second check.
  - Edits go through `fork` and become a new version.
  - Publishing is refused while any case is unreviewed, or was edited after review.
- **Reproducible:** seeded RNG and bootstrap. Each run stores the test set checksum, the
  config hash, the seed and the target version.

## Run locally
```bash
make install                    # uv venv (Python 3.11) + editable install with dev deps
evalcore plugins                # plugins discovered via entry points

# Test sets: draft → human review → publish (frozen, checksummed)
evalcore testset list
evalcore testset show echo@draft
evalcore testset review echo --all-after-reading     # humans only, after reading the cases
evalcore testset publish echo

make run-echo                   # healthy echo_target  → expect exit 0 (certified)
make run-echo-broken            # ECHO_FAULT=1 target  → expect exit 1 (not certified)
make serve                      # API + UI at http://localhost:8000/ui/runs
```

`evalcore run --plugin P --set NAME[@V] --target URL [--target-version X] [--out FILE]`
returns **0** when certified, **1** when not certified, and **2** on a config error (unknown plugin,
unpublished or tampered set, invalid thresholds).

API: `GET /health`, `/plugins`, `/testsets`, `POST /runs` (synchronous; body
`{"plugin","set","target","target_version"?,"seed"?}`), `GET /runs`, `/runs/{id}`,
`/runs/{id}/checks/{check}`, `/runs/{id}/cases/{case_id}`.
UI: `/ui/runs` → run page → **click 1** failing check → **click 2** failing case (input, expected,
raw evidence, every verdict).

## Example runs
<!-- filled from docs/examples/echo/ once the echo test set is human-reviewed and published -->
_Pending: the echo test set is drafted (5 cases, `source: llm`) and awaiting human review._

## Deploy (Render)
1. Push this repo to GitHub.
2. Render dashboard → **New → Blueprint**, then pick the repo. `render.yaml` creates:
   - `evalcore-api`: Docker, from `./Dockerfile`. `DATABASE_URL` is wired to the database.
   - `echo-target` and `echo-target-faulty`: Docker, from `apps/echo_target/Dockerfile`. The
     faulty one sets `ECHO_FAULT=1`.
   - `evalcore-db`: Postgres. `postgres://` URLs are normalised to `postgresql+psycopg://`.
3. On first boot, `evalcore-api` copies every published `testsets/*/v*.json` from the image
   into the empty database.
4. Run against the live targets:
   ```bash
   curl -X POST https://<evalcore-api>/runs -H 'content-type: application/json' \
     -d '{"plugin":"echo","set":"echo@latest","target":"https://<echo-target>","target_version":"1.0.0"}'
   ```
   Then open `https://<evalcore-api>/ui/runs`. Free-tier services sleep, so the first call can
   be slow. The `latency_p95_ms` gate allows 1000 ms, so re-run once if a cold start trips it.
5. Put the three URLs in **Live URLs** above.

## Setup / API dependencies
- Python 3.11 (managed by `uv`). Dependencies are in `pyproject.toml`; the `postgres` extra
  adds `psycopg[binary]` for production.
- Environment variables are listed in `.env.example`. `DATABASE_URL` defaults to local
  SQLite. `EVAL_SEED` defaults to 42. `LLM_MODEL`, `LLM_BASE_URL` and `LLM_API_KEY` configure
  an OpenAI-compatible endpoint. The model is pinned and runs at temperature 0. It is used only
  where code cannot decide; echo never uses it.

## How to run tests
```bash
make lint test
```
- `tests/test_architecture.py` fails the build if `evalcore/` imports from `plugins/` or
  `apps/`, or uses app vocabulary (chunk, conversation, auc, refusal).
- `tests/test_adversarial_*.py` covers edge cases: NaN and inf values, tampering, boundaries,
  determinism, and a target that is down.

## Docs
- [`docs/TECHNICAL.md`](docs/TECHNICAL.md): decisions, assumptions, trade-offs.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the core/plugin boundary and the flow of a run.
- [`docs/REFLECTION.md`](docs/REFLECTION.md)
- [`AI_LOG.md`](AI_LOG.md): how AI was used, and where it was wrong.

## Future work
- Options A, C and B.
- Async runs with progress reporting (`POST /runs` is synchronous today).
- Alembic migrations instead of `create_all`.
- Signed test-set manifests. Today the database copy is the second witness for a published file.
- A diff view between two runs of the same test set.
