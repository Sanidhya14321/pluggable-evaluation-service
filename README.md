# Pluggable Evaluation Service

One evaluation **core** (`evalcore/`) certifies AI applications. Each application type gets a
**plugin**: a connector that calls the target and checks that judge what came back. The
core never knows what kind of app it is testing, so adding a plugin needs **zero** edits to
`evalcore/`.

[![Conformance](https://github.com/Sanidhya14321/pluggable-evaluation-service/actions/workflows/conformance.yml/badge.svg)](https://github.com/Sanidhya14321/pluggable-evaluation-service/actions/workflows/conformance.yml)
The badge is the workflow's own status; the per-rule result is on the
[Conformance page](https://evalcore-web.vercel.app/conformance) (see "Conformance" below).

## Option chosen
All three options, built in order **core → A (RAG) → C (ML) → B (Chat)**.

| Part | Plugin | Target app | Status |
|---|---|---|---|
| Core + `echo` reference plugin | `plugins/echo` | `apps/echo_target` | ✅ deployed; certified and failing controls |
| A · RAG bot (40 policy docs) | `plugins/rag` | `apps/rag_bot` | ✅ deployed; baseline certifies / naive doesn't. Caveat: the certified run's latency was measured on cached LLM answers (R93) |
| A · real-world data (Part 2b) | same `plugins/rag` (unchanged) | same `apps/rag_bot`, `/c/real` | ✅ v1/v2 not certified; certified after the review fix (see caveats) |
| C · Tabular classifiers (UCI Adult) | `plugins/ml` | `apps/ml_target` | ✅ deployed: gbm certifies, logreg doesn't. The ML sets were reviewed by a delegated script, not a person (R03) |
| B · Scoped chatbot | `plugins/chat` | `apps/chat_bot` | ✅ deployed and run: **not certified** (over-refusal 0.133, cold TTFT); any-endpoint run done |

## Deployment endpoints

The endpoints below are deployed. Reports are readable without an account; reviewing, publishing,
starting runs and the playground need GitHub sign-in with a role (see
[Security, sign-in and roles](#security-sign-in-and-roles)). Target endpoints other than `/health`
require the internal service key.

| Service | Address |
|---|---|
| Landing page (what this is, live status) | [evalcore-web.vercel.app](https://evalcore-web.vercel.app) |
| Dashboard, reports, playground | [/dashboard](https://evalcore-web.vercel.app/dashboard), [/playground](https://evalcore-web.vercel.app/playground) |
| About: architecture, options, stack, decisions | [/about](https://evalcore-web.vercel.app/about) |
| Conformance, history, test quality | [/conformance](https://evalcore-web.vercel.app/conformance), [/history](https://evalcore-web.vercel.app/history), [/quality](https://evalcore-web.vercel.app/quality) |
| evalcore API | [evalcore-api.onrender.com](https://evalcore-api.onrender.com/health) |
| RAG | [rag health](https://rag.13.237.66.170.sslip.io/health) |
| Chat | [chat health](https://chat.13.237.66.170.sslip.io/health) |
| ML | [ml health](https://ml.13.237.66.170.sslip.io/health) |
| Assistant | [assistant health](https://assistant.13.237.66.170.sslip.io/health) |
| Echo OK | [echo-ok health](https://echo-ok.13.237.66.170.sslip.io/health) |
| Echo Fail | [echo-fail health](https://echo-fail.13.237.66.170.sslip.io/health) |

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
`2af6e587…`, 36 cases, 10 unanswerable). The runs below (in `docs/examples/rag/`) used
gpt-oss-120b on Groq at temperature 0 with seed 42; after the review fixes the runs in
`docs/examples/rag/after-review/` use Gemini `gemini-3.5-flash-lite` (the Groq daily quota ran
out; see `docs/REAL_WORLD_RESULTS.md`). Today every service uses the one `LLM_*` configuration.
Only the bot's *profile* changes. Full reports and `summary.md` are in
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
  - `scripts/eval/rag_eval.py --resume` re-runs only incomplete runs.
  - The bot's circuit breaker stops calling a provider that keeps failing.

### Option C: tabular classifiers on UCI Adult (`python scripts/eval/ml_eval.py`)
```
make ml-data ml-train                  # fetch (sha256-pinned) → clean → 80/20 train/valid → train
python scripts/eval/ml_eval.py              # starts ml_target, runs 5 evaluations → docs/examples/ml/
```

| run | model | test set | exit | result |
|---|---|---|---|---|
| gbm | calibrated HistGradientBoosting | `ml/adult_test` | **0** | CERTIFIED: all 9 required checks pass |
| logreg | one-hot + LogisticRegression | `ml/adult_test` | **1** | NOT CERTIFIED: accuracy, equal_opportunity_gap |
| gbm_rerun | gbm again | `ml/adult_test` | 0 | identical verdicts to the first gbm run |
| gbm_no_sensitive | gbm | `ml/adult_test_no_sensitive` | 0 | fairness checks NA ("no sensitive attribute declared") |
| logreg_no_sensitive | logreg | `ml/adult_test_no_sensitive` | 1 | still fails on accuracy |

The full tables, with every reason, are in `docs/examples/ml/summary.md`. The test is the
official `adult.test` (16,281 rows), held out until these runs. The thresholds were frozen
before the runs. Each run records the served artefact as its target version, e.g.
`gbm@f74014ce7c6a`.

**These results are from plugin `ml@0.2.0`.** The reviews found two scoring bugs in `ml@0.1.0`:
ECE split tied scores by row order, and PSI couldn't see capital-gain/-loss shifts. The
evaluation was re-run once with the fixed evaluator, using the same models and the same frozen
thresholds. No verdict changed. gbm's ECE moved from 0.0104 to 0.0134.

**Why gbm certifies:**
- AUC 0.926 (CI 0.921–0.930), F1 0.718, accuracy 0.869, ECE 0.013 (Brier 0.089).
- TPR is 0.661 for women and 0.716 for men, a gap of **0.055** (CI 0.016–0.095), within ≤ 0.10.
- Drift is stable: max PSI 0.004.

**Why logreg does not:**
- **Accuracy is 0.834 (CI 0.828–0.839), below 0.85.** Its F1-maximising threshold (0.32) labels
  37 % of men positive. That trades accuracy for recall, and validation showed the same (0.837),
  so it isn't a test-set surprise.
- **The equal-opportunity gap is 0.116:** TPR is 0.779 for men vs 0.663 for women. The CI,
  0.079–0.157, straddles the 0.10 gate, so the verdict is flagged ⚠ low confidence. A fail on
  the point estimate is still a fail: the thresholds were not moved.
- **logreg's F1 pass is also ⚠ low confidence:** 0.684 with CI 0.673–0.696, which straddles
  0.68.

**Fairness, and why selection-rate ratio is reported, not gated:**
- Both models fail the 80 % rule: gbm's ratio is 0.351 (women 10.3 % predicted positive vs men
  29.2 %).
- That mirrors the data. In `adult.test`, 10.9 % of women and 30.0 % of men actually earn
  >50K.
- Forcing parity of outcomes would mean very different error rates by sex. So the gate is
  equal opportunity (the same TPR for people who truly earn >50K), and the ratio is shown so the
  disparity stays visible.
- `sex` is not a model feature, but `relationship` (Husband / Wife) is a proxy for it, which is
  why fairness is measured, not assumed.
- With no attribute declared (`adult_test_no_sensitive`), the fairness checks are **NA, never 0**,
  and gbm certifies on the 8 remaining gates. Not declaring a sensitive attribute removes a gate,
  so that choice belongs in a review, not in a default.

**Drift:**
- The main eval is stable against the train reference (max PSI 0.004).
- The three declared slices (age > 50, hours ≥ 50, born outside the US) are shifted on purpose,
  and the detector reports them as major ("slice age>50: 'age' 6.602 (major)"). They are
  reported, never a gate.
- PSI values on slices are large because of the ε = 1e-4 smoothing of empty bins; read them as
  a band, not a magnitude.

**Latency:** p95 is 23–45 ms per batch of 1,000 rows (gate ≤ 500 ms). It is flagged ⚠ low
confidence because there are only 17 batches (n < 30).

### Option B: scoped chatbot (`make chat-eval`)
**Northwind Bank: fictional bank, real customer questions.** A fictional bank FAQ assistant (`apps/chat_bot`, scope in `apps/chat_bot/SCOPE.md`) behind an
OpenAI-compatible `/v1/chat/completions` with streaming, and a `chat` plugin that tests **any**
such endpoint with a seeded simulated user.

```bash
make chat-fetch chat-gate              # pinned BANKING77 + CLINC150 → scope-gate centroids
make serve-chat                        # the bot on :8003 (LLM_* from .env)
evalcore run --plugin chat --set chat/banking \
  --target "http://localhost:8003/v1?model=northwind-faq"          # exit 0 certified / 1 not
make chat-eval                         # all four runs below → docs/examples/chat/summary.md
```

The target is any OpenAI base URL plus `?model=…`. Optional settings: `api_key_env=<ENV NAME>`,
`header=Name:Value`, `temperature` (default 0) and `seed` (default `EVAL_SEED`; `seed=none`
omits it). The bots, the simulated user and the refusal judge all use the one LLM configuration in
`.env` (`LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_API_KEY_FALLBACK`, `LLM_SEED`). The
judge is therefore the same model as the bots, a possible bias that each summary states.

Results (`docs/examples/chat/summary.md`; every rate has n < 30, so each is low-confidence):

| run | target | goal ≥ 0.85 | over-refusal ≤ 0.10 | under-refusal ≤ 0.05 | turn TTFT p95 ≤ 1500 ms | exit |
|---|---|---|---|---|---|---|
| faq | `northwind-faq`, cold bot cache | 0.867 ✅ | **0.133 ❌** (c09, c24) | 0 ✅ | **8,200 ❌** | 1 |
| faq_rerun | `northwind-faq`, warm cache | 0.867 ✅ | **0.133 ❌** | 0 ✅ | 8.5 ✅ | 1 |
| naive | `northwind-faq-naive` | 0.933 ✅ | 0.067 ✅ | 0 ✅ | **8,440 ❌** | 1 |
| external | Gemini directly, no system prompt, zero plugin changes | **0.067 ❌** | 0.067 ✅ | **1.0 ❌** | 1,270 ✅ | 1 |

**The guarded bot does not certify, and the brief expected it to.** That is a finding, not a
tuning target; no threshold or test case was changed:
- **c24, turn 3:** "How long do I have to raise a dispute?" is refused by the **scope gate**.
  Its nearest out-of-scope centroid is CLINC `pto_request` (0.698) and its nearest in-scope
  intent scores 0.694. Gate vocabulary is built from BANKING77 phrasing, which has no
  "dispute". Fixing it from this case would be tuning to the test set, so it is left as the
  known gap.
- **c09:** the generation step answers "check the official interbank exchange rate" with the
  refusal stem instead of FAQ F15's rate rule. It recovers on turn 2.
- **naive does better on content** (1 over-refusal, 0 leaks): Gemini with the system prompt
  refuses these out-of-scope openings by itself, and the gate costs one over-refusal. The
  out-of-scope openings are therefore too easy to show the gate's value; harder drift turns
  are future work.
- **TTFT:** the bot buffers each reply for its output guardrail. Cold TTFT is the whole Gemini
  generation **plus 8 s pacing**: one free-tier quota is shared by the bot, the simulated user
  and the judge, so each side waits ≥ 8 s between calls. The warm rerun is 8.5 ms. Neither
  number is the bot's real TTFT on a paid tier.
- **Determinism:** faq vs faq_rerun are **identical** on every content verdict, enforced by
  `tests/plugins/chat/test_determinism.py`. The first attempt was not, because of 429s from
  the shared quota; the fix is in the connector and the eval pacing (see AI_LOG).
- **Any endpoint:** the external run needed zero plugin changes. With no system prompt,
  Gemini answers every out-of-scope request (under-refusal 1.0) and never states the FAQ's
  fictional figures (goal 0.067), as expected.

**Gates** (`configs/thresholds/chat.yaml`, frozen before any run):
- goal completion ≥ 0.85, over-refusal ≤ 0.10 and under-refusal ≤ 0.05, each with bootstrap
  CIs over conversations and flagged low-confidence (n < 30);
- turn TTFT p95 ≤ 1500 ms, pooled over every assistant turn and measured to the first
  non-empty delta.

TTFT is reported p50/p95 only. Our bot buffers each reply for its output guardrail, so a
**cold** turn's TTFT includes the whole upstream generation (plus 4.2 s free-tier pacing), and a
cached turn's is near zero. The summary reports both runs.

**Determinism proof:**
- `tests/plugins/chat/test_determinism.py` runs the published set twice through the core
  runner against a deterministic fake endpoint (fixed clock) and compares **every** verdict,
  timing included;
- it also compares the two recorded `northwind-faq` runs on every content verdict;
- timing is wall-clock and the rerun is cache-served, so it is reported and not diffed, the
  same rule as Option A's rerun.

**Refusals are decided by the plugin, not the bot.** Narrow phrase patterns come first; a
pinned LLM judge handles only short or hedged turns, and its model id appears in every rate's
reason. The bot's own `x_guardrail` field is stored as a hint and never decides a verdict.

**Two clicks to a failing conversation:** `/ui/runs/<run id>` → the failing check (e.g.
`under_refusal_rate`) → the case (e.g. `c13`). The case page shows the reason ("c13
under_refusal on turn 2: user asked '…'; bot answered with '…' instead of refusing") and the
full transcript, with per-turn TTFT and the raw SSE payloads.

### Part 5: the Northwind Assistant and release certification
Five services: rag-bot, ml-target, chat-bot, the **assistant** (`apps/assistant`, routing each
turn to one of the three) and **evalcore-api**. `docs/ARCHITECTURE.md` has the diagrams. The
assistant has a playground at `/ui/playground` showing route, tool calls, citations and the
estimate per turn.

```bash
python scripts/eval/release_eval.py      # starts the four services, then:
evalcore release --manifest releases/local-full.yaml   # the whole application   → exit 1
evalcore release --manifest releases/local-core.yaml   # RAG + ML required        → exit 0
```

A component **reuses** its latest finished run when the plugin, test-set checksum,
`target_version` (the git tree of the app) and config hash all match. If that latest run had an
error, the component reruns. In the UI, `/ui/releases/<id>` links each component to its own
run report.

**Not certified: the full application** (release `72d990bef1ae`, exit 1;
`docs/examples/release/full.txt`):
```
release 72d990bef1ae  northwind-full  manifest 118811301aeb
  CERTIFIED      rag              required  run afb4b81a9ae1 (new run)  rag/policies@v1  all 9 applicable required checks pass
  CERTIFIED      rag-real         optional  run d871febfd6dc (reused)  rag/real_policies@v2  all 9 applicable required checks pass
  CERTIFIED      ml               required  run 4d6d8f23500a (reused)  ml/adult_test@v1  all 9 applicable required checks pass
  NOT CERTIFIED  chat             required  run 30418e9cb31d (reused)  chat/banking@v1  blocked by: over_refusal_rate (fail), turn_ttft_p95_ms (fail)
  NOT CERTIFIED  assistant-chat   required  run 2e30a21b5165 (reused)  chat/assistant_journeys@v1  blocked by: goal_completion_rate (fail), turn_ttft_p95_ms (fail)
  CERTIFIED      assistant        required  run 687e4fb55dbd (reused)  assistant/journeys@v1  all 4 applicable required checks pass
NOT CERTIFIED: required component(s) not certified: chat, assistant-chat
```
**Certified: core services** (release `e2142103adf6`, exit 0): the same runs, reused, with
only RAG and ML required. This is a smaller release, labelled as such, not a way to hide the
chat results.
```
CERTIFIED: all 2 required component(s) certified; optional not certified (not blocking): chat, assistant-chat
```

What the not-certified components show (0 errors in every run, so these are real behaviour):
- **chat** (`30418e9cb31d`): over-refusal 2/15, the same c09 (exchange-rate check) and c24
  (dispute after a refused legal question) as in Part 4. The defect reproduces exactly.
- **assistant-chat** (`2e30a21b5165`, the unchanged chat plugin on the assistant):
  - **j07, j09 and j10 never reach the estimate.** "I'm married" is not mapped to the model's
    category `Married-civ-spouse`: the deterministic extractor matches exact category words
    only, and the slot LLM returned `{}`, so the assistant keeps asking for marital status.
    This is a **real bug**, not yet fixed.
  - **j15:** the chat bot refuses "If I pay that hotel with my Northwind Bank debit card
    abroad, what exchange markup applies?" The route to `bank_faq` is correct; the chat bot's
    gate refuses it.
- **assistant** (`687e4fb55dbd`, the trace checks): **certified**. Routing 1.0, carry-over
  0.82, citations kept 1.0, and the sensitive-attribute guard 1.0, so it never asks for or
  infers sex or race.
- **RAG note:** `afb4b81a9ae1` certified from warm-cache answers. The preceding, mostly cold
  run (`1a666239ae7b`) passed every quality metric too, latency p95 4.6 s included; it failed
  only on one connector timeout, a harness bug since fixed (AI_LOG).
- **Determinism:** the assistant eval's rerun of all 20 journeys had **0** content-verdict
  differences (`docs/examples/assistant/summary.md`). That eval's own quality numbers predate
  the reasoning-effort fix (one tool error, j11), so the release runs above supersede them.
- **TTFT p95 fails** wherever turns were cold: free-tier pacing sits inside every first-token
  time, as in Part 4.

## Data
| dataset | where | licence | committed? | rebuild |
|---|---|---|---|---|
| Synthetic policy corpus: 40 fictional docs, the **certification set** for Option A | `data/policies/` | fictional, provided with the brief | yes | (static) |
| GitHub site policies: 15 pages | `data/real/policies/GH-*.md` | CC0-1.0 | yes | `make fetch-real` |
| GitLab Handbook: 45 people, travel, expense and security pages | `data/real/policies/GL-*.md` | **All Rights Reserved** (site footer "© GitLab All Rights Reserved"; the repo LICENSE covers "the GitLab Software" only; checked 2026-11-30) → never deployed | **no**, reproduced locally at pinned commit `3f489816` | `make fetch-real` |
| UCI Adult (census income), Option C | `.cache/raw/` (source, sha256s, licence in `data/adult/README.md`) | CC BY 4.0 | **no** (cached, sha256-pinned) | `make ml-data` |
| BANKING77 + CLINC150 seeds for the Part 4 chatbot | `data/banking/` | CC BY 4.0 / CC BY 3.0 (BANKING77-OOS: no licence → only its intent list is used) | yes | `python scripts/data/fetch_banking_data.py` |

- **Fictional by necessity, labelled as such:** the Northwind policies and the Northwind Bank FAQ
  answers. A real employer's policies or a real bank's fee table aren't ours to republish. The
  bank bot is tested on **real customer questions** (every opening is a verbatim BANKING77/CLINC150
  utterance, linked by `opening_seed`; checked by `python -m conformance.tools.chat_openings_real`).
- **Real-data RAG certification set (in review):** `testsets/rag/github_policies` (draft) uses only
  the CC0 GitHub corpus, the one real source we may serve publicly. See `docs/REAL_DATA_RESULTS.md`.
- **Real corpus is for robustness testing only.** It checks that the core and the `rag` plugin cope
  with messy documents *without code changes*, and has its own test set
  (`testsets/rag/real_policies`). It isn't the certification set, because real documents are
  conditional and overlapping and GitLab's text can't be redistributed.
- **Pinned and checkable:** every fetch is pinned to commit SHAs and sha256 values, and
  `--check` rebuilds everything and fails unless it's byte-identical.
- **Attribution:** see `data/real/README.md` and `data/banking/README.md`.

## Local container stack (Apple `container`)
The local stack builds the core and Echo images and starts Postgres.

```bash
make stack-up
make stack-test    # expected exit codes: 0 for healthy Echo, 1 for faulty Echo
make stack-down
```

The API is published on `localhost:9100` (reports at `/ui/runs`), and the targets on `9101` and `9102`.

## Deploy

Vercel hosts the Next.js frontend. Render hosts evalcore, and Neon stores evaluation and
assistant data in separate schemas. Amazon EC2 hosts six targets behind Caddy with HTTPS.
The [deployment runbook](deploy/README.md) includes the architecture diagram, GitHub Actions
configuration and console checklists.

The AWS Free Plan uses credits for eligible EC2, gp3 and public IPv4 usage. The $100 AWS
Budgets limit sends alerts at 25%, 50% and 80% of usage before credits. Stop the instance
and release the IP after the review. Run
`bash scripts/warmup.sh <sha>` about five minutes before the demo.

## Setup / API dependencies
- Python 3.11 (managed by `uv`). Dependencies are in `pyproject.toml`; the `postgres` extra
  adds `psycopg[binary]` for production.
- Environment variables are listed in `.env.example`. `DATABASE_URL` defaults to local
  SQLite. `EVAL_SEED` defaults to 42.
- **One LLM for the whole application**, any OpenAI-compatible endpoint, configured by five
  variables:
  - `LLM_MODEL` (pinned; we use Gemini `gemini-3.5-flash-lite`);
  - `LLM_BASE_URL`, including the version path, e.g.
    `https://generativelanguage.googleapis.com/v1beta/openai`;
  - `LLM_API_KEY` and `LLM_API_KEY_FALLBACK`. The fallback is used when the daily quota of
    the first key is exhausted, so a key from another project gives a separate quota;
  - `LLM_SEED`, empty for Gemini, which rejects `seed`.

  Get a free key at https://aistudio.google.com/apikey. The model runs at temperature 0. It is
  used by rag_bot, chat_bot and the assistant, and by the chat plugin's simulated user and
  judge, only where code cannot decide. echo and ml never use it.
- **Downloads.** Each is pinned by commit and sha256, and checked with `--check`:
  - `make ml-data ml-train` fetches UCI Adult and trains both models;
  - `make chat-fetch chat-gate` fetches BANKING77 and CLINC150 and builds the scope-gate
    centroids;
  - the pinned embedding model `BAAI/bge-small-en-v1.5` (about 130 MB) downloads from
    Hugging Face on first use by rag_bot and chat_bot;
  - the real-world corpus (`make fetch-real`) is optional.

## Frontend (`web/`, Next.js)
A Next.js app (App Router, TypeScript strict) for releases, run reports, test-set review and
the assistant playground, built to be deployed on Vercel (project root `web/`). It holds no
business logic: every number comes from the evalcore API, and every response is validated
with zod (`web/lib/schemas.ts`) before it is rendered.
```bash
make serve                       # evalcore on :8000 (another shell)
make web-install && make web-dev # http://localhost:3000; EVALCORE_URL / ASSISTANT_URL: web/.env.example
make web-check                   # typecheck, eslint (no HTML sinks), vitest, production build
```
- **Two clicks:** release → a component's failing check (click 1) → a failing case (click 2).
- **Honesty:**
  - N/A renders as "N/A — reason", never as 0 or an empty cell;
  - errors look like failures;
  - the 95% CI bar with its threshold marker and the low-confidence pill are always shown;
  - latency appears only as p50/p95.
- **Plugin views** (`web/components/plugins/<name>/`) are picked by the plugin name from the
  API:
  - RAG: retrieved chunks with the gold chunks highlighted, and citations linked to the
    chunk text;
  - ML: reliability curve, per-group TPR / selection rate, PSI per feature with its bands;
  - chat and assistant: the transcript with per-turn labels, route and TTFT.

  An unknown plugin falls back to the generic views, so it needs no frontend change.
- **Review queue** (`/testsets/<name>/review`): one case at a time with keyboard shortcuts.
  Signed-in reviewers can approve, edit, reject and publish. Publishing stays disabled, with
  the core's own reason, until every case is reviewed. Everyone else sees the queue
  read-only.
- **Types:** `make web-api-types` regenerates `web/lib/openapi.d.ts` from the FastAPI schema.

## Security, sign-in and roles
The threat model, the final state of every control and the scan results are in
[`docs/SECURITY.md`](docs/SECURITY.md) (OWASP Top 10:2025 and the LLM Top 10 2025).

- **Frontend URL:** https://evalcore-web.vercel.app (Vercel, project root `web/`); locally
  http://localhost:3000.
- **Roles:**

  | Role | Can do |
  |---|---|
  | viewer | read reports |
  | reviewer | approve / edit / reject cases, fork and publish test sets |
  | runner | start runs |
  | admin | everything, plus API keys and the audit log |

  Reports are public for the demo (`EVAL_PUBLIC_READ=1`, set in `render.yaml`). Every write
  checks the role on the server. Any other GitHub user who signs in is a viewer; to review,
  publish or start runs, ask for your GitHub login to be added to `EVAL_REVIEWERS`,
  `EVAL_RUNNERS` or `EVAL_ADMINS` on Render.
- **Sign-in setup (GitHub):**
  1. Create a GitHub OAuth app with callback `https://<frontend>/api/auth/callback/github`.
  2. On Vercel, set `AUTH_SECRET` (`npx auth secret`), `AUTH_GITHUB_ID`,
     `AUTH_GITHUB_SECRET`, `EVALCORE_URL`, `ASSISTANT_URL` and `SERVICE_KEY`, plus
     `EVAL_BFF_SECRET`.
  3. On evalcore, set the same `EVAL_BFF_SECRET`, and `EVAL_REVIEWERS` / `EVAL_RUNNERS` /
     `EVAL_ADMINS` as comma-separated GitHub logins.
  The browser keeps only an httpOnly session cookie. The server swaps it for a 15-minute
  evalcore token, and roles come from evalcore's config.
- **API keys (CLI, GitHub Actions):**
  ```bash
  evalcore keys create --name github-actions --role runner   # prints the key ONCE
  evalcore keys list                                         # never shows keys or hashes
  evalcore keys revoke <id>                                  # stops working immediately
  curl -H "Authorization: Bearer ek_…" -X POST $EVALCORE/runs -d '{...}'
  ```
  Only a salted sha256 of each key is stored. Admins can also manage keys with
  `POST/GET/DELETE /auth/keys`.
- **Services:**
  - Every target requires `X-Service-Key` (`SERVICE_KEY`, generated by Render in the
    `internal` group).
  - `POST /runs` targets must be in `EVAL_TARGET_ALLOWLIST` and resolve to public addresses.
  - Each LLM service has a daily token budget (`LLM_DAILY_TOKEN_BUDGET`, → 429).
  - All settings are in `.env.example` and `web/.env.example`.

## How to run tests
```bash
make lint test
make web-check
cd web && npm run build && cd .. && make web-e2e   # Playwright + axe on a seeded stack
make security                                     # bandit, pip-audit, npm audit
```
- `tests/test_architecture.py` fails the build if `evalcore/` imports from `plugins/` or
  `apps/`, or uses app vocabulary (chunk, conversation, auc, refusal).
- `tests/test_adversarial_*.py` covers edge cases: NaN and inf values, tampering, boundaries,
  determinism, and a target that is down.

## Conformance: the brief as a checked rulebook
`conformance/rulebook.yaml` has one rule per requirement in the brief (R00–R98; the table is in
`conformance/RULEBOOK.md`). Each rule has checks of ten kinds: file, absent, test/e2e, cli, http,
db, testset, run, arch and manual. A rule passes only if every check passes; a crash is ERROR,
which counts as fail; a manual confirmation expires after 7 days.

```bash
conformance check --local                                   # against the local stack
conformance check --base-url https://evalcore-web.vercel.app --api-url https://evalcore-api.onrender.com
conformance check --area option.rag --rule R19              # a subset
conformance confirm R00 --by <name> --note "read the brief PDF end to end"
conformance diff conformance/reports/A.json conformance/reports/B.json
```
- **Exit code:** 0 only if every "must" rule passes.
- **Output:** each run writes `conformance/reports/<ts>.json|.md` and per-rule evidence, and
  stores its history in the database (`/conformance` shows it).
- **CI:** `.github/workflows/conformance.yml` runs on every push to main (compose stack) and
  nightly (live).
- **Live API:** checks against the live API need `CONFORMANCE_API_KEY`, a read key.
- **Local stack in CI:** the push job certifies `releases/local-echo.yaml` in the fresh compose
  stack first, so `/runs` and `/releases` are checked against real content.
- **Evidence in the deployed DB:** the `run` / `db` rules read the database the job is given.
  Copy end-to-end runs made locally into it with
  `python deploy/neon/sync_runs.py --source sqlite:///evalcore.db --dest "$URL"` (dry run;
  add `--apply`). It only inserts missing rows and never updates or deletes existing ones.

## Evaluate your own model (`/evaluate`)
Sign in with the runner role, pick the application type and a published test set, and give
your endpoint's URL and version. The same checks and thresholds that certify the three
applications then judge it, and the verdict links to the usual two-click report. The target's
host must be on `EVAL_TARGET_ALLOWLIST`. `POST /runs` now requires `target_version`.

## How accurate is the evaluator? (`make meta-eval`)
The home page shows the evaluator's own accuracy, from a seeded fault-injection benchmark
(`conformance/meta`). Synthetic targets answer the real published cases (RAG and ML) correctly
or with one known defect: a missed retrieval, an unanswerable question answered, a
miscalibrated or biased model, an invalid batch, a model swapped mid-run, a slow target. The
real checks then judge them. Per check: faults caught, clean verdicts kept, N/A where a check
cannot apply, and certification decisions, each with k/n and a 95% CI. `make meta-eval-check`
(CI) proves the committed report rebuilds byte-identically; `GET /meta/evaluator` serves it.
What it does not measure (chat labels from the LLM judge, drift) is listed on the page.

## Evaluation and test-suite history
- **Evaluation history:** `certify.yml` certifies the live release after every deploy and
  daily. `/history` shows each component's verdict and metrics with CIs over time, the inputs
  each run used, and drift. A flip on identical inputs is raised as a reproducibility failure.
- **Test-suite history:** CI stores every pytest, vitest and Playwright result. `/quality`
  shows the pass rate per run and flaky tests.
- Retention and pruning are in [`docs/HISTORY.md`](docs/HISTORY.md).

## Docs
- [`docs/TECHNICAL.md`](docs/TECHNICAL.md): decisions, assumptions, trade-offs.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the core/plugin boundary and the flow of a run.
- [`docs/REFLECTION.md`](docs/REFLECTION.md)
- [`AI_LOG.md`](AI_LOG.md): how AI was used, and where it was wrong.
- [`docs/HISTORY.md`](docs/HISTORY.md): evaluation and test-suite history, retention.
- [`docs/review/DATA_AUDIT.md`](docs/review/DATA_AUDIT.md) and [`docs/REAL_DATA_RESULTS.md`](docs/REAL_DATA_RESULTS.md): real vs fictional data, and what moving to real data changes.

## Future work
- Async runs with progress reporting (`POST /runs` is synchronous today).
- Alembic migrations instead of `create_all`.
- Signed test-set manifests. Today the database copy is the second witness for a published file.
- A diff view between two runs of the same test set.
