# rag_bot audit against the Production RAG specification (rev. 2026-11-29)

> **Updated after a fresh-context review (same day).** Findings 2, 3, 5 and 8 and items QRY-05/06,
> CHK-01, CTX-09 and OPS-05 are revised below. **My first diagnosis of the real-corpus misses
> was wrong.** I blamed multi-part questions and recommended decomposition. The cause was a
> dense-retrieval bias toward the company name, fixed by labelling chunks with their source
> (`REAL_WORLD_RESULTS.md`, "After the review").

Audited 2026-11-29 at commit `80e391f` by reading the execution path that is actually run:
`app.py` → `pipeline.answer` → `retrieve.search` → `prompt.build_messages` → `llm.complete` →
`guardrails`. No code was changed for the audit. Measurements were run on the committed synthetic
chunks and the fetched real chunks. Status values are PASS / PARTIAL / FAIL / N/A / UNVERIFIED.

## Applicability (what this system is)
- **Corpus:**
  - synthetic: 40 Markdown policies, 135 chunks;
  - real: 60 public GitLab and GitHub policy pages fetched at pinned commits, 1,166 chunks.
  - Both are English, apart from one French GitLab page, and both are static snapshots.
  - Neither is sensitive: all documents are public or invented.
- **Queries:**
  - single-fact policy questions;
  - some two-part questions;
  - unanswerable questions;
  - injection attempts.
  - There are no conversations, calculations or summaries over the whole corpus.
- **Deployment:**
  - a single-tenant demo service that the evaluator tests;
  - one LLM call per question (OpenAI-compatible; Groq, now Gemini free tier);
  - CPU embeddings;
  - no users, no accounts and no per-document permissions.
  - Latency goal: p95 ≤ 6 s (`configs/thresholds/rag.yaml`).
- **Versions:**
  - embeddings: `BAAI/bge-small-en-v1.5` @ `5c38ec7c`, normalised, cosine;
  - lexical: BM25Okapi with Snowball stemming;
  - fusion: RRF k = 60;
  - context: top_k 5 for baseline, 2 for naive;
  - chunks: 350-token sections with 50-token overlap;
  - prompt: `prompt.py`;
  - caching: an LLM cache on disk keyed on (base_url, model, params, messages).

Because there are no tenants, users or permissions, the permission-related items **are N/A for
the current scope**. They would become mandatory blockers before any public or multi-user
deployment; see "Before deployment" below.

## Findings that matter
| # | priority | finding | evidence |
|---|---|---|---|
| 1 | P2 | **The public `/ask` has no rate limit or authentication. A public deployment lets anyone spend the LLM key's quota (SEC-11, ARC-08).** | `app.py:119`; there is no middleware |
| 2 | P1 | **2 real chunks exceed the embedder's 512 wordpieces (CHK-01).** *Now detected:* the index lists them, logs a warning and shows them in `/health` (`chunks_over_embedder_limit`). They are not split, because that would change chunk ids. The chunker counts regex tokens (`ingest.count_tokens`), not wordpieces. French text uses ~1.6 wordpieces per regex token. Both chunks are `GL-026` French text and neither is a gold chunk, so the reported results are not affected. | measured: real max 579 wordpieces, 2 > 512; synthetic max 49 |
| 3 | P1 | **The evidence-sufficiency gate is a raw cosine threshold (CTX-09).** After the re-embed it was re-tuned on the dev set to 0.71. It now stops 4/10 dev unanswerables before any LLM call, up from 1/10, and refuses 0/15 answerables. The model still handles most refusals. | `guardrails.py:61`, `config.yaml` (`real.min_relevance` comment) |
| 4 | P1 | **Indirect prompt injection is only defended by the prompt and is untested (SEC-03).** The input regex checks only the user's question. Retrieved text is delimited and labelled as data, and the citation check limits damage. No test puts an injection inside a document. | `prompt.py:15`; tests cover question-side injection only |
| 5 | P2 | **Retries have no jitter (OPS-05).** *Fixed:* a circuit breaker fails fast for 60 s after 3 consecutive failures, so a dead key costs 3 calls, not 30. A 4xx response other than 429 is no longer retried. A malformed body becomes a 502. Remaining: one retry, 429 waits capped at 15 s, a 30 s timeout and process-wide pacing. | `llm.py:134-161` |
| 6 | P2 | **Traces are partial (OPS-10).** Each response carries the chunk ids with ranks and scores, the guardrail states, per-stage timings, the model, the corpus hash and the config. It does not carry a request id or token use. | `schemas.py:31`, `pipeline.py:35` |
| 7 | P3 | **Slug ids drop accented letters** (`fran-ais`, `pr-ambule`). The ids are stable and unique, so this is cosmetic. | `GL-026#fran-ais-…` |
| 8 | P1 | **Gemini without a seed is not deterministic.** The model id and its settings are now recorded in every run's target version (`baseline+gemini-3.5-flash-lite`), and `/config` reports them. In an earlier run, two identical baseline runs gave 12 different verdicts. The brief's "two runs give identical verdicts" holds only through the response cache, not at the model. | the earlier invalid run; `rag_eval.py` now reports the diff by check and case |

There are **no P0 findings** for the current single-tenant, public-data scope.

## Item-by-item (mandatory items; recommended items where they apply)
| ID | P | status | evidence / reason |
|---|---|---|---|
| ARC-01 | M | PASS | ingestion (`ingest.py`, `python -m rag_bot.index`) runs offline and caches by corpus hash. Serving is `app.py`. Evaluation is a separate service (`evalcore`) |
| ARC-02 | M | PASS | pydantic `AskRequest` (top_k 1–20) and `AskResponse`; frozen `Chunk`/`Hit` dataclasses |
| ARC-03 | R | PARTIAL | the retrieval mode is configurable and the LLM is any OpenAI-compatible endpoint. The embedder is a class; the chunker and reranker are not pluggable |
| ARC-04 | M | PASS | `config.yaml` plus env. Every response returns the config, embedding model and revision, corpus hash and served model. evalcore stores the dataset hash and target version |
| ARC-05 | M | PARTIAL | there is a 30 s timeout, 1 retry, a 15 s cap on 429 waits, max_tokens 400 and a ≤1,000-character question. There is no concurrency cap and no cancellation path |
| ARC-06 | M | PASS | `refusal_reason` takes one of `input_rejected`, `no_relevant_context`, `model_declined` or `ungrounded_answer`. An LLM failure gives a 502 and no LLM configured gives a 503, never a made-up answer (`pipeline.py:43-96`, `app.py:77-81`) |
| ARC-07 | R | PASS | one deterministic linear chain; no agents |
| ARC-08 | M | N/A now / FAIL to deploy publicly | no authentication; see finding 1 |
| ARC-09 | R | N/A | stateless; there is no chat history |
| ING-01 | M | PARTIAL | there is an allowlist of file extensions. There are no size or decompression limits. Inputs are trusted repo files fetched from an allowlist |
| ING-02 | M | PASS | sha256 per chunk, a corpus hash, a manifest of pinned commits (`make fetch-real --check`), `source_path` |
| ING-03 | M | PARTIAL | an empty corpus and duplicate ids raise errors. Empty or corrupt single files are not quarantined (UNVERIFIED) |
| ING-04 | R | PASS | heading breadcrumbs, numbered sections, and code fences not read as headings (tests in `test_adversarial_multicorpus.py`) |
| ING-06 | C | PASS | the fetcher has an allowlist of 2 repos at pinned commits. Shortcodes, Liquid and tables are normalised. Licences are respected (GitLab is not committed) |
| ING-07 | C | PARTIAL | tables become text rows; there is no structured execution |
| ING-09 | R | PARTIAL | duplicate ids are refused. Duplicate content is not detected (r09/r21 show facts repeated across chunks) |
| ING-10 | M | N/A | static snapshot; rebuilt in full on change (the cache is keyed by hash). No incremental updates are needed |
| ING-11 | M | N/A | no permissions |
| ING-13 | C | PARTIAL | `effective_date` is stored but never used in retrieval |
| CHK-01 | M | PARTIAL | finding 2: detected and reported, not split |
| CHK-02 | R | PASS | split by headings, then token windows |
| CHK-03 | R | PARTIAL | 350/50 was chosen on the dev set (`tuning/`). No sweep with no overlap was recorded |
| CHK-04 | M | PASS | every chunk has `doc_id`, `source_path` and content hash. Chunks never cross documents. Small sections merge only within their top-level section |
| CHK-07 | R | PASS | the title and heading path are prefixed to the chunk text |
| CHK-11 | R | PARTIAL | `ingest` prints the median, p95 and max length; there is no monitoring |
| EMB-01 | M | PASS | same model and revision for queries and documents; bge query prefix; normalised dot product |
| EMB-02 | M | PASS | the index cache is keyed on (corpus hash, model, revision, n). `RAG_INDEX_STRICT` refuses a mismatch |
| EMB-05 | R | N/A | exact brute-force search over 1,166 vectors in 9 ms; no ANN |
| EMB-08 | M | N/A | no permissions |
| EMB-09 | M | PASS | the originals are the source of truth and the index can be rebuilt from them |
| QRY-01 | M | PARTIAL | length, control characters and the injection regex are checked. There is no rate limit (finding 1) |
| QRY-02 | R | PASS | the question is passed unchanged. Only control characters are stripped, and folding is used only for detection |
| QRY-05/06 | C | N/A (not triggered) | *Revised:* the misses were caused by a dense bias toward the company name, not by query structure. The source-label fix brings test recall@5 to 1.0 offline |
| QRY-09 | M | PARTIAL | the bot refuses rather than asks for clarification |
| RET-01 | M | PASS | corpus selected per request. Returned ids come from the index, and the citation check validates them |
| RET-02/03/04 | R | PASS | BM25, dense and hybrid modes; RRF on ranks, never on raw scores. A chunk with BM25 score 0 gets no BM25 rank (`retrieve.py:42-59`); hand-computed test |
| RET-05 | R | FAIL | the candidate pool equals the final k (5): no wider pool, no reranker |
| RET-06 | R | FAIL | no deduplication or MMR. Overlapping `-pN` parts can take up context slots |
| RET-10 | M | PARTIAL | empty or low-score results lead to a refusal. Conflicting sources are not handled |
| RET-11 | R | PASS | dense and BM25 scores and ranks plus the fused score are returned for every hit |
| CTX-01 | R | UNVERIFIED | no reranker benchmark |
| CTX-03 | M | PASS | prompts ~1k tokens (max 1,944) against a model window of more than 100k; 400 tokens reserved for output. Truncation is detected and treated as an error (`llm.py:107`) |
| CTX-04 | R | PASS | `[i] id="…" (Doc › Section)` inside `<context>` |
| CTX-09 | M | PARTIAL | finding 3 |
| GEN-01 | M | PASS | prompt rules 1 and 4 |
| GEN-02/05 | M | PASS | the bot answers only from context, otherwise gives the exact refusal sentence. An answer with no citation is refused |
| GEN-03 | M | PASS | the server checks every cited id is among the retrieved ids (`guardrails.check_citations`). Whether a citation actually supports its claim is measured by the evaluator, not checked by the bot |
| GEN-06 | R | PARTIAL | the JSON response follows a typed contract; the LLM's own output is free text with parsed citations |
| GEN-07 | C | PARTIAL | citations are checked in code; there is no entailment check |
| GEN-10 | M | N/A | no sessions |
| GEN-11 | R | PASS | temperature 0; the cache key covers every generation setting; tests cover the prompt |
| GEN-12 | C | N/A | no streaming |
| SEC-01/02/09 | M | N/A now | no tenants. The cache is keyed on corpus via its contents |
| SEC-03 | M | PARTIAL | finding 4 |
| SEC-04 | M | N/A | no tools |
| SEC-05 | M | PASS | the fetcher uses a fixed allowlist of URLs; ingestion reads only local files |
| SEC-07 | M | PASS | keys only in `.env` or the environment. `.claude/settings.json` blocks reading `.env`. Commits are scanned for keys |
| SEC-08 | M | PARTIAL | answers have emails and phone numbers redacted. Questions are sent to a third-party LLM, and no provider data-handling review is recorded |
| SEC-10 | M | UNVERIFIED | the answer is returned as JSON. The report UI's escaping is not audited here |
| SEC-11 | M | **FAIL to deploy publicly** | finding 1 |
| SEC-12 | M | PARTIAL | tests exist for question injection, evasion variants and ungrounded citations. There are none for injection inside documents |
| SEC-14 | M | PARTIAL | `uv.lock` pins versions; there is no dependency scanning |
| OPS-01 | M | PARTIAL | p50 and p95 are measured per run; there is no load test and p99 is not measured |
| OPS-02 | R | PASS | 1 LLM call per question. The embedder is loaded once and warmed at index load. BM25 and dense run in one pass (9 ms p50) |
| OPS-03 | C | PASS | exact-match LLM response cache. It can't leak across tenants because there is only one tenant |
| OPS-05 | M | PARTIAL | finding 5 |
| OPS-06 | M | PASS | when the LLM is down the bot returns an explicit 502 or 503 and never answers without grounding |
| OPS-08 | M | PARTIAL | `/health` per corpus and a strict index check. No canary or rollback (single instance) |
| OPS-10 | M | PARTIAL | finding 6 |
| OPS-12 | M | PARTIAL | tests cover LLM failures (429, 500, empty and truncated responses). There is no load or soak test |
| EVAL-01 | M | PASS | versioned, checksummed, immutable test sets with gold chunks, key facts, answerability and source quotes (v2) |
| EVAL-02 | M | PASS | dev sets (`tuning/*.yaml`) are kept apart from the frozen test sets; there is no tuning on test questions |
| EVAL-03 | M | PASS | retrieval (precision, recall, MRR), generation (key facts, wrong answers), citations, refusal and over-refusal, and latency are measured separately |
| EVAL-04 | R | PARTIAL | baseline (hybrid, k = 5, guardrails on) is compared with naive (dense, k = 2, guardrails off). There are no BM25-only, no-RAG or oracle runs |
| EVAL-05 | R | PASS | test sets were reviewed by a human. The 4 cases edited in v2 were checked automatically under the user's explicit delegation and are labelled as such |
| EVAL-06 | M | N/A | no LLM judge; every score is computed in code |
| EVAL-07 | R | PASS | bootstrap CIs, n, a low-confidence flag, and a failing-case table |
| EVAL-08 | M | PASS | `evalcore` exit code 0/1 is the gate. Results carry the dataset hash, plugin version and target version. `make test` and `make lint` |
| EVAL-10 | M | PASS | a new version is created whenever labels change; re-run after the model change (v2 on Gemini) |

**Coverage of the mandatory rows above** (some rows group several IDs; N/A is not counted as a
pass, and PARTIAL is not a pass):
- PASS 22
- PARTIAL 17 (CHK-01 moved here from FAIL: truncation is now detected)
- FAIL 0
- FAIL before a public deployment 1 (SEC-11; ARC-08 is counted under N/A but has the same gap)
- UNVERIFIED 1 (SEC-10)
- N/A 8

Recommended items are listed only where they apply. They are not counted.

## Remediation plan
**Before a public deployment (blocking):**
- Add an API key or an evaluator-only token on `/ask` (SEC-11, ARC-08).
- Add a per-IP rate limit and a daily cap on LLM calls (SEC-11).

**P1 (correctness):**
1. **CHK-01.** Count split size with the bge tokenizer, or split anything over 512 wordpieces.
   - Acceptance test: no chunk has more than 512 wordpieces.
   - Trade-off: the corpus hash changes, so every real gold id has to be re-checked.
   - When: after the v2 run, so v2 is still measured on the same chunks.
2. **SEC-03.** Add a test with an injected instruction inside a retrieved chunk.
   - Expected result: either a refusal or a grounded answer that does not obey the injection.
3. **~~QRY-05/06 and RET-05.~~ Superseded:** the misses were the company-name bias, fixed by source labels in `ingest.py`. The original text is kept: These are the measured misses (r03, r07, r13, r20). Two options:
   - Option A: a wider candidate pool (20 per branch) plus a cross-encoder reranker. It needs a
     dev-set A/B test. Expected cost: about 100–300 ms on CPU.
   - Option B: split two-part questions into two queries.
   - Either way, accept it only if dev recall improves and the frozen test set is untouched.

**P2:** add jitter to the 429 backoff, add a request id and token use to the response, and add
deduplication or MMR over `-pN` parts.

**Deliberately not adopted:** GraphRAG, RAPTOR, HyDE, agentic routing and the other §9 items.
None of their triggers is present: the corpus is small and static, and the questions are
single-hop.
