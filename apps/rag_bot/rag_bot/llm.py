"""Thin OpenAI-compatible chat client: pinned model id from env, temperature 0, seed,
max_tokens 400, timeout + one retry, disk cache keyed on sha256(model + messages).

Env: RAG_LLM_MODEL (required; use a dated snapshot), RAG_LLM_BASE_URL, RAG_LLM_API_KEY,
RAG_LLM_SEED (default 42), RAG_LLM_CACHE_DIR (default .cache/llm)."""

import hashlib
import json
import os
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
    seed: int = 42
    max_tokens: int = 400
    timeout_s: float = 30.0
    cache_dir: Path = Path(".cache/llm")
    transport: httpx.BaseTransport | None = field(default=None, repr=False)  # tests

    @classmethod
    def from_env(cls) -> "LLMClient":
        model = os.environ.get("RAG_LLM_MODEL")
        base = os.environ.get("RAG_LLM_BASE_URL")
        if not model or not base:
            raise LLMNotConfigured("set RAG_LLM_MODEL (pinned snapshot) and RAG_LLM_BASE_URL")
        return cls(
            model=model,
            base_url=base.rstrip("/"),
            api_key=os.environ.get("RAG_LLM_API_KEY", ""),
            seed=int(os.environ.get("RAG_LLM_SEED", "42")),
            cache_dir=Path(os.environ.get("RAG_LLM_CACHE_DIR", ".cache/llm")),
        )

    def cache_key(self, messages: list[dict]) -> str:
        payload = json.dumps(
            {"model": self.model, "messages": messages},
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
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "seed": self.seed,
            "max_tokens": self.max_tokens,
        }
        data = self._post(body)
        content = data["choices"][0]["message"]["content"] or ""
        served = data.get("model") or self.model
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": served, "messages": messages, "content": content}))
        return Completion(content, served, cached=False)

    def _post(self, body: dict) -> dict:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        last: Exception | None = None
        with httpx.Client(timeout=self.timeout_s, transport=self.transport) as client:
            for _ in range(2):  # one retry on network errors, 429 and 5xx
                try:
                    r = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                    if r.status_code == 429 or r.status_code >= 500:
                        last = LLMError(f"LLM HTTP {r.status_code}: {r.text[:200]}")
                        continue
                    r.raise_for_status()
                    return r.json()
                except httpx.HTTPError as exc:
                    last = exc
        raise LLMError(f"LLM call failed after retry: {last}")
