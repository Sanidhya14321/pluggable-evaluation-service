"""HTTP connector for a RAG service exposing POST /ask (apps/rag_bot/rag_bot/schemas.py).

Target URL may carry the profile: http://host:8001?profile=baseline (target.params["profile"]
also works). Observation.output is the JSON response plus an "_eval" annotation; raw keeps
request + response.

Corpus awareness: if the target exposes GET /corpus (chunk → doc → title), the connector fetches
it once per corpus hash and (a) names the documents behind each gold chunk, so miss reasons are
in document terms for ANY corpus, and (b) raises when a case's gold ids do not exist in the
target's corpus: a test set written for a different corpus is an error, not a silent 0."""

import time
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from evalcore.models import Case, Observation, TargetConfig

REQUIRED = ("answer", "refused", "refusal_reason", "citations", "retrieved")
_CORPUS: dict[str, dict | None] = {}  # base URL → /corpus payload (None: target has no /corpus)
REQUIRED_HIT = ("chunk_id", "doc_id", "doc_title", "rank")


def split_target(target: TargetConfig) -> tuple[str, dict[str, str]]:
    """(base URL without query, query params) — params from the URL win over target.params."""
    parts = urlsplit(target.url)
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    base = urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
    return base, {**{k: str(v) for k, v in target.params.items()}, **query}


def target_corpus(base: str, headers: dict, timeout: float, expected_hash: str | None):
    """GET {base}/corpus, cached per base URL and refreshed when the corpus hash changes."""
    cached = _CORPUS.get(base)
    if base in _CORPUS and (cached is None or cached.get("corpus_hash") == expected_hash):
        return cached
    r = httpx.get(f"{base}/corpus", headers=headers, timeout=timeout)
    _CORPUS[base] = r.json() if r.status_code == 200 else None
    return _CORPUS[base]


def annotate(case: Case, corpus: dict | None) -> dict:
    gold = case.expected.get("gold_chunk_ids") or []
    if corpus is None:
        return {"corpus": "unavailable", "gold": {}}
    chunks, docs = corpus["chunks"], corpus["docs"]
    if unknown := [g for g in gold if g not in chunks]:
        raise ValueError(
            f"gold chunk ids {unknown} do not exist in the target corpus "
            f"(corpus_hash {str(corpus.get('corpus_hash'))[:12]}); test set and target disagree"
        )
    info = {g: {"doc_id": chunks[g], "doc_title": docs.get(chunks[g], chunks[g])} for g in gold}
    return {"corpus": corpus.get("corpus_hash"), "gold": info}


class RagHttpConnector:
    name = "rag_http"

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        base, params = split_target(target)
        body = {"question": case.input["question"]}
        start = time.perf_counter()
        resp = httpx.post(
            f"{base}/ask",
            params=params,
            json=body,
            headers=target.headers,
            timeout=target.timeout_s,
        )
        latency_ms = (time.perf_counter() - start) * 1000
        resp.raise_for_status()  # non-2xx → runner records a connector error
        data = resp.json()
        if missing := [k for k in REQUIRED if k not in data]:
            raise ValueError(f"/ask response missing fields {missing}")
        for hit in data["retrieved"]:
            if gaps := [k for k in REQUIRED_HIT if k not in hit]:
                raise ValueError(f"retrieved item missing fields {gaps}")
        raw = {
            "request": {"url": f"{base}/ask", "params": params, "json": body},
            "status_code": resp.status_code,
            "response": data,
        }
        corpus = target_corpus(base, target.headers, target.timeout_s, data.get("corpus_hash"))
        output = {**data, "_eval": annotate(case, corpus)}
        return Observation(output=output, raw=raw, latency_ms=latency_ms)
