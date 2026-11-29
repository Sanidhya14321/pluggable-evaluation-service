# CLAUDE.md — Pluggable Evaluation Service (StatusNeo FDE)

## What we are building
One evaluation **core** that certifies AI applications, plus three **plugins**
(connector + checks) and three **target apps** under test:
- A · RAG bot (40 policy docs) → `plugins/rag`, `apps/rag_bot`
- B · Scoped chatbot (OpenAI-compatible endpoint) → `plugins/chat`, `apps/chat_bot`
- C · Tabular classifiers (UCI Adult) → `plugins/ml`, `apps/ml_target`

Build order: **core → A → C → B**. Never start the next option until the previous one is
deployed and its tests pass.

## Repo layout
```
evalcore/        CORE — app-agnostic. Never imports plugins/ or apps/.
  models.py      TestSet, Case, Run, Result, Verdict (pydantic + SQLModel)
  testsets.py    versioning, sha256 checksum, review gate, publish/freeze
  registry.py    plugin discovery via entry points ("evalcore.plugins")
  runner.py      run(published_set, target) → stores every Result
  decide.py      thresholds YAML → certified bool
  stats.py       percentiles (p50/p95), bootstrap CI — shared math only
  report.py      run → report JSON consumed by web/
  llm.py         pinned LLM client (model id from config, temperature 0, response cache)
  api.py         FastAPI app
  cli.py         `evalcore run ...` → exit code 0 certified / 1 not
plugins/
  rag/  chat/  ml/   each: connector.py, checks.py, plugin.py (registers both)
  echo/              toy plugin proving pluggability — keep it tiny
apps/            one self-contained service each: Dockerfile, requirements.txt, config.yaml,
                 <package>/, tuning/ (dev-only), README
  rag_bot/  chat_bot/  ml_target/   the systems under test
  echo_target/                       toy target for the echo plugin
  assistant/                         Part 5 orchestrator over the three (thin, no copied logic)
deploy/          evalcore.Dockerfile, docker-compose.yml (whole stack), stack.sh (Apple container)
render.yaml      Render Blueprint (stays at the root: Render reads it there)
scripts/
  data/          fetch_*.py — pinned, sha256-checked, byte-identical rebuilds (--check)
  testsets/      draft_* / validate_* / build_* / auto_review — test-set authoring
  eval/          rag_eval / ml_eval / chat_eval — end-to-end runs → docs/examples/
testsets/        versioned JSON test sets (published ones are read-only)
configs/thresholds/<plugin>.yaml
web/             report UI
tests/           pytest; mirrors package layout
docs/            TECHNICAL.md, ARCHITECTURE.md (mermaid), REFLECTION.md
AI_LOG.md        update after every significant session
```

## Hard rules (non-negotiable)
1. **Core is app-agnostic.** `evalcore/` must never import from `plugins/` or `apps/`, and must
   never contain words like "chunk", "conversation", "AUC". `tests/test_architecture.py`
   enforces this. Adding a plugin must require **zero** edits in `evalcore/`.
2. **Four verdict states only:** `pass | fail | na | error`. Every Verdict has `reason: str`
   and `evidence: str` (a pointer like `run/42/case/q17`). 
3. **NA is never 0.** If a check cannot apply, return `Verdict.na(reason=...)`. Never return a
   numeric 0 or skip silently. Excluded from aggregates, shown in report.
4. **Crashes are `error`, and error counts as fail.** The runner wraps every check in
   try/except; checks themselves should not swallow exceptions.
5. **Latency = p50 / p95.** Never compute or display a mean latency.
6. **Published test sets are immutable.** Checksum = sha256 of canonical JSON
   (`sort_keys=True, separators=(",",":")`) of cases. Any edit → new version. Publishing is
   refused while any case has `reviewed=False` (LLM-generated cases start unreviewed).
7. **Reproducibility.** Seed everything (`EVAL_SEED`, default 42). LLM calls: pinned model id,
   temperature 0, seed if supported, disk cache keyed on (model, messages). Store dataset hash,
   model/target version, and config hash on every Run.
8. **Uncertainty is explicit.** Bootstrap 95% CI (n=1000, seeded) where a metric is sampled;
   set `low_confidence=True` when n < 30 or the CI straddles the threshold.
9. **Scores in code.** LLM-as-judge only where code cannot decide; pin model version and
   label it in the report. LLM summaries may only restate numbers passed to them.
10. **Two-click report:** run page → failing check → failing case with reason + raw evidence.

## Core interfaces (do not change without updating all plugins + this file)
```python
class Connector(Protocol):
    name: str
    def invoke(self, case: Case, target: TargetConfig) -> Observation: ...
    # Observation: {output: Any, raw: dict, latency_ms: float, ttft_ms: float|None}

class Check(Protocol):
    name: str
    level: Literal["case", "run"]      # per-case or aggregate over the run
    def evaluate(self, case_or_cases, observation_or_obs, ctx: CheckContext) -> Verdict | Metric: ...

class Verdict(BaseModel):
    status: Literal["pass","fail","na","error"]
    reason: str
    evidence: str
    value: float | None = None
    ci: tuple[float,float] | None = None
    low_confidence: bool = False
    data: dict | None = None   # optional structured evidence for the report UI (the table the
                               # reason was written from); pass/fail only, JSON-safe, ≤ 64 KB
```
Thresholds live in `configs/thresholds/<plugin>.yaml`, never in code.

## Option-specific requirements
- **A RAG:** returns `{answer, retrieved: [{doc_id, chunk_id, text, score}]}`. Checks:
  context precision@k, context recall, MRR, refusal-on-unanswerable, answer grounding (optional).
  ≥30 questions, ≥8 unanswerable. Unanswerable cases → recall/MRR = NA, not 0.
  Failure reasons must name docs, e.g. "retrieved 3 chunks from travel policy, none from expense policy".
- **B Chat:** OpenAI-compatible `/v1/chat/completions` with streaming. Connector must work on
  *any* such endpoint. Seeded simulated user (scripted turns + seeded LLM). Checks: goal
  completion, over-refusal, under-refusal, TTFT p50/p95. ≥20 conversations. Two runs → identical verdicts (test it).
- **C ML (Part 3 brief):** two classifiers on UCI Adult, served by `apps/ml_target`:
  `gbm` (HistGradientBoosting, isotonic-calibrated on valid) and `logreg` (one-hot + scaling +
  LogisticRegression). Thresholds chosen on validation; the official `adult.test` is held out
  for evaluation only. The numbers decide which certifies; never tune to force a result
  (result: gbm certifies, logreg does not). Checks: AUC/F1/accuracy with 95% bootstrap CI,
  ECE + Brier, selection-rate ratio (reported) and equal-opportunity gap (gated) by declared
  sensitive attribute (none declared → NA), PSI drift (main eval gated, slices reported).
  Sensitive attributes are never model features. Test sets reference hash-pinned data.

## Stack
Python 3.11, FastAPI, SQLModel + SQLite (Postgres via `DATABASE_URL` in prod), pydantic v2,
numpy/scikit-learn, pytest, ruff. Frontend: minimal (FastAPI + Jinja/HTMX) unless told otherwise.
Deploy: Render/Fly, one service per app + one for evalcore. Secrets via env only; `.env.example` kept current.

## Working conventions
- Small functions; one check ≈ one function ≤ ~30 lines, so it can be edited live in the demo.
- Every check gets a unit test with a hand-computed expected value, including an NA case and an error case.
- `make test`, `make lint`, `make run-<plugin>` must stay green.
- Don't add dependencies without saying why in the commit message.
- After finishing a milestone: update README sections, append to AI_LOG.md (prompt used,
  what the AI got wrong, how it was caught).
- If a requirement is ambiguous, write the assumption in `docs/TECHNICAL.md#assumptions` and continue.
