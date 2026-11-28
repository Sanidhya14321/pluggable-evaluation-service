"""HTTP GET connector: GET <target.url><case.input.path>, record status, body and headers."""

import time

import httpx

from evalcore.models import Case, Observation, TargetConfig


class HttpGetConnector:
    name = "http_get"

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        url = target.url.rstrip("/") + case.input.get("path", "/")
        start = time.perf_counter()
        resp = httpx.get(url, headers=target.headers, timeout=target.timeout_s)
        latency_ms = (time.perf_counter() - start) * 1000
        body = resp.text[:4000]
        raw = {
            "url": url,
            "status_code": resp.status_code,
            "headers": dict(resp.headers),
            "body": body,
        }
        return Observation(
            output={"status_code": resp.status_code, "body": body}, raw=raw, latency_ms=latency_ms
        )
