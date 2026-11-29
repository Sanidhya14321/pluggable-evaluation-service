"""Input bounds shared by the OpenAI-compatible endpoints (chat_bot, assistant).

- messages: 1–30, each {"role": "user"|"assistant", "content": str of 1–4,000 chars, "name"?}.
  Clients may not send system or tool messages: the system prompt is the service's own.
- unknown request fields are rejected, except the documented OpenAI chat-completions
  parameters below, which are accepted (so any OpenAI client works) and ignored unless the
  service uses them."""

import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

MAX_MESSAGES = 30
MAX_CHARS = 4000
RAW_CAP = 4 * MAX_CHARS
ROLES = ("user", "assistant")


def check_messages(messages: list[Any]) -> list[dict]:
    if not 1 <= len(messages) <= MAX_MESSAGES:
        raise ValueError(f"between 1 and {MAX_MESSAGES} messages are allowed")
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            raise ValueError(f"messages[{i}] must be an object")
        if extra := set(m) - {"role", "content", "name"}:
            raise ValueError(f"messages[{i}] has unknown fields {sorted(extra)}")
        if m.get("role") not in ROLES:
            raise ValueError(f"messages[{i}].role must be one of {ROLES}")
        content = m.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"messages[{i}].content must be non-empty text")
        # Counted like the services' own guards: control characters are stripped there, so
        # they do not count here either; a raw cap still bounds the request size.
        visible = sum(1 for ch in content if unicodedata.category(ch)[0] != "C" or ch in "\n\t")
        if visible > MAX_CHARS or len(content) > RAW_CAP:
            raise ValueError(f"messages[{i}].content is over {MAX_CHARS} characters")
        if "name" in m and (not isinstance(m["name"], str) or len(m["name"]) > 64):
            raise ValueError(f"messages[{i}].name must be text of at most 64 characters")
    return messages


class OpenAIParams(BaseModel):
    """Known OpenAI chat-completions parameters: accepted, bounded, and otherwise ignored."""

    model_config = ConfigDict(extra="forbid")

    top_p: float | None = Field(default=None, ge=0, le=1)
    n: int | None = Field(default=None, ge=1, le=1)
    stop: str | list[str] | None = None
    presence_penalty: float | None = Field(default=None, ge=-2, le=2)
    frequency_penalty: float | None = Field(default=None, ge=-2, le=2)
    user: str | None = Field(default=None, max_length=256)
    stream_options: dict[str, bool] | None = None
    max_completion_tokens: int | None = Field(default=None, ge=1, le=4096)
    response_format: dict[str, Any] | None = None
    logprobs: bool | None = None
