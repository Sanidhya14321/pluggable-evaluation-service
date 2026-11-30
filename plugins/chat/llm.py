"""Pinned OpenAI-compatible LLM client for the chat plugin's simulated user and refusal judge.

Plugin-owned (not evalcore.llm.LLMClient) because that client always appends
/v1/chat/completions and always sends `seed`, which Gemini's OpenAI endpoint rejects; core may
not change in Part 4. Temperature 0, pinned model, optional seed (always part of the cache key),
disk cache keyed on (base_url, model, seed, messages), pacing + retry for free tiers.

Env, per role prefix (CHAT_SIM for the simulated user, CHAT_JUDGE for the judge):
  <P>_MODEL, <P>_BASE_URL (includes /v1), <P>_API_KEY, <P>_SEND_SEED (default 1),
  <P>_CACHE_DIR, <P>_MIN_INTERVAL_S. CHAT_JUDGE_* falls back to CHAT_SIM_* per variable.
Every setting falls back to the application-wide LLM_<NAME> (one model, one base URL, one key
and one fallback key for the whole application). The client uses LLM_API_KEY and switches once
to LLM_API_KEY_FALLBACK when the provider reports the DAILY quota exhausted. LLM_SEED="" (as
for Gemini) means the seed is not sent; it stays in the cache key."""

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from common.llm_budget import BUDGET
from evalcore import llm as core_llm
from evalcore.testsets import canonical_json

FALLBACK = {"CHAT_JUDGE": "CHAT_SIM"}


def _send_seed(prefix: str) -> bool:
    if (v := _env(prefix, "SEND_SEED")) is not None:
        return v not in ("0", "false")
    return os.environ.get("LLM_SEED", "42").strip().lower() not in ("", "none")


class LLMConfigError(RuntimeError):
    pass


MAX_RETRY_WAIT_S = 90.0


def retry_after(resp: httpx.Response, default: float = 2.0) -> float:
    """Seconds a 429/503 asks us to wait: the Retry-After header, else Google's
    `"retryDelay": "47s"` in the body (Gemini sends no header); capped at MAX_RETRY_WAIT_S."""
    raw = resp.headers.get("retry-after")
    if raw is None and (m := re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', resp.text)):
        raw = m.group(1)
    try:
        return min(MAX_RETRY_WAIT_S, max(0.5, float(raw))) if raw is not None else default
    except ValueError:
        return default


def _env(prefix: str, name: str, default: str | None = None) -> str | None:
    """<P>_<name>, then CHAT_SIM_ for the judge, then the application-wide LLM_<name>."""
    for p in (prefix, FALLBACK.get(prefix), "LLM"):
        if p and (v := os.environ.get(f"{p}_{name}")) not in (None, ""):
            return v
    return default


@dataclass
class PinnedLLM:
    model: str
    base_url: str
    api_key: str = field(default="", repr=False)
    fallback_api_key: str = field(default="", repr=False)
    send_seed: bool = True
    cache_dir: Path = Path(".cache/llm-sim")
    min_interval_s: float = 0.0
    timeout_s: float = 60.0
    transport: httpx.BaseTransport | None = field(default=None, repr=False)
    network_calls: int = 0
    _last_call: float = field(default=0.0, repr=False)

    @classmethod
    def from_env(cls, prefix: str = "CHAT_SIM") -> "PinnedLLM":
        model, base = _env(prefix, "MODEL"), _env(prefix, "BASE_URL")
        if not model or not base:
            raise LLMConfigError("LLM_MODEL and LLM_BASE_URL must be set (pinned model)")
        default_cache = f".cache/llm-{prefix.removeprefix('CHAT_').lower()}"
        return cls(
            model=model,
            base_url=base.rstrip("/"),
            api_key=_env(prefix, "API_KEY", "") or "",
            fallback_api_key=_env(prefix, "API_KEY_FALLBACK", "") or "",
            send_seed=_send_seed(prefix),
            cache_dir=Path(os.environ.get(f"{prefix}_CACHE_DIR") or default_cache),
            min_interval_s=float(_env(prefix, "MIN_INTERVAL_S", "0") or 0),
        )

    def cache_key(self, messages: list[dict[str, str]], seed: int) -> str:
        payload = {
            "base_url": self.base_url,
            "model": self.model,
            "seed": seed,
            "messages": messages,
        }
        return hashlib.sha256(canonical_json(payload).encode()).hexdigest()

    def complete(self, messages: list[dict[str, str]], seed: int) -> tuple[str, str]:
        """(content, cache_key). A cache hit makes no network call. The pinned model id is
        recorded on the Run either way (it decided the result, cached or not)."""
        core_llm.record_used(self.model)
        key = self.cache_key(messages, seed)
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text())["content"], key
        BUDGET.check()  # the daily token budget (common.llm_budget): exhausted → error, not a call
        content = self._post(messages, seed)
        BUDGET.charge(None, [*messages, {"content": content}])
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"model": self.model, "seed": seed, "messages": messages, "content": content}
        path.write_text(json.dumps(record, ensure_ascii=False))
        return content, key

    def _switch_key(self) -> bool:
        """Once: a daily-quota 429 moves this client to its other key."""
        if not self.fallback_api_key or self.fallback_api_key == self.api_key:
            return False
        self.api_key, self.fallback_api_key = self.fallback_api_key, ""
        return True

    def _post(self, messages: list[dict[str, str]], seed: int) -> str:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if self.send_seed:
            body["seed"] = seed
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        with httpx.Client(transport=self.transport, timeout=self.timeout_s) as client:
            for attempt in range(4):
                wait = self.min_interval_s - (time.monotonic() - self._last_call)
                if wait > 0:
                    time.sleep(wait)
                self._last_call = time.monotonic()
                self.network_calls += 1
                resp = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                if resp.status_code == 429 and "PerDay" in resp.text and self._switch_key():
                    headers = {"Authorization": f"Bearer {self.api_key}"}
                    continue
                if resp.status_code not in (429, 503) or attempt == 3:
                    break
                time.sleep(retry_after(resp, default=2**attempt * max(self.min_interval_s, 1.0)))
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"] or ""
