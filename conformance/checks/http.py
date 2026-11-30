"""http: a request against a base URL (api / web) or explicit URLs returns the expected status,
JSON conditions, body regex, absent body regex and headers."""

from __future__ import annotations

import os
import re

import httpx

from conformance.checks.jsonpath import evaluate
from conformance.model import CheckResult

T = "http"


def _urls(spec, ctx) -> list[str]:
    if spec.get("url_list"):
        return spec["url_list"]
    if spec.get("url"):
        return [spec["url"]]
    return [ctx.base(spec["base"]) + spec.get("path", "/")]


def _problem(resp: httpx.Response, spec) -> str | None:
    want = spec.get("status", 200)
    allowed = want if isinstance(want, list) else [want]
    if resp.status_code not in allowed:
        return f"status {resp.status_code}, expected {want}"
    if (pat := spec.get("body")) and not re.search(pat, resp.text):
        return f"body does not match /{pat}/"
    if (pat := spec.get("body_absent")) and (m := re.search(pat, resp.text)):
        return f"body contains {m.group(0)!r}"
    for name, needle in (spec.get("headers") or {}).items():
        if needle.lower() not in resp.headers.get(name, "").lower():
            return f"header {name} lacks '{needle}' (got {resp.headers.get(name)!r})"
    for cond in spec.get("json") or []:
        ok, why = evaluate(resp.json(), cond)
        if not ok:
            return why
    return None


def _headers(spec) -> dict[str, str]:
    """The api base needs a read credential in production (CONFORMANCE_API_KEY, a read-only
    key). `anonymous: true` checks what a signed-out visitor gets instead."""
    key = os.environ.get("CONFORMANCE_API_KEY")
    if spec.get("base") == "api" and key and not spec.get("anonymous"):
        return {"Authorization": f"Bearer {key}"}
    return {}


def run(spec, ctx) -> CheckResult:
    method, lines = spec.get("method", "GET"), []
    with httpx.Client(timeout=spec.get("timeout", 60), follow_redirects=False) as client:
        for url in _urls(spec, ctx):
            resp = client.request(method, url, json=spec.get("payload"), headers=_headers(spec))
            lines.append(f"{method} {url} → {resp.status_code}\n{resp.text[:1500]}")
            if why := _problem(resp, spec):
                return CheckResult.bad(T, f"{method} {url}: {why}", "\n\n".join(lines))
    return CheckResult.ok(T, f"{len(lines)} request(s) as expected", "\n\n".join(lines))
