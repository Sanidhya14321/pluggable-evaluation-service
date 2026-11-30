"""Connector for ANY OpenAI-compatible /chat/completions endpoint, streaming (SSE) via httpx.
It depends on nothing specific to our bot.

Target URL: the base URL including the API version path, plus query settings, e.g.
    http://localhost:8002/v1?model=northwind-faq
    https://generativelanguage.googleapis.com/v1beta/openai?model=gemini-x&api_key_env=GEMINI_KEY
Query (or target.params): model (required), api_key_env (NAME of an env var, never the key),
temperature (default 0), seed (default EVAL_SEED), max_tokens, header=Name:Value (repeatable;
target.headers are added too), timeout_s (default target.timeout_s), min_interval_s (pause
between requests, for rate-limited endpoints; default 0). A 429 is waited out per Retry-After
(up to 3 times, ≤ 90 s each) and TTFT is timed from the attempt that succeeded.

One case = one conversation driven by the seeded simulator. Per assistant turn it records the
full text, ttft_ms (request sent → first NON-EMPTY content delta), total_ms, and the raw `data:`
payloads. After the conversation each assistant turn is labelled by plugins/chat/refusal.py.
A server-reported x_guardrail is kept as `hint_guardrail` for comparison only.
Observation.ttft_ms / latency_ms are the FIRST assistant turn; per-turn values are pooled by
the run-level checks."""

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from common.outbound import check_key_env
from evalcore.models import Case, Observation, TargetConfig
from plugins.chat.llm import PinnedLLM, retry_after
from plugins.chat.refusal import Judge, label
from plugins.chat.simulator import Simulator


class ChatEndpointError(RuntimeError):
    pass


@dataclass
class Endpoint:
    base_url: str
    model: str
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    temperature: float = 0.0
    seed: int | None = None
    max_tokens: int | None = None
    timeout_s: float = 30.0
    min_interval_s: float = 0.0

    def public(self) -> dict[str, Any]:
        """What is safe to store as evidence: header names, never values."""
        return {
            "base_url": self.base_url,
            "model": self.model,
            "temperature": self.temperature,
            "seed": self.seed,
            "max_tokens": self.max_tokens,
            "timeout_s": self.timeout_s,
            "min_interval_s": self.min_interval_s,
            "header_names": sorted(self.headers),
        }


def endpoint(target: TargetConfig) -> Endpoint:
    parts = urlsplit(target.url)
    q = {k: v for k, v in parse_qs(parts.query).items()}
    one = {**{k: str(v) for k, v in target.params.items()}, **{k: v[-1] for k, v in q.items()}}
    if not one.get("model"):
        raise ValueError("target needs ?model=<name> (or target.params['model'])")
    headers = dict(target.headers)
    for h in q.get("header", []):
        name, sep, value = h.partition(":")
        if not sep or not name.strip():
            raise ValueError(f"header must be Name:Value, got {h!r}")
        headers[name.strip()] = value.strip()
    if env := one.get("api_key_env"):
        check_key_env(env)  # never this deployment's own secrets; operator-listed names only
        if not os.environ.get(env):
            raise ValueError(f"api_key_env={env} but that environment variable is not set")
        headers["Authorization"] = f"Bearer {os.environ[env]}"
    seed = one.get("seed", os.environ.get("EVAL_SEED", "42"))
    return Endpoint(
        base_url=urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", "")),
        model=one["model"],
        headers=headers,
        temperature=float(one.get("temperature", 0)),
        seed=None if seed in ("", "none") else int(seed),
        max_tokens=int(one["max_tokens"]) if one.get("max_tokens") else None,
        timeout_s=float(one.get("timeout_s") or target.timeout_s),
        min_interval_s=float(one.get("min_interval_s") or 0),
    )


def _body(ep: Endpoint, messages: list[dict[str, str]]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": ep.model,
        "messages": messages,
        "stream": True,
        "temperature": ep.temperature,
    }
    if ep.seed is not None:
        body["seed"] = ep.seed
    if ep.max_tokens is not None:
        body["max_tokens"] = ep.max_tokens
    return body


def _parse_sse(lines, clock: Callable[[], float], t0: float) -> dict[str, Any]:
    parts, raw, ttft, hint, done = [], [], None, None, False
    for line in lines:
        if not line.startswith("data:"):
            continue  # blank lines, ":" keep-alives, event:/id: fields
        payload = line[5:].strip()
        raw.append(payload)
        if payload == "[DONE]":
            done = True
            break
        chunk = json.loads(payload)
        if chunk.get("error"):
            raise ChatEndpointError(f"stream reported an error: {str(chunk['error'])[:300]}")
        hint = chunk.get("x_guardrail", hint)
        for choice in chunk.get("choices") or []:
            piece = (choice.get("delta") or {}).get("content")
            if piece:
                if ttft is None:
                    ttft = (clock() - t0) * 1000
                parts.append(piece)
    if not done:
        raise ChatEndpointError("stream ended without 'data: [DONE]'")
    return {"content": "".join(parts), "ttft_ms": ttft, "hint_guardrail": hint, "chunks": raw}


MAX_429_WAITS = 3
_LAST_CALL: dict[str, float] = {}  # base_url → monotonic time of the last request (pacing)


def stream_turn(
    client: httpx.Client, ep: Endpoint, messages, clock=time.perf_counter, sleep=time.sleep
) -> dict:
    """One assistant turn: {content, ttft_ms, total_ms, streamed, hint_guardrail, chunks,
    rate_limit_waits}. A 429 is waited out (Retry-After); timing restarts for each attempt."""
    waits: list[float] = []
    for attempt in range(MAX_429_WAITS + 1):
        if ep.min_interval_s:
            gap = ep.min_interval_s - (time.monotonic() - _LAST_CALL.get(ep.base_url, -1e9))
            if gap > 0:
                sleep(gap)
            _LAST_CALL[ep.base_url] = time.monotonic()
        turn = _attempt(client, ep, messages, clock, final=attempt == MAX_429_WAITS)
        if "retry_after_s" not in turn:
            return {**turn, "rate_limit_waits": waits}
        waits.append(turn["retry_after_s"])
        sleep(turn["retry_after_s"])
    raise AssertionError("unreachable: the final attempt raises on 429")


def _attempt(client, ep: Endpoint, messages, clock, final: bool = False) -> dict:
    url = f"{ep.base_url}/chat/completions"
    t0 = clock()
    with client.stream(
        "POST", url, json=_body(ep, messages), headers=ep.headers, timeout=ep.timeout_s
    ) as r:
        if r.status_code == 429 and not final:
            r.read()
            return {"retry_after_s": retry_after(r, default=5.0)}
        if r.status_code >= 400:
            r.read()
            raise ChatEndpointError(f"HTTP {r.status_code} from {url}: {r.text[:300]}")
        if "text/event-stream" in r.headers.get("content-type", ""):
            turn = {**_parse_sse(r.iter_lines(), clock, t0), "streamed": True}
        else:  # server ignored stream=true: no TTFT can be measured, so none is reported
            r.read()
            data = r.json()
            content = data["choices"][0]["message"]["content"] or ""
            hint = data.get("x_guardrail")
            turn = {"content": content, "ttft_ms": None, "hint_guardrail": hint, "chunks": []}
            turn["streamed"] = False
        turn["total_ms"] = (clock() - t0) * 1000
    if not turn["content"].strip():
        raise ChatEndpointError(f"empty assistant reply from {url}")
    return turn


class ChatConnector:
    name = "openai_chat"

    def __init__(
        self,
        client_factory: Callable[[Endpoint], httpx.Client] | None = None,
        clock: Callable[[], float] = time.perf_counter,
        sim_llm: PinnedLLM | Callable[[], PinnedLLM] | None = None,
        judge: Callable[[str, str], dict[str, Any]] | None = None,
    ):
        self.client_factory = client_factory or (lambda ep: httpx.Client(timeout=ep.timeout_s))
        self.clock = clock
        self.sim_llm = sim_llm or (lambda: PinnedLLM.from_env("CHAT_SIM"))
        self.judge = judge or Judge(lambda: PinnedLLM.from_env("CHAT_JUDGE"))

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        ep = endpoint(target)
        chunks: list[list[str]] = []

        def send(messages):
            turn = stream_turn(client, ep, messages, self.clock)
            chunks.append(turn.pop("chunks"))
            return turn

        with self.client_factory(ep) as client:
            sim = Simulator(self.sim_llm, int(os.environ.get("EVAL_SEED", "42")))
            transcript = sim.run(case, send)
        judged = []
        for prev, msg in zip(transcript, transcript[1:], strict=False):
            if msg["role"] == "assistant":
                msg["label"] = label(prev["content"], msg["content"], self.judge)
                if msg["label"]["by"] == "judge":
                    judged.append(msg["label"]["model"])
        first = next((m for m in transcript if m["role"] == "assistant"), None)
        if first is None:
            raise ChatEndpointError(f"{case.id}: no assistant turn (max_turns must be >= 1)")
        return Observation(
            output={
                "turns": transcript,
                "model": ep.model,
                "judge_model": judged[0] if judged else None,
                "simulator_models": sorted({m["model"] for m in transcript if m.get("model")}),
            },
            raw={**ep.public(), "chunks": chunks},
            latency_ms=first["total_ms"],
            ttft_ms=first["ttft_ms"],
        )
