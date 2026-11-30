# Evaluation and test-suite history

There are two histories. Both are stored in the evalcore database (Neon in production) and shown
in the app. Every stored item links back to its git sha and, where one exists, its CI run.

## 1. Evaluation history (`/history`)

- **What runs:** `.github/workflows/certify.yml` runs `evalcore release --force-rerun` against
  the live targets daily (04:41 UTC) and after every deploy (`deploy-targets.yml` calls it). The
  core stores every run, result, observation and verdict; the release records which run each
  component used.
- **The view:** `GET /history/releases` (`conformance/history.py`). For each release component,
  newest first, it shows the verdict, the run-level metrics with their 95% CI, and the inputs
  each run used:
  - test set version and checksum;
  - target version;
  - config hash and plugin version.

  A run reused by a later release counts once.
- **Drift flags,** between consecutive distinct runs:
  - a verdict flip;
  - a run-level metric outside the previous run's 95% CI;
  - for a metric without a CI, its status flipping.

  Each flag names its cause:
  - **target version changed:** the deployed build changed;
  - **test set version / checksum changed:** a new test set version;
  - **evaluator config changed:** thresholds, plugin version or seed;
  - **none changed:** *same inputs, different result*, raised as a **reproducibility failure**.

### The first finding it made

On the local history, RAG `rag/policies` with identical inputs (`rag_bot@eefb6d785a56`, the
same test set and config) flipped from **not certified** to **certified**. The only metric that
moved was `latency_p95_ms`: 16,392 ms → 13.7 ms.

- In the certified run `afb4b81a9ae1`, 26/26 answered cases spent < 5 ms in generation: the
  answers came from the LLM response cache.
- The cache exists for reproducibility (CLAUDE.md rule 7). A latency gate measured on cache
  hits, however, measures the cache.
- Rule **R93** (`python -m conformance.tools.latency_measured_live`) now fails a certified RAG
  run whose latency was measured mostly on cached answers.
- No threshold was changed. The honest fix is to measure latency on live calls, then report
  whatever verdict that gives.

## 2. Test-suite history (`/quality`)

- **What is stored:** CI (`ci.yml`) writes JUnit XML for pytest, vitest and Playwright. On every
  push to main, the `test-history` job stores one row per test in `test_results`, even when tests
  failed. Each row holds suite, file, name with its parameters, status, duration, git sha, CI run
  id and URL, and retry attempt.
- **Idempotent:** a row is keyed by (CI run, suite, file, name, attempt). Re-uploading the same CI
  run stores nothing new.
- **Flaky:** a test that both passed and failed on the same git sha, across CI runs or
  Playwright retries.
- **Pass rate:** passed / (passed + failed). A run where nothing was judged shows "nothing
  judged", never 100%.
- **Ingest by hand:** `conformance ingest-junit report.xml --suite pytest --git-sha <sha>
  --ci-run-id <id> --ci-url <url>`.

## Retention

Everything is kept for the review period. Nothing prunes automatically. To prune later, delete
by age in this order (children first):

```sql
-- test-suite history older than 90 days
DELETE FROM evalcore.test_results WHERE run_at < (now() - interval '90 days')::text;
-- conformance checks older than 90 days
DELETE FROM evalcore.conformance_results WHERE run_id IN
  (SELECT id FROM evalcore.conformance_runs WHERE at < (now() - interval '90 days')::text);
DELETE FROM evalcore.conformance_runs WHERE at < (now() - interval '90 days')::text;
```

Evaluation runs (`run`, `result`, `release`) are evidence for certified releases. Prune them
only together with the releases that reference them, and never a run a kept release points to.
