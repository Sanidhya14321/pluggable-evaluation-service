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
| A · RAG bot (40 policy docs) | `plugins/rag` | `apps/rag_bot` | 🟡 built + reviewed by agents; official runs await human review of `rag/policies` |
| A · real-world data (Part 2b) | same `plugins/rag` (unchanged) | same `apps/rag_bot`, `?corpus=real` | 🟡 corpus + draft test set built; runs await human review of `rag/real_policies` |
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
Both runs use the same frozen set, `echo@v1` (sha256 `50851b9c…`, 5 cases, human-reviewed), and
seed 42. Only the target changes. Full reports are in `docs/examples/echo/`.

### Certified (exit 0): `make run-echo`
```
$ evalcore run --plugin echo --set echo@latest --target http://127.0.0.1:8765 --target-version healthy
  STATUS  CHECK           VALUE  95% CI          N  REASON
  PASS    body_contains   1      [1, 1]          4  pass rate 100.0% >= required 100%; 4 pass, 0 fail, 1 NA excluded (low confidence)
  PASS    latency_p95_ms  246.8  [8.056, 303.7]  1  latency p50=8.6ms p95=246.8ms over n=5 [246.8 meets <= 1000] (low confidence)
  PASS    status_ok       1      [1, 1]          4  pass rate 100.0% >= required 100%; 4 pass, 0 fail, 1 NA excluded (low confidence)
  latency_ms: p50=8.6 p95=246.8 (n=5)
CERTIFIED: all 3 applicable required checks pass
$ echo $?
0
```

### Not certified (exit 1): `make run-echo-broken` (target started with `ECHO_FAULT=1`, so `/ok` returns 503)
```
$ evalcore run --plugin echo --set echo@latest --target http://127.0.0.1:8766 --target-version faulty
  STATUS  CHECK           VALUE  95% CI         N  REASON
  FAIL    body_contains   0.5    [0, 1]         4  pass rate 50.0% < required 100%; 2 pass, 2 fail, 1 NA excluded (low confidence)
  FAIL    status_ok       0.5    [0, 1]         4  pass rate 50.0% < required 100%; 2 pass, 2 fail, 1 NA excluded (low confidence)
  PASS    latency_p95_ms  247    [8.23, 305.4]  1  latency p50=8.9ms p95=247.0ms over n=5 [247 meets <= 1000] (low confidence)
NOT CERTIFIED: blocked by: body_contains (fail), status_ok (fail)
$ echo $?
1
```
Failing reasons name the cause, for example `GET /ok returned 503, expected 200` and
`GET /ok body 'degraded' lacks 'ok'`. In the UI: run page → **click 1** `status_ok` → **click 2**
`ok-body`, which shows that reason and the raw 503 response. Each case that declares nothing to
compare is NA (one per check), and NA cases are excluded from the rate rather than scored 0.
`low confidence` is flagged because n = 4 < 30.

### Option A: RAG bot (`make rag-eval`)
The same frozen human-reviewed set is used for every run: `rag/policies@v1` (sha256
`2af6e587…`, 36 cases, 10 unanswerable). The model is gpt-oss-120b on Groq, at temperature 0
with seed 42. Only the bot's *profile* changes. Full reports and `summary.md` are in
`docs/examples/rag/`.

**Certified (exit 0), `baseline`** (hybrid top-5, retrieval gate, citation check):
```
$ evalcore run --plugin rag --set rag/policies --target "http://127.0.0.1:<port>?profile=baseline"
  PASS    context_recall_mean      1       [1, 1]        mean context recall over 26 answerable cases
  PASS    mrr_mean                 0.9808  [0.9423, 1]   lowest: q24 0.50
  PASS    refusal_accuracy         1       [1, 1]        unanswerable cases refused: 10/10
  PASS    over_refusal_rate        0       [0, 0]        answerable cases refused: 0/26
  PASS    incorrect_answer_rate    0       [0, 0]        0/26 answered answerable cases are wrong
  PASS    latency_p95_ms           5012    [4680, 5824]  latency p50=718.6ms p95=5012.3ms over n=36
CERTIFIED: all 9 applicable required checks pass
$ echo $?
0
```
**Not certified (exit 1), `naive`** (dense top-2, no gate, no citation check):
```
  FAIL    incorrect_answer_rate    0.07692 [0, 0.1923]   2/26 answered answerable cases are wrong: ['q24', 'q26']
NOT CERTIFIED: blocked by: incorrect_answer_rate (fail)
$ echo $?
1
```
- **q24:** naive retrieved the company-events alcohol rule and said alcohol is claimable with
  director approval. The expense policy says it never is.
- **q26:** naive never retrieved the relocation clawback and said there is no repayment. In fact
  the allowance is recovered in full.
- **Uncertainty:** every check is flagged *low confidence* (n = 26 or 10 < 30); the report shows
  the CIs.
- **Determinism:** a second baseline run gave identical content verdicts. Latency is wall-clock,
  and the second run was served from the LLM cache.
- **Real-world data:** see [`docs/REAL_WORLD_RESULTS.md`](docs/REAL_WORLD_RESULTS.md) for the same
  bot and plugin on GitLab and GitHub policies.
  - Not certified in v1 and v2.
  - **Certified after the review fix** (`docs/examples/rag/real/v2-after-review/`; the fix was
    diagnosed on the test set, so read the caveats).
  - The production-RAG audit is in [`docs/RAG_AUDIT.md`](docs/RAG_AUDIT.md).
- **Saving API calls:**
  - `cd apps/rag_bot && python -m tuning.retrieval_eval --corpus real` measures retrieval
    offline, with no LLM.
  - `scripts/rag_eval.py --resume` re-runs only incomplete runs.
  - The bot's circuit breaker stops calling a provider that keeps failing.

## Data
| dataset | where | licence | committed? | rebuild |
|---|---|---|---|---|
| Synthetic policy corpus: 40 fictional docs, the **certification set** for Option A | `data/policies/` | fictional, provided with the brief | yes | (static) |
| GitHub site policies: 15 pages | `data/real/policies/GH-*.md` | CC0-1.0 | yes | `make fetch-real` |
| GitLab Handbook: 45 people, travel, expense and security pages | `data/real/policies/GL-*.md` | **not stated for the handbook text** (repo LICENSE covers "the GitLab Software" only) | **no**, reproduced locally at pinned commit `3f489816` | `make fetch-real` |
| BANKING77 + CLINC150 seeds for the Part 4 chatbot | `data/banking/` | CC BY 4.0 / CC BY 3.0 (BANKING77-OOS: no licence → only its intent list is used) | yes | `python scripts/fetch_banking_data.py` |

- **Real corpus is for robustness testing only.** It checks that the core and the `rag` plugin cope
  with messy documents *without code changes*, and has its own test set
  (`testsets/rag/real_policies`). It isn't the certification set, because real documents are
  conditional and overlapping and GitLab's text can't be redistributed.
- **Pinned and checkable:** every fetch is pinned to commit SHAs and sha256 values, and
  `--check` rebuilds everything and fails unless it's byte-identical.
- **Attribution:** see `data/real/README.md` and `data/banking/README.md`.

## Local container stack (Apple `container`)
These are the same images and topology as Render: Postgres, `evalcore-api`, `echo-target` and
`echo-target-faulty`.
```bash
make stack-up      # build both images, start all four containers (Postgres seeded with echo@v1)
make stack-test    # run both evaluations from inside the API container: exit 0 healthy, 1 faulty
make stack-down
```
The API is published on `localhost:9100` (UI at `/ui/runs`), and the targets on `9101` and `9102`.
`stack-test` runs container to container, as on Render, so it does not need host port forwarding.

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
