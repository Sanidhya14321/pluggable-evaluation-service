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

## Profiles
| profile | mode | top_k | retrieval gate | citation check | expected verdict |
|---|---|---|---|---|---|
| baseline | hybrid | 5 | on (0.60) | on | certified |
| naive | dense | 2 | off | off | not certified |
