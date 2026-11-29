# Real-world results: the RAG bot on real policy documents

**In short:**
- **v1:** the bot that certifies on the synthetic corpus **did not certify on real policies**.
  Part of the gap was the bot, part was my test-set labels, and one case was an evaluator bug.
  This page separates the three.
- **v2:** fixed the labels; still not certified.
- **After a fresh-context review:** one root cause was found, a dense-retrieval bias toward the
  company name. With that fixed, the real baseline **certifies** (exit 0), and the naive profile
  still does not.
- **Caveats:** the bias was diagnosed on the test set, and the sample is small and
  low-confidence. See "After the review".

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
`auto-check (delegated by sanidhyavats)`, after `scripts/testsets/auto_review.py` proved their gold ids,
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

**My first reading of these failures was wrong.** I wrote here that the remaining failures were
"one bot weakness seen two ways: multi-part questions", and I recommended query decomposition or
a reranker. A review from a fresh context, then my own check, showed one retrieval bias behind
all six recall misses, single-part and multi-part alike:
- Questions say "GitLab" or "GitHub". Many gold chunks never contain that word.
- Dense search therefore ranked the gold chunk very low: r13 at 241, r20 at 120, r07 at 92,
  r19 at 89, r03 at 47, r21 at 38, r01 at 36.
- BM25 ranked the same chunks 1st to 5th, but RRF fusion still pushed them out of the top 5.
- With the company name removed from the query, r13's gold chunk rises from dense rank 241 to 9,
  r07's from 92 to 3 and r03's from 47 to 1.

The multi-part refusals (r19, r21) came from that bias plus the prompt's all-or-nothing refusal
rule. See "After the review" below.

Latency now passes, and the measured time is mostly the 4.2 s pacing wait, not generation.
Retrieval takes about 9 ms and a cached rerun about 13 ms. The report doesn't store per-stage
generation time, so generation isn't measured separately here. Without pacing, the free tier's
15 requests per minute limit would turn into 429 waits instead. A paid tier or no pacing would
change this latency figure.

## After the review: bot fixes and re-run (`docs/examples/rag/real/v2-after-review/`)
The same test set (`rag/real_policies@2`), the same evaluator and thresholds, and the same LLM as v2
(Gemini `gemini-3.5-flash-lite`, minimal reasoning, no seed, paced at 4.2 s). Only the bot changed
(commits `3d2ccd3`, `0abcffd`):
1. **Source labels on chunks.** Each real chunk's title line now starts with its source
   ("GitLab: Global Travel and Expense Policy > …"). Chunk ids are unchanged, and all 30 gold
   labels still validate (`scripts/testsets/auto_review.py`). Synthetic chunks are byte-identical.
2. **Real gate re-tuned on the dev set:** 0.68 → 0.71.
3. **Prompt:**
   - partial answers are allowed, and saying a policy "does not specify" something is
     forbidden;
   - the context header no longer repeats the title line;
   - the citation example is the first retrieved id instead of a fixed `POL-002#s1`. In an
     earlier run, the model copied that fixed id on r08 and was refused as ungrounded.
4. **Quota protection in the LLM client:** a circuit breaker, no retries on 4xx, and 502s for
   malformed responses.

**Offline retrieval (no LLM, `python -m tuning.retrieval_eval`, top_k 5):**

| | dev, 15 answerable (AI-labelled) | test v2, 22 answerable |
|---|---|---|
| before: hit@5 / recall / MRR | 0.80 / 0.80 / 0.66 | 0.86 / 0.795 / 0.74 |
| after | 0.93 / 0.93 / 0.82 | 1.00 / 1.00 / 0.88 |

**End to end, baseline:**

| check (threshold) | v2 | after the fixes |
|---|---|---|
| context_precision_mean (≥ 0.6) | pass 0.748 | pass 0.874 [0.762, 0.97] ⚠ |
| context_recall_mean (≥ 0.8) | fail 0.795 | pass 1 [1, 1] ⚠ |
| mrr_mean (≥ 0.7) | pass 0.744 | pass 0.88 [0.765, 0.977] ⚠ |
| answer_key_facts_mean (≥ 0.8) | pass 0.971 | pass 1 ⚠ |
| refusal_accuracy (≥ 0.9) | pass 1 (8/8) | pass 1 (8/8) ⚠ |
| over_refusal_rate (≤ 0.1) | fail 0.227 (5/22) | pass 0 (0/22) ⚠ |
| incorrect_answer_rate (≤ 0.05) | fail 0.059 (1/17) | pass 0 (0/22) ⚠ |
| citation_grounded (≥ 90 %) | pass 100 % | pass 100 % |
| latency_p95_ms (≤ 6000) | pass p95 4,626 | pass p50 4,266 / p95 4,577 |
| **verdict** | NOT CERTIFIED | **CERTIFIED** (exit 0) |

- The naive profile is still **not certified** (exit 1): recall 0.773 and 20 % wrong answers.
- There were 0 connector errors in all three runs.
- 2 of the 8 unanswerables were stopped by the gate before any LLM call.

**How far to trust this result:**
- **It is diagnosed on the test set.** The bias was found by looking at test-set failures. The
  fix itself (label every chunk with its source) is generic and doesn't depend on any question,
  and it was checked on the dev set. But the dev labels were written by the AI and not reviewed
  by a human, and the dev set has only 15 answerable questions. A fresh, human-labelled set
  (`rag/real_policies@3` with new questions) is the honest confirmation and hasn't been done.
- **The sample is small.** Every check is low-confidence (22 answerable, 8 unanswerable). The
  CIs are wide, and 0/22 wrong answers does not mean the error rate is below 5 %.
- **It is one model.** The rerun matched exactly, but it was served from the cache. Gemini runs
  without a seed, and two fresh runs have differed before. The run records the model in its
  target version (`baseline+gemini-3.5-flash-lite`); "flash-lite" is an alias, not a dated
  snapshot.
- **Latency passes mostly because of pacing.** p50 is about 4.2 s, which is the 4.2 s pacing
  wait for the free tier's 15 requests per minute.

**Synthetic corpus on the fixed bot** (`docs/examples/rag/after-review/`, same model):
- **Baseline: CERTIFIED** (exit 0). Every check passes: precision 0.981, recall 1, MRR 0.981,
  0 wrong answers, 0 over-refusals, p95 4,678 ms.
- **Naive: NOT CERTIFIED (exit 1), but only on latency.** p95 was 9.2 s against the 6 s gate.
  The run was resumed with `--resume` after the free-tier quota reset, keeping the baseline, with
  0 connector errors. On every quality gate naive *passes*: recall 0.942, MRR 0.962, 1/25 wrong
  answers (0.04, under 0.05) and 1/26 over-refused. Its p95 was about twice the baseline's under
  the same 4.2 s pacing, which most likely comes from provider rate-limit waits during that run.
  The client does not log 429 waits, so this is not verified. **So on Gemini the synthetic set
  does not separate naive from baseline on quality.** The "not certified" result is real, but
  it is about latency.
- **⚠ Naive is marginal on this model.** In the first post-fix run, which used the earlier
  prompt, synthetic naive *certified*: 1/25 wrong answers = 0.04, under the 0.05 gate. On Groq's
  gpt-oss it had failed with 2/26. So naive's "should not certify" role on the synthetic corpus
  depends on the model. Whether to make naive deliberately weaker is a design decision and is
  left open.
