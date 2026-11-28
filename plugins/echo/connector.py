"""HTTP GET connector: GET <target.url>/<case.input.path>, record status, body and headers.

Checks see the whole body (up to MAX_BODY; larger raises → `error`, never a silent cut).
The stored raw evidence keeps a RAW_PREVIEW-char preview plus the full length."""

import time

import httpx

from evalcore.models import Case, Observation, TargetConfig

MAX_BODY = 1_000_000
RAW_PREVIEW = 4000


class HttpGetConnector:
    name = "http_get"

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        path = case.input.get("path", "/")
        url = target.url.rstrip("/") + "/" + path.lstrip("/")
        start = time.perf_counter()
        resp = httpx.get(url, headers=target.headers, timeout=target.timeout_s)
        latency_ms = (time.perf_counter() - start) * 1000
        body = resp.text
        if len(body) > MAX_BODY:
            raise ValueError(f"response body is {len(body)} chars, over MAX_BODY={MAX_BODY}")
        raw = {
            "url": url,
            "status_code": resp.status_code,
            "headers": dict(resp.headers),
            "body": body[:RAW_PREVIEW],
            "body_length": len(body),
            "body_truncated": len(body) > RAW_PREVIEW,
        }
        output = {"status_code": resp.status_code, "body": body}
        return Observation(output=output, raw=raw, latency_ms=latency_ms)
