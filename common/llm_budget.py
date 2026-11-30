"""Daily LLM token budget per environment (OWASP LLM10 Unbounded Consumption).

LLM_DAILY_TOKEN_BUDGET (int, unset/0 = unlimited in dev; required in prod by check_secrets
callers) caps the tokens one service spends per UTC day. Real (uncached) calls are charged
with the provider's reported usage, or len(text)/4 when it reports none. When exhausted,
LLMBudgetExceeded is raised before calling the provider; the service maps it to HTTP 429.
State is per process, in memory (one instance per service on Render); a restart resets it,
which is recorded in docs/SECURITY.md as a limit."""

import os
import threading
from datetime import UTC, datetime


class LLMBudgetExceeded(RuntimeError):
    pass


class Budget:
    def __init__(self, daily_tokens: int | None = None, today=lambda: datetime.now(UTC).date()):
        raw = (
            os.environ.get("LLM_DAILY_TOKEN_BUDGET", "0") if daily_tokens is None else daily_tokens
        )
        self.limit = int(raw or 0)
        self.today = today
        self.day, self.used = today(), 0
        self._lock = threading.Lock()

    def _roll(self) -> None:
        if (d := self.today()) != self.day:
            self.day, self.used = d, 0

    def check(self) -> None:
        with self._lock:
            self._roll()
            if self.limit and self.used >= self.limit:
                raise LLMBudgetExceeded(
                    f"daily LLM token budget exhausted ({self.used:,}/{self.limit:,} tokens); "
                    "resets at 00:00 UTC"
                )

    def charge(self, data: dict | None, messages: list[dict] | None = None) -> int:
        """Never raises: a malformed provider body is the caller's error to report, not ours."""
        data = data if isinstance(data, dict) else {}
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        tokens = usage.get("total_tokens")
        if not isinstance(tokens, int) or tokens < 0:
            msgs = messages if isinstance(messages, list | tuple) else []
            text = "".join(str(m.get("content", "")) for m in msgs if isinstance(m, dict))
            try:
                text += str(data["choices"][0]["message"].get("content") or "")
            except (KeyError, IndexError, TypeError, AttributeError):
                pass
            tokens = max(1, len(text) // 4)
        with self._lock:
            self._roll()
            self.used += tokens
        return tokens


BUDGET = Budget()  # the process-wide budget every LLM client in this service shares
