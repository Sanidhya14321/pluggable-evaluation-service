"""HTTP connector for a RAG service exposing POST /ask (apps/rag_bot/rag_bot/schemas.py).

Target URL may carry the profile: http://host:8001?profile=baseline (target.params["profile"]
also works). Observation.output is the JSON response plus an "_eval" annotation; raw keeps
request + response.

Corpus awareness: if the target exposes GET /corpus (chunk → doc → title), the connector fetches
it once per corpus hash and (a) names the documents behind each gold chunk, so miss reasons are
in document terms for ANY corpus, and (b) raises when a case's gold ids do not exist in the
target's corpus: a test set written for a different corpus is an error, not a silent 0.

Pacing: ?min_interval_s=N (0–60) waits until N seconds have passed since the previous /ask to
the same target, so a free-tier LLM quota behind the bot is not exceeded. It is not sent to
the target, and the wait is not part of the measured latency."""

import time
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from evalcore.models import Case, Observation, TargetConfig
from plugins.rag import corpus

REQUIRED = ("answer", "refused", "refusal_reason", "citations", "retrieved")
_CORPUS: dict[str, dict | None] = {}  # base URL → /corpus payload (None: target has no /corpus)
REQUIRED_HIT = ("chunk_id", "doc_id", "doc_title", "rank")
_LAST_ASK: dict[str, float] = {}  # base URL → monotonic time of the last /ask (pacing)
MAX_INTERVAL_S = 60.0


def pace(base: str, params: dict[str, str], sleep=time.sleep) -> None:
    """Pop min_interval_s from params and wait out the rest of that interval for this base."""
    raw = params.pop("min_interval_s", None)
    interval = float(raw) if raw not in (None, "") else 0.0
    if not 0 <= interval <= MAX_INTERVAL_S:
        raise ValueError(f"min_interval_s must be between 0 and {MAX_INTERVAL_S:g}, got {raw}")
    if interval:
        gap = interval - (time.monotonic() - _LAST_ASK.get(base, -1e9))
        if gap > 0:
            sleep(gap)
    _LAST_ASK[base] = time.monotonic()


def split_target(target: TargetConfig) -> tuple[str, dict[str, str]]:
    """(base URL without query, query params) — params from the URL win over target.params."""
    parts = urlsplit(target.url)
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    base = urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
    return base, {**{k: str(v) for k, v in target.params.items()}, **query}


def target_corpus(base: str, headers: dict, timeout: float, expected_hash: str | None):
    """GET {base}/corpus → payload, or None if the target has no such endpoint (404/405).

    Only successful payloads (and a definite "no endpoint") are cached; a 5xx or network error
    raises, so one hiccup cannot switch off gold-id validation for the rest of the process."""
    if base in _CORPUS:
        cached = _CORPUS[base]
        if cached is None or cached.get("corpus_hash") == expected_hash:
            return cached
    r = httpx.get(f"{base}/corpus", headers=headers, timeout=timeout)
    if r.status_code in (404, 405):
        _CORPUS[base] = None
    else:
        r.raise_for_status()
        _CORPUS[base] = r.json()
    return _CORPUS[base]


def annotate(case: Case, target: dict | None) -> dict:
    """Validate the case's gold ids against the target's corpus (or, if the target exposes no
    /corpus, the bundled sample corpus) — unknown gold ids are an error, never a silent 0."""
    gold = case.expected.get("gold_chunk_ids") or []
    source = "target" if target is not None else "bundled"
    known = target if target is not None else corpus.load()
    chunks, docs = known["chunks"], known["docs"]
    if unknown := [g for g in gold if g not in chunks]:
        where = (
            f"the target corpus (corpus_hash {str(known.get('corpus_hash'))[:12]})"
            if target is not None
            else "the bundled sample corpus, and the target exposes no GET /corpus to check"
        )
        raise ValueError(
            f"gold chunk ids {unknown} do not exist in {where}; test set and target disagree"
        )
    info = {g: {"doc_id": chunks[g], "doc_title": docs.get(chunks[g], chunks[g])} for g in gold}
    return {"corpus": known.get("corpus_hash", "bundled-sample"), "source": source, "gold": info}


def check_types(data: dict) -> None:
    """Malformed responses are errors: a null `refused` must not silently decide a verdict, and
    duplicate retrieved chunks must not inflate precision."""
    if not isinstance(data["refused"], bool):
        raise ValueError(f"'refused' must be a bool, got {data['refused']!r}")
    for key in ("citations", "retrieved"):
        if not isinstance(data[key], list):
            raise ValueError(f"'{key}' must be a list, got {type(data[key]).__name__}")
    if not isinstance(data["answer"], str):
        raise ValueError("'answer' must be a string")
    for hit in data["retrieved"]:
        if gaps := [k for k in REQUIRED_HIT if k not in hit]:
            raise ValueError(f"retrieved item missing fields {gaps}")
    ids = [h["chunk_id"] for h in data["retrieved"]]
    if dups := sorted({i for i in ids if ids.count(i) > 1}):
        raise ValueError(f"retrieved list repeats chunk ids {dups}")


class RagHttpConnector:
    name = "rag_http"

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        base, params = split_target(target)
        body = {"question": case.input["question"]}
        pace(base, params)  # before the clock starts: pacing is not the bot's latency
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
        check_types(data)
        raw = {
            "request": {"url": f"{base}/ask", "params": params, "json": body},
            "status_code": resp.status_code,
            "response": data,
        }
        corpus = target_corpus(base, target.headers, target.timeout_s, data.get("corpus_hash"))
        output = {**data, "_eval": annotate(case, corpus)}
        return Observation(output=output, raw=raw, latency_ms=latency_ms)
