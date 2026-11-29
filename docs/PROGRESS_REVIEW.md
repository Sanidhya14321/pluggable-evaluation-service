# Progress review (Part 6 step 8)

## Scorecard (from docs/COMPLIANCE.md, counted from its 58 rows)
| area | rows | ✅ | 🟡 | ❌ |
|---|---|---|---|---|
| Core (R01–R14) | 14 | 13 | 1 (R03) | 0 |
| Option A, RAG (R15–R19) | 5 | 5 | 0 | 0 |
| Option B, chat (R20–R24) | 5 | 4 | 1 (R24) | 0 |
| Option C, ML (R25–R29) | 5 | 5 | 0 | 0 |
| Deliverables (R30–R48) | 19 | 13 | 4 (R43, R44, R47, R48) | 2 (R30, R46) |
| Submission + demo (R49–R58) | 10 | 8 | 1 (R56) | 1 (R50) |
| **total** | **58** | **48** | **7** | **3** |

At the independent audit the count was ✅ 42 · 🟡 13 · ❌ 3. Seven documentation rows were fixed
afterwards, each citing the file where the fix lives.

## What's solid: show these first
1. **`scripts/verify_core.sh` runs every core requirement and prints ALL PASS**
   ([core-local.txt](verification/core-local.txt)). It covers lock + tamper detection, fork →
   v2, the review gate, NA-not-0, crash → error → exit 1, two clicks, core untouched per
   plugin, determinism, and CIs.
2. **The pluggability proof:** `git diff --stat 5dee6c2 bfce08a -- evalcore/` is empty
   across four plugins (rag, ml, chat, assistant), and `tests/test_architecture.py` enforces
   it.
3. **Honest negative results, kept:**
   - northwind-faq is **not certified** (over-refusal 0.133, real gate/prompt defects), and no
     threshold was moved;
   - logreg fails accuracy and the equal-opportunity gap while gbm certifies
     (`docs/examples/ml/summary.md`).
4. **Independent review loops that found real bugs:**
   - core-guardian found reuse ignoring the target URL, and YAML injection via `${VAR}`;
   - test-author found 8 assistant/release bugs.

   All are fixed, with regression tests (AI_LOG).
5. **13/13 demo edge cases give an honest result with no crash**
   ([edge-cases.txt](verification/edge-cases.txt)), and a 1,157-test suite runs in about
   30 s.

## Open gaps, ranked by how much a reviewer would care
| gap | impact | effort | decision |
|---|---|---|---|
| R30/R50: **not deployed**, no live URLs | high: a deliverable | user: Render Blueprint + the two keys in the `llm` env group; then rerun `verify_core.sh` with URLs | **fix now (user)**; I verify after |
| Part 5 runs | done: full release **not certified** (chat, assistant-chat), core release **certified**; the assistant trace checks certified | — | **done** (README Part 5) |
| R46/R47/R48 REFLECTION, R43/R44 AI_LOG summary | medium: a deliverable, and **must be in your own words** | drafts in `docs/drafts/` | **fix now (user)**: rewrite and copy into place |
| R03: 4 LLM-written cases in `rag/real_policies@v2` were reviewed by an auto-check, not a person | medium: an honesty rule | fork → read r09/r16/r21/r23 → `evalcore testset review` → publish v3 | **fix now (user)**: only a person may review; or document it as a known limitation of the robustness set (it is not the certification set) |
| R32 | done: `run.llm_model` = gemini-3.5-flash-lite on the release runs | — | **done** |
| R24: timing verdicts differ cold vs warm cache (content identical) | low: wall-clock is not a content verdict | compare two warm runs too | **document** (the README and TECHNICAL already say so) and add a warm-vs-warm comparison in the rerun |
| R56: GitHub `main` is behind local | high at submission | `git push`; share with the reviewers | **fix now (user)**: push when you're ready (I don't push without being asked) |
| assistant slot filling: "I'm married" is never mapped (j07, j09, j10 fail) | medium: a real assistant bug | a code-first synonym list for marital status/workclass; record slot-LLM failures in the trace | **awaiting the user's go-ahead** (fixing after seeing the eval, then rerunning, risks tuning to the set) |
| Hindi refused by both bots; the chat bot over-refuses in Hindi | low for the brief, real for users | multilingual embeddings / gate examples | **document** as a known limitation (DEMO.md) |
| ml model sha differs between a local and an image build (same data, different platform) | low | pin by a training-data hash plus a platform note | **document** (AI_LOG) |

## Risks for the live demo
| risk | mitigation |
|---|---|
| Render free-tier cold starts (30–60 s) | open every `/health` beforehand; the run sheet says when |
| Gemini daily quota runs out mid-demo | `LLM_API_KEY_FALLBACK` from a second project; every verdict demo uses recorded or cached runs |
| Cache misses change LLM outputs | no prompt or config edits live; the threshold drill doesn't touch the LLM |
| A rate-limit 429 during the assistant demo | every service waits out per-minute 429s; the playground shows the graceful "couldn't reach …" message, never a crash |

## Final submission checklist
- [ ] Repo shared with the reviewers, and `main` pushed (local is ahead of origin)
- [ ] README live URLs filled in and `/health` responding (after the Render deploy)
- [x] All tests green on a clean clone (`make test`: 1,157 passed; the network tests skip)
- [x] Example runs committed (`docs/examples/`), including the certified and not-certified releases
- [x] No secrets in the repo (`.env` is gitignored; `.env.example` has empty keys)
- [ ] AI_LOG summary and REFLECTION in your own words (drafts in `docs/drafts/`)
- [ ] Last commit tagged `submission`, after your edits
