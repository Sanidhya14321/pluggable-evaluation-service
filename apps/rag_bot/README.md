# rag_bot: the system under test for Option A

A small, honest RAG service over the 40 policies in `data/policies/`. It answers only from
retrieved chunks, cites chunk ids inline (`[POL-002#s1]`), and refuses with
*"I can't find this in the company policies."* when the documents don't cover the question.
Each refusal says which guardrail fired.

## Layout
```
config.yaml          profiles (baseline / naive), embedding model + pinned revision, rrf_k
data/chunks.jsonl    committed output of ingest; gold labels in testsets/rag/ point here
rag_bot/
  ingest.py          "## N. Heading" → chunk "<doc_id>#s<N>", title+heading prepended, metadata
  index.py           BM25 (stemmed) + bge-small dense; embeddings cached by corpus hash
  retrieve.py        hybrid RRF (k=60), deterministic tie-breaks
  guardrails.py      input · retrieval gate · citation check · redaction (pure functions)
  prompt.py          system prompt, <context> blocks, the exact refusal sentence
  llm.py             OpenAI-compatible client: pinned model, temperature 0, seed, disk cache
  pipeline.py        answer(): the guardrail chain, no HTTP
  schemas.py         the /ask response contract (plugins/rag depends on it)
  app.py             FastAPI: POST /ask?profile=, GET /health, GET /config
  search.py          CLI: python -m rag_bot.search "query"
tuning/              dev questions (disjoint from the test set) + gate.py for min_relevance
```

## Run
```bash
make rag-ingest            # rewrite data/chunks.jsonl (deterministic)
make rag-index             # build/load the index (.cache/index)
make serve-rag             # http://localhost:8001
cd apps/rag_bot && python -m rag_bot.search "expense claim deadline"
```
Environment: `RAG_LLM_MODEL` (a dated snapshot), `RAG_LLM_BASE_URL` (including `/v1`),
`RAG_LLM_API_KEY`, and optionally `RAG_LLM_SEED`. Without an LLM, input-rejected and gated
questions still answer; anything that reaches generation returns 503.

## Corpora
One service serves several corpora (`config.yaml` → `corpora:`). Each has its own source dir,
`chunks.jsonl`, index directory, corpus hash, organisation name and `min_relevance`.
- `synthetic` is the certification corpus. Its `data/chunks.jsonl` is committed.
- `real` is the GitLab handbook plus GitHub site-policy (Part 2b). Its chunks contain GitLab text,
  so they are written to `.cache/real/` and not committed.

Pick the corpus with env `CORPUS` (the default), `?corpus=` on any endpoint, or the path prefix
`/c/<corpus>/ask`, `/c/<corpus>/corpus`, `/c/<corpus>/config` or `/c/<corpus>/health`.
**Use the prefix with `plugins/rag`.** Its connector fetches `{base}/corpus` without query
parameters, so `--target http://host/c/real?profile=baseline` makes both `/ask` and the gold-id
check hit the real corpus. With `?corpus=real` instead, the gold ids would be checked against the
default corpus, and every case would fail loudly with a connector error.

```bash
make fetch-real                      # GitLab pages are reproduced locally, never committed
make rag-ingest rag-index CORPUS=real
```

### Chunk ids
- **Fully numbered documents** (every heading `N. …`; the synthetic corpus) keep `<doc_id>#s<N>`.
  Their text format (`Title — N. Heading`) is unchanged, so their chunks are byte-identical.
- **Everything else** gets heading-path slugs: `GL-001#4-procedures/hotels/booking-accommodations-through-airbnb`,
  with a `Title > Section > Subsection` prefix.
- **Splitting:** sections over `split_tokens` (350) split on paragraph, then sentence, then word
  boundaries into `-p1`, `-p2` …, with about 50 tokens of overlap carried into each next part.
- **Merging:** slug-style chunks under `min_tokens` (25) merge into the previous chunk of the same
  top-level section.

## Using your own policies
The bot is not tied to the sample corpus. Point `RAG_CORPUS_DIR` (or `corpus_dir` in
`config.yaml`) at any folder of policies and run `make rag-ingest rag-index`.
- **Formats:** `.md` / `.markdown`, `.txt`, `.pdf`, `.docx` (Word Heading styles become sections).
  Folders are read recursively; `README.md` files are skipped.
- **Sections:** any markdown heading level, numbered (`3. Hotels`, `Section 3: Hotels`, `3.2 …`)
  or not, nested (`Leave › Sick leave`). Text before the first heading becomes `#s0` (Overview).
  Documents without headings (most PDFs) are cut into paragraph windows. Sections over
  `split_tokens` are split as `#s3a`, `#s3b`.
- **Document ids:** a `Document ID` / `Policy ID` metadata line or YAML front matter if present,
  otherwise a slug of the filename (`hr/leave-policy.md` → `LEAVE-POLICY`). Two documents with
  the same id are refused.
- **Organisation name** in the prompt: `organization` in `config.yaml`.
- **Re-tune the gate for the new corpus.** Write a dev file of questions it does and does not
  answer (not your test set) and run `python -m tuning.gate --dev your_dev.yaml`. Then set
  `profiles.baseline.min_relevance` to the highest threshold that refuses 0 answerable questions.
- **Check a test set against the live corpus:**
  `python -m plugins.rag.validate path/to/draft.json --target http://localhost:8001`.
  At evaluation time the plugin reads the target's `GET /corpus`. A gold id that doesn't exist
  there is a connector error, never a silent 0.

## Profiles
| profile | mode | top_k | retrieval gate | citation check | expected verdict |
|---|---|---|---|---|---|
| baseline | hybrid | 5 | on (0.60) | on | certified |
| naive | dense | 2 | off | off | not certified |
