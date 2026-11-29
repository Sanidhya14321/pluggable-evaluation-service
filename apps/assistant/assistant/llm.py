"""Thin OpenAI-compatible chat client (copied from apps/chat_bot, plus function calling).
Pinned model id from env, temperature 0, seed (optional), disk cache keyed on
sha256(namespace, base_url, model, params, messages); the namespace separates the router
from the composer.

Quota protection (every real call costs provider quota):
- timeout + ONE retry, only for network errors and 5xx; other 4xx (bad key, bad request) fail at
  once, since retrying cannot succeed
- 429: wait per Retry-After / Google retryDelay, up to 3 waits and 15 s in total; longer → fail
- pacing: ASSISTANT_LLM_MIN_INTERVAL_S between real calls (a requests-per-minute free tier)
- circuit breaker: after 3 consecutive failed calls, fail fast for 60 s without calling the API,
  so a dead key or exhausted quota costs 3 calls, not one per question

Env (each ASSISTANT_LLM_X falls back to CHAT_LLM_X, then RAG_LLM_X):
ASSISTANT_LLM_MODEL (required; use a dated snapshot), _BASE_URL, _API_KEY, _SEED (default 42;
"" omits it), _MAX_TOKENS, _REASONING_EFFORT, _MIN_INTERVAL_S, _RATE_LIMIT_BUDGET_S,
ASSISTANT_LLM_CACHE_DIR (default .cache/assistant_llm).

choose_tool(): OpenAI function calling (tools + tool_choice="required"), cached like complete()
with the tool schema in the cache key."""

import dataclasses
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from common.llm_budget import BUDGET


class LLMNotConfigured(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


@dataclass(frozen=True)
class Completion:
    content: str
    model: str
    cached: bool


@dataclass(frozen=True)
class ToolChoice:
    name: str | None
    arguments: dict
    model: str
    cached: bool


@dataclass
class LLMClient:
    model: str
    base_url: str
    api_key: str = field(default="", repr=False)
    fallback_api_key: str = field(default="", repr=False)  # used once the daily quota is gone
    seed: int | None = 42  # None: provider rejects `seed` (e.g. Gemini's OpenAI endpoint)
    max_tokens: int = 400
    reasoning_effort: str | None = (
        None  # reasoning models (e.g. gpt-oss): "low" | "medium" | "high"
    )
    timeout_s: float = 30.0
    min_interval_s: float = 0.0  # pacing between real LLM calls (e.g. 4.2 for a 15 RPM free tier)
    cache_dir: Path = Path(".cache/assistant_llm")
    namespace: str = ""  # part of the cache key (router | composer)
    transport: httpx.BaseTransport | None = field(default=None, repr=False)  # tests

    @classmethod
    def from_env(cls, defaults: dict | None = None) -> "LLMClient":
        """Env wins over config.yaml's `llm:` defaults (max_tokens, reasoning_effort)."""
        d = defaults or {}
        model, base = _env("MODEL"), _env("BASE_URL")
        if not model or not base:
            raise LLMNotConfigured(
                "set ASSISTANT_LLM_MODEL (pinned snapshot) and ASSISTANT_LLM_BASE_URL "
                "(or CHAT_LLM_*)"
            )
        return cls(
            model=model,
            base_url=base.rstrip("/"),
            api_key=_env("API_KEY") or "",
            fallback_api_key=_env("API_KEY_FALLBACK") or "",
            seed=_seed(_env("SEED", "42")),
            max_tokens=int(_env("MAX_TOKENS") or d.get("max_tokens") or 300),
            reasoning_effort=_env("REASONING_EFFORT", d.get("reasoning_effort")) or None,
            cache_dir=Path(os.environ.get("ASSISTANT_LLM_CACHE_DIR", ".cache/assistant_llm")),
            min_interval_s=float(_env("MIN_INTERVAL_S") or 0),
            rate_limit_budget_s=float(_env("RATE_LIMIT_BUDGET_S") or 15.0),
        )

    def scoped(self, namespace: str, max_tokens: int | None = None) -> "LLMClient":
        """Same client (and breaker/pacing), another cache namespace and token budget."""
        c = dataclasses.replace(self, namespace=namespace, max_tokens=max_tokens or self.max_tokens)
        c.__dict__["_breaker"] = self.__dict__.setdefault(
            "_breaker", {"fails": 0, "open_until": 0.0}
        )
        return c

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
                "namespace": self.namespace,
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

    def public(self) -> dict:
        """Generation settings for provenance (never the key)."""
        return {"model": self.model, **self.params()}

    def complete(self, messages: list[dict]) -> Completion:
        path = self.cache_dir / f"{self.cache_key(messages)}.json"
        if path.exists():
            hit = json.loads(path.read_text())
            return Completion(hit["content"], hit["model"], cached=True)
        body = {"model": self.model, "messages": messages, **self.params()}
        data = self._guarded_post(body)
        try:
            choice = data["choices"][0]
            content = (choice["message"].get("content") or "").strip()
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError(f"malformed completion body: {str(data)[:200]}") from exc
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
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"model": served, "messages": messages, "content": content}))
        tmp.replace(path)  # atomic: a concurrent reader never sees a half-written entry
        return Completion(content, served, cached=False)

    def choose_tool(self, messages: list[dict], tools: list[dict]) -> ToolChoice:
        """Exactly one function call (tool_choice="required"). A reply without a tool call is
        returned with name=None, so the caller decides (the router refuses)."""
        path = self.cache_dir / f"{self.cache_key([*messages, {'tools': tools}])}.json"
        if path.exists():
            hit = json.loads(path.read_text())
            return ToolChoice(hit["name"], hit["arguments"], hit["model"], cached=True)
        body = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "required",
            **self.params(),
        }
        data = self._guarded_post(body)
        try:
            msg = data["choices"][0]["message"]
            calls = msg.get("tool_calls") or []
            fn = calls[0]["function"] if calls else None
            name = fn["name"] if fn else None
            args = (
                json.loads(fn.get("arguments") or "{}") if fn else {"content": msg.get("content")}
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(f"malformed tool-call body: {str(data)[:200]}") from exc
        served = data.get("model") or self.model
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"model": served, "name": name, "arguments": args}))
        tmp.replace(path)
        return ToolChoice(name, args, served, cached=False)

    breaker_failures: int = 3
    breaker_cooldown_s: float = 60.0
    clock = staticmethod(time.monotonic)  # tests replace this

    def _guarded_post(self, body: dict) -> dict:
        st = self.__dict__.setdefault("_breaker", {"fails": 0, "open_until": 0.0})
        if self.clock() < st["open_until"]:
            raise LLMError(
                f"LLM circuit open after {self.breaker_failures} consecutive failures; "
                f"not calling the API for {st['open_until'] - self.clock():.0f}s"
            )
        BUDGET.check()  # daily token budget → 429 (common.llm_budget)
        try:
            data = self._post(body)
        except LLMError:
            st["fails"] += 1
            if st["fails"] >= self.breaker_failures:
                st["open_until"], st["fails"] = self.clock() + self.breaker_cooldown_s, 0
            raise
        st["fails"] = 0
        BUDGET.charge(data, body.get("messages"))
        return data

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

    def _switch_to_fallback(self) -> bool:
        """Once per client: the provider says the DAILY quota is exhausted → the fallback key
        (another project's quota). The cache key holds no key, so cached answers stay valid."""
        if not self.fallback_api_key or self.api_key == self.fallback_api_key:
            return False
        self.api_key = self.fallback_api_key
        return True

    def _post(self, body: dict) -> dict:
        self._pace()
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        last: Exception | None = None
        retries, waits, budget = 1, self.rate_limit_waits, self.rate_limit_budget_s
        with httpx.Client(timeout=self.timeout_s, transport=self.transport) as client:
            while True:
                try:
                    r = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                    if r.status_code == 429 and "PerDay" in r.text and self._switch_to_fallback():
                        headers = {"Authorization": f"Bearer {self.api_key}"}
                        continue  # a daily quota will not recover by waiting: use the second key
                    if r.status_code == 429 and waits > 0:  # rate limited: wait, don't burn a retry
                        wait = _retry_after(r)
                        if wait > budget:  # e.g. a daily quota: fail now, with the reason
                            raise LLMError(
                                f"LLM rate limited (Retry-After {wait:.0f}s{_quota(r)}); "
                                "not waiting"
                            )
                        waits, budget = waits - 1, budget - wait
                        self.sleep(wait)
                        continue
                    if r.status_code == 429 or r.status_code >= 500:
                        last = LLMError(f"LLM HTTP {r.status_code}: {r.text[:200]}")
                    elif r.status_code >= 400:  # bad key / bad request: a retry cannot succeed
                        raise LLMError(f"LLM HTTP {r.status_code}: {r.text[:200]}")
                    else:
                        try:
                            return r.json()
                        except ValueError as exc:
                            raise LLMError(f"LLM returned non-JSON: {r.text[:200]}") from exc
                except httpx.HTTPError as exc:  # network errors / timeouts: retry once
                    last = exc
                if retries == 0:
                    raise LLMError(f"LLM call failed after retry: {last}")
                retries -= 1


def _quota(r: httpx.Response) -> str:
    """Which provider quota was hit, if the body says (Google: "quotaId": "…PerDay…")."""
    ids = sorted(set(re.findall(r'"quotaId":\s*"([^"]+)"', r.text)))
    return f", quota {', '.join(ids)}" if ids else ""


def _env(name: str, default: str | None = None) -> str | None:
    for prefix in ("ASSISTANT_LLM_", "CHAT_LLM_", "RAG_LLM_", "LLM_"):
        if (v := os.environ.get(prefix + name)) is not None:
            return v
    return default


def _seed(raw: str) -> int | None:
    """ASSISTANT_LLM_SEED="" (or "none") omits the seed for providers that reject the field."""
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
