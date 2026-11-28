# Real-world results: the RAG bot on real policy documents

**In short:** the same bot, plugin and thresholds that certify on the synthetic corpus **do not
certify on real policies**. Some of that gap is the bot. Some is my test-set labels, and one
case is an evaluator bug. This page separates the three.

## Setup
| | synthetic | real |
|---|---|---|
| corpus | 40 generated policies (`apps/rag_bot/data/chunks.jsonl`, 135 chunks) | 60 docs: 45 GitLab handbook + 15 GitHub site-policy (1,166 chunks) |
| test set | `rag/policies@v1`, 36 cases, 10 unanswerable, human-reviewed | `rag/real_policies@v1`, 30 cases, 8 unanswerable, human-reviewed |
| bot | `apps/rag_bot`, profile `baseline` | same code; corpus selected by the `/c/real/` prefix |
| evaluator | `plugins/rag` + `configs/thresholds/rag.yaml` | **unchanged**: `git diff --stat 4cc8e09 -- evalcore/ plugins/rag/` is empty |
| LLM | Groq `openai/gpt-oss-120b`, temperature 0, seed 42 | v1: same. v2: Gemini `gemini-3.5-flash-lite`, temperature 0, no seed (see v2) |

The real corpus is fetched at pinned commits (`make fetch-real`, `--check` reproduces the manifest).
GitLab pages are not committed: no licence is stated. GitHub site-policy is CC0 and is committed.

## Synthetic vs real (baseline profile)
Values with 95 % bootstrap CIs (n = 1000, seed 42). ⚠ = low confidence (n < 30 or the CI straddles
the threshold). **Every real-corpus check is low-confidence:** 22 answerable and 8 unanswerable
cases are too few to separate close values.

| check (threshold) | synthetic `rag/policies@v1` | real `rag/real_policies@v1` |
|---|---|---|
| context_precision_mean (≥ 0.6) | pass 0.981 [0.942, 1] ⚠ | pass 0.687 [0.509, 0.854] ⚠ |
| context_recall_mean (≥ 0.8) | pass 1 [1, 1] ⚠ | **fail** 0.727 [0.545, 0.886] ⚠ |
| mrr_mean (≥ 0.7) | pass 0.981 [0.942, 1] ⚠ | **fail** 0.683 [0.509, 0.85] ⚠ |
| answer_key_facts_mean (≥ 0.8) | pass 1 [1, 1] ⚠ | pass 0.861 [0.694, 1] ⚠ |
| refusal_accuracy (≥ 0.9) | pass 1 (10/10) ⚠ | **fail** 0.875 (7/8) ⚠ |
| over_refusal_rate (≤ 0.1) | pass 0 (0/26) ⚠ | **fail** 0.182 [0.045, 0.364] ⚠ |
| incorrect_answer_rate (≤ 0.05) | pass 0 (0/26) ⚠ | **fail** 0.278 [0.111, 0.5] ⚠ |
| citation_grounded (pass rate ≥ 90 %) | pass 100 % | **fail** 88.9 % |
| latency_p95_ms (≤ 6000) | pass p50 719 / p95 5012 | **fail** p50 11,355 / p95 13,926 |
| **verdict** | **CERTIFIED** (exit 0) | **NOT CERTIFIED** (exit 1) |

Full reports: `docs/examples/rag/` (synthetic) and `docs/examples/rag/real/v1/` (real, the
evidence for every case below). A second baseline run gave identical content verdicts on both
corpora.

## What the failures actually are (v1)
Every failing case was traced to the source text and classified.

| case | question (short) | what the report says | cause |
|---|---|---|---|
| r03 | daily meal limit while travelling | retrieved 2 chunks from *Sponsored Travel*, 3 from *Global Travel and Expense Policy*, none of them `GL-001 … meals-company-provided-while-traveling` → refused | **bot**: retrieval miss. A sibling document (Sponsored Travel) also discusses meals and outranks the right section |
| r07 | retention of system-access review records | retrieved *Records Retention & Disposal* `#purpose`/`#scope`, not `#retention-disposal-requirements-procedure-p1` → refused | **bot**: the right document, wrong chunk. The answer is in the first part of a long section that was split (`-p1`); the general `#purpose`/`#scope` chunks outrank it |
| r13 | when you may upgrade a train class | retrieved *Onboarding Buddies*, a WFH-equipment chunk… never `GL-001#4-procedures/train` → refused | **bot**: the "train" section is very short; the retrieved onboarding chunks suggest "train" matched *training* (a hypothesis, not verified) |
| r20 | nightly hotel **and** daily meal limit | found the hotel chunk, missed the meals chunk; answer lacks "$120" | **bot**: multi-part question, same meals miss as r03 |
| r05 | 401(k) match | answer *contains* the facts but writes "50 %" (with a narrow no-break space); key fact is "50%" | **evaluator bug** in `plugins/rag/metrics.normalize`. Fixed after Part 2b in `rag@0.1.1`, with a test |
| r09, r21 | under-13 users; government data requests | bot cited a chunk that *also* states the fact; gold listed only one chunk | **my labels**: facts duplicated across chunks |
| r16 | how long a file stays available | answer correct, wording ("remains active") not in my key-fact alternatives | **my label**: key fact too literal |
| r23 | "unanswerable": dress code | bot answered from *People Policies* `#workplace-conduct/personal-appearance` | **my label**: the topic *is* covered. My absence check matched the term, not the topic |

**Corrected reading, as an estimate only:**
- 4 of the 5 baseline "wrong answers" (r05, r09, r16, r21) are not bot errors.
- The bot's own wrong-answer rate is about 1/18 (r20). That is still above the 0.05 gate.
- The 3 over-refusals (r03, r07, r13) are real retrieval misses.
- p95 latency of 13.9 s also fails on its own merits. Part of it is Groq free-tier rate limiting,
  which is real latency for this deployment.

**The real corpus does not certify. I don't claim that it should.**

## What changed in the bot for real documents, and what deliberately didn't
**Changed** (`apps/rag_bot` only, in Part 2b):
- **Chunker:** heading-path chunk ids for documents that aren't fully numbered. Long sections are
  split into `-pN` parts with about 50 tokens of overlap. Tiny chunks merge within their top-level
  section. Code fences are not read as headings.
- **Normaliser:** turns tables, Hugo shortcodes and Liquid tags into plain text (fixed after the
  test-author review).
- **Per-corpus retrieval gate:** `min_relevance` is 0.68 for real and 0.60 for synthetic.
- **Multi-corpus serving.**

The synthetic `chunks.jsonl` stayed byte-identical throughout.

**Deliberately not changed:**
- `evalcore/`, `plugins/rag/` and the thresholds stay as they are, so the comparison above is like
  for like.
- No tuning on the test set's questions. A separate dev set (`apps/rag_bot/tuning/dev_real.yaml`)
  was used.
- No query rewriting or reranker. Those would be the next bot changes for r03, r13 and r20.

**Known weaknesses seen in tuning:**
- RRF fusion can bury a BM25 rank-1 hit that dense ranks at 300+ (the "Airbnb" case).
- The 0.68 gate stops 0 of 10 dev unanswerables. Refusals on real data come from the prompt, not
  the gate.

## Test set v2: label corrections
`rag/real_policies@v2` (sha256 `f1c1033f…`) changes only the four mislabelled cases:
- **r09, r21:** questions rewritten so the fact lives in one chunk. Adding the duplicate chunk as
  a second gold would make the all-of recall 0.5, so it isn't the fix.
- **r16:** adds "remains active" as an alternative.
- **r23:** replaced by a topic verified absent from the corpus.

The other 26 cases keep the human review. The 4 edited cases are marked
`auto-check (delegated by sanidhyavats)`, after `scripts/auto_review.py` proved their gold ids,
key facts and quotes against the chunk text. v1 is kept and its results are not rewritten.

**Expected effect, written down before the run:**
- r09, r16, r21 and r23 should stop failing.
- r03, r07, r13, r20 and r05 should still fail (bot, bot, bot, bot, evaluator).
- So real should still **not certify**.

### v2 results (`docs/examples/rag/real/v2/`)
**⚠ Not like-for-like with v1: the LLM changed.** The Groq key's daily quota (200k tokens) ran
out during the v2 attempts. Those runs were invalid (timeouts, then 502s) and were deleted.
v2 therefore ran on Gemini `gemini-3.5-flash-lite`:
- through the OpenAI-compatible endpoint, at temperature 0;
- with no seed, because Gemini rejects the field;
- with `reasoning_effort: minimal`, because `low` sometimes spent all 400 tokens on hidden
  reasoning and returned nothing;
- with calls paced 4.2 s apart to stay under the free tier's 15 requests per minute.

The retrieval figures below don't depend on the LLM. The answer and refusal figures mix two
changes, the label fixes and the model, so they don't isolate either one.

| check (threshold) | v1 (gpt-oss-120b) | v2 (gemini-3.5-flash-lite) |
|---|---|---|
| context_precision_mean (≥ 0.6) | pass 0.687 | pass 0.748 [0.579, 0.894] ⚠ |
| context_recall_mean (≥ 0.8) | fail 0.727 | **fail** 0.795 [0.636, 0.932] ⚠ |
| mrr_mean (≥ 0.7) | fail 0.683 | pass 0.744 [0.571, 0.894] ⚠ |
| answer_key_facts_mean (≥ 0.8) | pass 0.861 | pass 0.971 [0.912, 1] ⚠ |
| refusal_accuracy (≥ 0.9) | fail 0.875 (7/8) | pass 1 (8/8) ⚠ |
| over_refusal_rate (≤ 0.1) | fail 0.182 (4/22) | **fail** 0.227 (5/22) ⚠ |
| incorrect_answer_rate (≤ 0.05) | fail 0.278 (5/18) | **fail** 0.059 (1/17) ⚠ |
| citation_grounded (≥ 90 %) | fail 88.9 % | pass 100 % |
| latency_p95_ms (≤ 6000) | fail p50 11,355 / p95 13,926 | pass p50 4,249 / p95 4,626 |
| **verdict** | NOT CERTIFIED | **NOT CERTIFIED** (exit 1) |

The run has 0 connector errors. The naive profile is also not certified (exit 1). The rerun gave
identical content verdicts, but it was served from the response cache, so it shows the
evaluator's determinism, not Gemini's. Without a seed, Gemini gave 12 different verdicts across
two runs with a fresh cache in an earlier, invalid attempt.

**Checking the prediction:**
- **Came true:**
  - r09, r16 and r23 stopped failing.
  - r03, r07, r13 and r20 still fail (bot retrieval misses, same chunks as in v1).
  - Real data still does **not certify**.
- **Wrong about r05:** it passes. Gemini wrote "50%" without the narrow space, so the evaluator's
  `normalize` bug didn't trigger. The bug itself was fixed after Part 2b in `rag@0.1.1`, with a
  test. All v1 and v2 results above are from `rag@0.1.0`.
- **Wrong about r21:** it still fails. My v2 rewrite turned it into a two-part question with two
  gold chunks. The bot retrieved only one of them (`-p3`, rank 3) and the model refused the whole
  question.
- **New, r19:** a two-part question. The bot retrieved one of its two gold chunks and the model
  refused. In v1 it was answered.

**What's left is one bot weakness seen two ways: multi-part questions.**
- When only part of the evidence is retrieved, the model refuses (r19, r21) or answers partially
  (r20, the 1 wrong answer).
- Single-part retrieval misses also remain (r03, r07, r13).
- The next bot change is query decomposition, or a wider candidate pool with a reranker
  (`docs/RAG_AUDIT.md`, remediation item 3). It should be measured on the dev set, not on this
  test set.

Latency now passes, and the measured time is mostly the 4.2 s pacing wait, not generation.
Retrieval takes about 9 ms and a cached rerun about 13 ms. The report doesn't store per-stage
generation time, so generation isn't measured separately here. Without pacing, the free tier's
15 requests per minute limit would turn into 429 waits instead. A paid tier or no pacing would
change this latency figure.
