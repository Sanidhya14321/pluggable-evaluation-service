"""One assistant turn: guard → route → one tool → compose → trace. Pure orchestration."""

import json
import re
from dataclasses import dataclass, field

from assistant import compose, guard
from assistant.llm import LLMClient
from assistant.router import Route, Router
from assistant.tools import ToolError, Tools, timed
from assistant.trace import TraceStore


class BadRequest(ValueError):
    pass


@dataclass
class Turn:
    text: str
    trace_id: str
    trace: dict = field(default_factory=dict)


def conversation(messages: list[dict], max_messages: int) -> list[dict]:
    """user/assistant turns only (client system prompts are dropped: one system prompt)."""
    msgs = [
        {"role": m["role"], "content": guard.clean(str(m.get("content") or ""))}
        for m in messages
        if m.get("role") in ("user", "assistant")
    ]
    if not msgs or msgs[-1]["role"] != "user":
        raise BadRequest("the last message must be a user message")
    return msgs[-max_messages:]


def profile_from(text: str) -> dict | None:
    """Step 1: a JSON object in the message is the profile (step 2 adds slot filling)."""
    m = re.search(r"\{.*\}", text, flags=re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


@dataclass
class Assistant:
    tools: Tools
    router: Router
    traces: TraceStore
    composer: LLMClient | None = None
    max_chars: int = 2000
    max_messages: int = 40

    def turn(self, messages: list[dict], session_id: str | None = None) -> Turn:
        msgs = conversation(messages, self.max_messages)
        latest = msgs[-1]["content"]
        stop, why = guard.check(latest, self.max_chars)
        if stop:
            route = Route("refuse", "guard", why)
            text, comp, calls = stop, {"mode": "template", "reason": why}, []
        else:
            route = self.router.route(guard.redact(latest), msgs[:-1])
            text, comp, calls = self.run(route, msgs)
        body = {
            "input": guard.redact(latest),
            "route": route.asdict(),
            "tool_calls": calls,
            "composer": comp,
            "answer": text,
        }
        tid = self.traces.save(body, session_id)
        return Turn(text, tid, {**body, "trace_id": tid})

    def run(self, route: Route, msgs: list[dict]) -> tuple[str, dict, list[dict]]:
        latest = guard.redact(msgs[-1]["content"])
        if route.tool == "policy_lookup":
            return self._call(
                "policy_lookup", latest, lambda r: compose.policy(latest, r, self.composer)
            )
        if route.tool == "bank_faq":
            redacted = [{**m, "content": guard.redact(m["content"])} for m in msgs]
            return self._call("bank_faq", redacted, compose.faq)
        if route.tool == "eligibility_estimate":
            return self._estimate(latest)
        return (*compose.refuse(route.reason), [])

    def _call(self, tool: str, arg, done) -> tuple[str, dict, list[dict]]:
        result, ms, err = timed(getattr(self.tools, tool), arg)
        call = {"tool": tool, "inputs": arg, "latency_ms": round(ms, 1), "error": err}
        call["outputs"] = result.model_dump() if result is not None else None
        text, comp = compose.unavailable(tool, err) if err else done(result)
        return text, comp, [call]

    def _estimate(self, latest: str) -> tuple[str, dict, list[dict]]:
        try:
            fields = self.tools.model_fields()
        except ToolError as exc:
            return (*compose.unavailable("eligibility_estimate", str(exc)), [])
        profile = profile_from(latest) or {}
        missing = [f for f in fields if f not in profile]
        if missing:
            text, comp = compose.missing_fields(missing)
            return text, comp, []
        return self._call("eligibility_estimate", {f: profile[f] for f in fields}, compose.estimate)
