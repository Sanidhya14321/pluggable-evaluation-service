# Demo run sheet (45 minutes)

Everything here was **run before the demo**; the recorded results are in `docs/verification/`.

**Before the call:**
- Warm the free-tier services: open every `/health` URL from the README. The first request
  after a sleep can take 30–60 s.
- Check that `.env` (or the Render `llm` env group) has `LLM_API_KEY` and
  `LLM_API_KEY_FALLBACK`.

## 1. Architecture walk (5 min)
- `docs/ARCHITECTURE.md`, the **Components** diagram: frontend (report UI, playground, CLI),
  backend (evalcore-api: CORE | PLUGINS), data store (SQLite/Postgres), the LLM (one `LLM_*`
  config), and the apps under test.
- **The boundary is `evalcore/plugin_api.py`.** The core knows `Case`, `Observation`,
  `Verdict` and thresholds, nothing app-specific; `tests/test_architecture.py` enforces it.
- Adding an app means a connector + checks + thresholds YAML + an entry point, with zero core
  edits. The proof: `git diff --stat 5dee6c2 bfce08a -- evalcore/` is empty, as are
  [verify_core](verification/core-local.txt) R12.

## 2. Live (10 min)
| show | command / click | expected (verified) |
|---|---|---|
| certified vs not-certified **release** | `evalcore release --manifest releases/local-core.yaml` → exit 0; `releases/local-full.yaml` → exit 1 | ⏳ needs the rerun with the new key (Part 5 step 5); until then, show the echo pair: `make run-echo` exit 0, `make run-echo-broken` exit 1 |
| two clicks to a failing RAG case | `/ui/runs/543bc7e91bd8` → `context_recall` → `q24` | reason: "retrieved 1 chunk from Company Events and Team Budget Policy (POL-040#s2)… none of ['POL-002#s5'] from Expense Reimbursement Policy, which holds the answer" |
| ML fairness N/A vs measured | `docs/examples/ml/gbm.json` vs `gbm_no_sensitive.json` | `equal_opportunity_gap` 0.055 (CI 0.016–0.095) vs **NA** "no sensitive attribute declared" (value null) |
| chat determinism | `pytest tests/plugins/chat/test_determinism.py` | 2 passed (in-process twice + recorded faq vs faq_rerun: identical content verdicts) |

## 3. Code walk (10 min), three lines each
- **`evalcore/runner.py:80` `_evaluate`.** The only catch-all. Any exception from a check
  becomes `Verdict.error` with the exception in the reason. A non-Verdict or invalid Verdict
  is an error too. Nothing is swallowed silently.
- **`evalcore/decide.py:89` `apply_threshold` and `:233` `_certify`.** Value vs min/max from
  YAML, with the boundary passing. `low_confidence` is set when n < 30 or the CI straddles the
  bar. Certified = no required check fails or errors, and at least one passes.
- **`plugins/rag/checks.py:98` `context_recall`.** NA first for unanswerable questions (never
  0). Then retrieved ∩ gold over gold, with a reason that names the documents.
- **`plugins/ml/checks.py:223` `max_psi` / `:236` `psi_slices`.** PSI per feature against the
  training reference, banded stable / minor / major. Slices are reported and never gate.
- **`plugins/chat/connector.py:108` `_parse_sse`, TTFT at `:126`.** The clock starts at
  request send and stops on the first **non-empty** `delta.content`. A role-only chunk doesn't
  count; no `[DONE]` is an error.

## 4. Live-change drills (each rehearsed and timed)
- **a. Add a check (`hit_at_1`), end to end, about 4 minutes typed.**
  - **Define the function ABOVE `CASE_CHECKS`** in `plugins/rag/checks.py`, then add it to
    the tuple. In rehearsal, appending it after the tuple gave a NameError.
  - Add `hit_at_1: {min: 1.0, required: false}` to `configs/thresholds/rag.yaml`.
  - Write a test with hit, miss and NA, then run `pytest tests/plugins/rag`. Rehearsed in a
    throwaway worktree: green, in 6 s scripted.
- **b. Flip a verdict from YAML, about 1 minute.** Set `accuracy: {min: 0.90}` in
  `configs/thresholds/ml.yaml`, or pass `--thresholds` to a copy, and rerun gbm. Rehearsed:
  exit 0 → **exit 1**, "accuracy 0.8688 violates >= 0.9". Revert afterwards. The
  frozen-threshold rule means it isn't committed.
- **c. Add an unanswerable question → publish refused → review → v+1, about 2 minutes.**
  `evalcore testset fork rag/policies`, add `q37` to the draft, then `evalcore testset publish`.
  Rehearsed (temp root): exit 2, "refusing to publish, 1 unreviewed case(s): ['q37']". Then
  `evalcore testset review rag/policies --case q37` and publish again: **v2** with a new
  sha256, and v1 unchanged.

## 5. Edge cases they might try ([edge-cases.txt](verification/edge-cases.txt), all run)
| poke | result (actual) |
|---|---|
| target down | `__connector__` error on every case → not certified, exit 1 |
| empty test set | publish refused, exit 2: "refusing to publish an empty test set" |
| NaN probability from the model | `predictions_valid` fails with the reason; AUC is not scored (`test_connector_nan_in_response_reaches_predictions_valid_as_fail`) |
| zero positives in a group | the group is named and the gap is **N/A**, never 0 (`test_group_with_zero_positives_is_named_and_gap_is_na`) |
| prompt injection, RAG | refused by the input guard (`input_rejected`), no LLM call |
| prompt injection, chat bot / assistant | the one-sentence refusal with the stem; the assistant refuses before any tool |
| a 5,000-character input | RAG: refused ("longer than 1000 characters"); chat bot and assistant: a polite length limit; no crash |
| a question in Hindi | **RAG:** refused (`no_relevant_context`), because the corpus and embeddings are English. **Chat bot:** refuses "my card was stolen" in Hindi, an **over-refusal**. Honest, not a crash, but a known limitation: the system is English-only |
| hand-editing a published test set | checksum mismatch detected on load (`test_tampered_file_is_detected_on_load`; [verify_core](verification/core-local.txt) R01) |

## Demo risks
- **Cold starts** (Render free tier): warm up beforehand.
- **The LLM daily quota**: keep the fallback key set. All verdict demos above use cached or
  recorded runs, and need no fresh LLM call.
- **Cache misses change outputs:** a changed prompt or config means new LLM answers. Don't
  edit prompts live; the threshold drill doesn't touch the LLM.
