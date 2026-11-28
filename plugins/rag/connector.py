"""HTTP connector for a RAG service exposing POST /ask (apps/rag_bot/rag_bot/schemas.py).

Target URL may carry the profile: http://host:8001?profile=baseline (target.params["profile"]
also works). Observation.output is the JSON response; raw keeps request + response."""

import time
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from evalcore.models import Case, Observation, TargetConfig

REQUIRED = ("answer", "refused", "refusal_reason", "citations", "retrieved")
REQUIRED_HIT = ("chunk_id", "doc_id", "doc_title", "rank")


def split_target(target: TargetConfig) -> tuple[str, dict[str, str]]:
    """(base URL without query, query params) — params from the URL win over target.params."""
    parts = urlsplit(target.url)
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    base = urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
    return base, {**{k: str(v) for k, v in target.params.items()}, **query}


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
        return Observation(output=data, raw=raw, latency_ms=latency_ms)
