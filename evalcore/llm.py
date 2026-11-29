"""Pinned LLM client for the few places code cannot decide (simulated users, judges).

OpenAI-compatible {LLM_BASE_URL}/chat/completions, where the base includes the version path
(e.g. https://api.openai.com/v1 or …/v1beta/openai): the same LLM_* settings every service
uses. The model id comes from config (LLM_MODEL), with no default; temperature is 0; the seed
is sent unless LLM_SEED="" (Gemini rejects it); LLM_API_KEY_FALLBACK is used once the
provider reports the daily quota exhausted; responses are disk-cached on
(model, messages), so a re-run is identical and free. Models used are recorded per run."""

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from common.llm_budget import BUDGET
from evalcore.testsets import canonical_json

_USED: set[str] = set()
_RUN_SEED: int | None = None


def start_run(seed: int) -> None:
    """Called by the runner: clears usage tracking and sets the seed clients default to."""
    global _RUN_SEED
    _USED.clear()
    _RUN_SEED = seed


def end_run() -> None:
    """Called by the runner when a run finishes: clients outside a run use EVAL_SEED again."""
    global _RUN_SEED
    _RUN_SEED = None


def record_used(model: str) -> None:
    """For LLM clients that live in a plugin (e.g. a judge on a provider this client can't
    reach): record the pinned model id so the Run, and the report header, name it (rule 9)."""
    if model:
        _USED.add(model)


def used_models() -> list[str]:
    return sorted(_USED)


class LLMConfigError(RuntimeError):
    pass


@dataclass
class LLMClient:
    model: str
    base_url: str
    api_key: str = field(default="", repr=False)
    fallback_api_key: str = field(default="", repr=False)
    seed: int = 42
    send_seed: bool = True
    cache_dir: Path = Path(".cache/llm")
    timeout_s: float = 60.0

    @classmethod
    def from_env(cls) -> "LLMClient":
        model, base = os.environ.get("LLM_MODEL"), os.environ.get("LLM_BASE_URL")
        if not model or not base:
            raise LLMConfigError("LLM_MODEL and LLM_BASE_URL must be set (the model is pinned)")
        return cls(
            model=model,
            base_url=base.rstrip("/"),
            api_key=os.environ.get("LLM_API_KEY", ""),
            fallback_api_key=os.environ.get("LLM_API_KEY_FALLBACK", ""),
            send_seed=os.environ.get("LLM_SEED", "42").strip().lower() not in ("", "none"),
            seed=_RUN_SEED if _RUN_SEED is not None else int(os.environ.get("EVAL_SEED", "42")),
            cache_dir=Path(os.environ.get("LLM_CACHE_DIR", ".cache/llm")),
        )

    def cache_key(self, messages: list[dict[str, Any]]) -> str:
        payload = canonical_json(
            {
                "base_url": self.base_url,
                "model": self.model,
                "seed": self.seed,
                "messages": messages,
            }
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def _post(self, body: dict[str, Any]) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        url = f"{self.base_url}/chat/completions"  # the base includes the version path (/v1)
        return httpx.post(url, json=body, headers=headers, timeout=self.timeout_s)

    def complete(self, messages: list[dict[str, Any]]) -> str:
        _USED.add(self.model)
        path = self.cache_dir / f"{self.cache_key(messages)}.json"
        if path.exists():
            return json.loads(path.read_text())["content"]
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if self.send_seed:
            body["seed"] = self.seed
        BUDGET.check()  # daily token budget (common.llm_budget)
        resp = self._post(body)
        if resp.status_code == 429 and "PerDay" in resp.text and self.fallback_api_key:
            self.api_key, self.fallback_api_key = self.fallback_api_key, ""  # daily quota: switch
            resp = self._post(body)
        resp.raise_for_status()
        data = resp.json()
        BUDGET.charge(data, messages)
        content = data["choices"][0]["message"]["content"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": self.model, "messages": messages, "content": content}))
        return content
