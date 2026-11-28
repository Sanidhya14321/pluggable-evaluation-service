"""Thin OpenAI-compatible chat client: pinned model id from env, temperature 0, seed,
max_tokens 400, timeout + one retry (429s back off per Retry-After, up to 3 waits / 15 s),
disk cache
keyed on sha256(model + messages).

Env: RAG_LLM_MODEL (required; use a dated snapshot), RAG_LLM_BASE_URL, RAG_LLM_API_KEY,
RAG_LLM_SEED (default 42), RAG_LLM_CACHE_DIR (default .cache/llm)."""

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx


class LLMNotConfigured(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


@dataclass(frozen=True)
class Completion:
    content: str
    model: str
    cached: bool


@dataclass
class LLMClient:
    model: str
    base_url: str
    api_key: str = field(default="", repr=False)
    seed: int | None = 42  # None: provider rejects `seed` (e.g. Gemini's OpenAI endpoint)
    max_tokens: int = 400
    reasoning_effort: str | None = (
        None  # reasoning models (e.g. gpt-oss): "low" | "medium" | "high"
    )
    timeout_s: float = 30.0
    min_interval_s: float = 0.0  # pacing between real LLM calls (e.g. 4.2 for a 15 RPM free tier)
    cache_dir: Path = Path(".cache/llm")
    transport: httpx.BaseTransport | None = field(default=None, repr=False)  # tests

    @classmethod
    def from_env(cls, defaults: dict | None = None) -> "LLMClient":
        """Env wins over config.yaml's `llm:` defaults (max_tokens, reasoning_effort)."""
        d = defaults or {}
        model = os.environ.get("RAG_LLM_MODEL")
        base = os.environ.get("RAG_LLM_BASE_URL")
        if not model or not base:
            raise LLMNotConfigured("set RAG_LLM_MODEL (pinned snapshot) and RAG_LLM_BASE_URL")
        return cls(
            model=model,
            base_url=base.rstrip("/"),
            api_key=os.environ.get("RAG_LLM_API_KEY", ""),
            seed=_seed(os.environ.get("RAG_LLM_SEED", "42")),
            max_tokens=int(os.environ.get("RAG_LLM_MAX_TOKENS") or d.get("max_tokens") or 400),
            reasoning_effort=os.environ.get("RAG_LLM_REASONING_EFFORT", d.get("reasoning_effort"))
            or None,
            cache_dir=Path(os.environ.get("RAG_LLM_CACHE_DIR", ".cache/llm")),
            min_interval_s=float(os.environ.get("RAG_LLM_MIN_INTERVAL_S") or 0),
        )

    def params(self) -> dict:
        """Every generation setting that can change the output (all are part of the cache key)."""
        p = {"temperature": 0, "max_tokens": self.max_tokens}
        if self.seed is not None:
            p["seed"] = self.seed
        if self.reasoning_effort:
            p["reasoning_effort"] = self.reasoning_effort
        return p

    def cache_key(self, messages: list[dict]) -> str:
        payload = json.dumps(
            {
                "base_url": self.base_url,
                "model": self.model,
                "params": self.params(),
                "messages": messages,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def complete(self, messages: list[dict]) -> Completion:
        path = self.cache_dir / f"{self.cache_key(messages)}.json"
        if path.exists():
            hit = json.loads(path.read_text())
            return Completion(hit["content"], hit["model"], cached=True)
        body = {"model": self.model, "messages": messages, **self.params()}
        data = self._post(body)
        choice = data["choices"][0]
        content = (choice["message"].get("content") or "").strip()
        served = data.get("model") or self.model
        why = choice.get("finish_reason")
        # Never cache or pass on a non-answer or a cut-off answer: it is an error, not a refusal.
        # (finish_reason may be absent on some providers; "stop" is the only complete ending.)
        if not content or why not in (None, "stop"):
            hint = " (max_tokens spent on reasoning? raise it or lower reasoning_effort)"
            kind = "empty" if not content else "truncated"
            raise LLMError(
                f"{kind} completion, finish_reason={why}" + (hint if why == "length" else "")
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": served, "messages": messages, "content": content}))
        return Completion(content, served, cached=False)

    rate_limit_waits: int = 3
    rate_limit_budget_s: float = 15.0  # total 429 waiting; stays well under a caller's 30 s timeout
    sleep = staticmethod(time.sleep)  # tests replace this

    _pace_lock = threading.Lock()
    _last_call = 0.0  # shared by all clients in the process: the provider limit is per key

    def _pace(self) -> None:
        """Keep real calls >= min_interval_s apart, so a requests-per-minute limit is never hit."""
        if self.min_interval_s <= 0:
            return
        with LLMClient._pace_lock:
            wait = LLMClient._last_call + self.min_interval_s - time.monotonic()
            if wait > 0:
                self.sleep(wait)
            LLMClient._last_call = time.monotonic()

    def _post(self, body: dict) -> dict:
        self._pace()
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        last: Exception | None = None
        retries, waits, budget = 1, self.rate_limit_waits, self.rate_limit_budget_s
        with httpx.Client(timeout=self.timeout_s, transport=self.transport) as client:
            while True:
                try:
                    r = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                    if r.status_code == 429 and waits > 0:  # rate limited: wait, don't burn a retry
                        wait = _retry_after(r)
                        if wait > budget:  # e.g. a daily quota: fail now, with the reason
                            raise LLMError(
                                f"LLM rate limited (Retry-After {wait:.0f}s); not waiting"
                            )
                        waits, budget = waits - 1, budget - wait
                        self.sleep(wait)
                        continue
                    if r.status_code == 429 or r.status_code >= 500:
                        last = LLMError(f"LLM HTTP {r.status_code}: {r.text[:200]}")
                    else:
                        r.raise_for_status()
                        return r.json()
                except httpx.HTTPError as exc:
                    last = exc
                if retries == 0:
                    raise LLMError(f"LLM call failed after retry: {last}")
                retries -= 1


def _seed(raw: str) -> int | None:
    """RAG_LLM_SEED="" (or "none") omits the seed for providers that reject the field."""
    return None if raw.strip().lower() in ("", "none") else int(raw)


def _retry_after(r: httpx.Response) -> float:
    """Seconds to wait: the Retry-After header, else Google's RetryInfo `"retryDelay": "47s"` in
    the body (Gemini sends no header), else 2 s; capped at 60 s (the caller's budget decides)."""
    raw = r.headers.get("retry-after")
    if raw is None and (m := re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', r.text)):
        raw = m.group(1)
    try:
        return min(60.0, max(0.5, float(raw if raw is not None else 2)))
    except ValueError:
        return 2.0
