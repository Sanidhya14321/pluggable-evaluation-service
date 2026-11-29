"""One assistant turn: session → guard → contextual route → one tool → compose → trace →
memory. Pure orchestration over the session store (assistant/session.py).

Route order: guard; a pending slot flow (unless the rules clearly name another tool);
a follow-up to the previous tool; keyword rules; the LLM with summary + last 6 turns."""

import json
import re
from dataclasses import dataclass, field

from assistant import compose, guard, memory, slots
from assistant.llm import LLMClient
from assistant.router import Route, Router
from assistant.session import SessionStore, conv_id
from assistant.tools import ToolError, Tools, timed
from assistant.trace import TraceStore

FOLLOWUP = re.compile(
    r"^(and|also|what about|how about|and for|same for|what if|why|how come|how did you|"
    r"what does that mean|is that|does that|then what)\b|\bwhat about\b|\bhow about\b"
)
QUESTION = re.compile(
    r"\?\s*$|^(what|how|when|where|which|who|can|could|do|does|is|are|will|should)\b"
)
WHY = re.compile(r"^(why|how come|how did you|what does that mean|explain)\b")


class BadRequest(ValueError):
    pass


@dataclass
class Turn:
    text: str
    trace_id: str
    session_id: str
    trace: dict = field(default_factory=dict)


def conversation(messages: list[dict]) -> list[dict]:
    """user/assistant turns only (client system prompts are dropped: one system prompt).
    Not trimmed: the session is addressed by the FULL history; only what is forwarded to a
    tool is trimmed to max_messages."""
    msgs = [
        {"role": m["role"], "content": guard.clean(str(m.get("content") or ""))}
        for m in messages
        if m.get("role") in ("user", "assistant")
    ]
    if not msgs or msgs[-1]["role"] != "user":
        raise BadRequest("the last message must be a user message")
    return msgs


def forwardable(msgs: list[dict], max_messages: int) -> list[dict]:
    """History sent to bank_faq: trimmed, PII redacted, and any earlier user turn that trips the
    injection guard replaced, so an injection in the history never reaches a tool either."""
    out = []
    for m in msgs[-max_messages:]:
        content = guard.redact(m["content"])
        if m["role"] == "user" and guard.injection(m["content"]):
            content = "[message removed by the assistant's input guard]"
        out.append({**m, "content": content})
    return out


def profile_from(text: str) -> dict | None:
    """A JSON object in the message also fills slots (validated like any other value)."""
    m = re.search(r"\{.*\}", text, flags=re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def is_followup(text: str) -> bool:
    t = guard.fold(text)
    return len(t.split()) <= 12 and bool(FOLLOWUP.search(t))


@dataclass
class Assistant:
    tools: Tools
    router: Router
    traces: TraceStore
    sessions: SessionStore
    composer: LLMClient | None = None
    helper: LLMClient | None = None  # summary + slot extraction (its own cache namespaces)
    questions: dict = field(default_factory=dict)
    per_turn: int = 2
    max_chars: int = 2000
    max_messages: int = 40

    # ------------------------------------------------------------------ turn
    def turn(self, messages: list[dict], session_id: str | None = None) -> Turn:
        msgs = conversation(messages)
        explicit, state = self.sessions.resolve(msgs, session_id)
        latest = msgs[-1]["content"]
        state["turns"].append({"role": "user", "content": guard.redact(latest)})  # LLM02
        notes: dict = {}
        stop, why = guard.check(latest, self.max_chars)
        if stop:
            route, text, comp, calls = (
                Route("refuse", "guard", why),
                stop,
                {"mode": "template", "reason": why},
                [],
            )
        else:
            route = self.choose(state, guard.redact(latest))
            text, comp, calls = self.run(route, msgs, state, notes)
        body = {
            "input": guard.redact(latest),
            "route": route.asdict(),
            "tool_calls": calls,
            "composer": comp,
            "answer": text,
            **notes,
        }
        sid = explicit or conv_id([*msgs, {"role": "assistant", "content": text}])
        tid = self.traces.save(body, sid)
        state["turns"][-1].update(route=route.tool, trace_id=tid)
        state["turns"].append(
            {"role": "assistant", "content": text, "route": route.tool, "trace_id": tid}
        )
        if (state.get("last") or {}).get("tool") == route.tool:
            state["last"]["trace_id"] = tid
        for c in calls:
            if c["error"] is None:
                state["tool_results"].append(
                    {
                        "trace_id": tid,
                        "tool": c["tool"],
                        "turn": len(state["turns"]) // 2,
                        "inputs": c["inputs"],
                        "outputs": c["outputs"],
                    }
                )
        memory.maybe_summarise(state, self.helper)
        self.sessions.save(sid, state)
        return Turn(text, tid, sid, {**body, "trace_id": tid, "session_id": sid})

    # ------------------------------------------------------------------ routing with context
    def choose(self, state: dict, text: str) -> Route:
        matched = self.router.matches(text)
        last = state.get("last") or {}
        pending = state.get("pending") or {}
        if pending.get("tool") == "eligibility_estimate":
            # "I work for a private company" is a slot answer, not a policy question: switch
            # only when the turn is a QUESTION that names exactly one other tool
            other = [t for t in matched if t != "eligibility_estimate"]
            if len(matched) == 1 and other and QUESTION.search(guard.fold(text)):
                return Route(other[0], "rules", f"switched from the slot flow: {matched}", matched)
            return Route("eligibility_estimate", "session", "collecting the profile", matched)
        if last.get("tool") and is_followup(text) and set(matched) <= {last["tool"]}:
            why = f"follow-up to the previous {last['tool']} turn (trace {last.get('trace_id')})"
            return Route(last["tool"], "followup", why, matched)
        return self.router.route(text, memory.context(state)[:-1])

    # ------------------------------------------------------------------ tools
    def run(self, route: Route, msgs: list[dict], state: dict, notes: dict):
        latest = guard.redact(msgs[-1]["content"])
        if route.tool == "policy_lookup":
            q = latest
            if route.by == "followup" and (state.get("last") or {}).get("question"):
                q = f"{state['last']['question']} — follow-up: {latest}"
            text, comp, calls = self._call(
                "policy_lookup", q, lambda r: compose.policy(q, r, self.composer)
            )
            state["last"] = {"tool": "policy_lookup", "question": q}
        elif route.tool == "bank_faq":
            text, comp, calls = self._call(
                "bank_faq", forwardable(msgs, self.max_messages), compose.faq
            )
            state["last"] = {"tool": "bank_faq", "question": latest}
        elif route.tool == "eligibility_estimate":
            text, comp, calls = self._eligibility(state, latest, route, notes)
        else:
            text, comp = compose.refuse(route.reason)
            calls = []
        return text, comp, calls

    def _call(self, tool: str, arg, done):
        result, ms, err = timed(getattr(self.tools, tool), arg)
        call = {"tool": tool, "inputs": arg, "latency_ms": round(ms, 1), "error": err}
        call["outputs"] = result.model_dump() if result is not None else None
        text, comp = compose.unavailable(tool, err) if err else done(result)
        return text, comp, [call]

    # ------------------------------------------------------------------ eligibility
    def _eligibility(self, state: dict, latest: str, route: Route, notes: dict):
        try:
            schema = slots.Schema(self.tools.model_meta())
        except ToolError as exc:  # stay in the estimate flow: the next turn retries
            state["pending"] = {"tool": "eligibility_estimate", "stage": "collecting"}
            return (*compose.unavailable("eligibility_estimate", str(exc)), [])
        stored = memory.facts_for(state, "eligibility_estimate")
        if stored and WHY.search(guard.fold(latest)) and not state.get("pending"):
            notes["explained_from"] = stored["trace_id"]
            return (*compose.explain(stored, schema.fields), [])
        before = dict(state["slots"])
        new = slots.extract_code(latest, schema)
        new.update(schema.validated(profile_from(latest) or {}))
        want = [f for f in schema.fields if f not in new]
        if not slots.YES.search(latest):  # code first; the LLM only for what code left
            new.update(slots.extract_llm(latest, schema, self.helper, want))
        fixes = slots.merge(state["slots"], new)
        notes["slots"] = {"extracted": new, "corrections": fixes, "before": before}
        stage = (state.get("pending") or {}).get("stage")
        todo = slots.missing(state["slots"], schema)
        if todo:
            state["pending"] = {"tool": "eligibility_estimate", "stage": "collecting"}
            text = slots.ask(todo[: self.per_turn], self.questions)
            return text, {"mode": "template", "reason": f"missing {todo}"}, []
        if stage == "confirm" and not fixes and slots.YES.search(latest):
            state["pending"] = None
            profile = {f: state["slots"][f] for f in schema.fields}
            state["last"] = {"tool": "eligibility_estimate", "question": latest}
            return self._call("eligibility_estimate", profile, compose.estimate)
        state["pending"] = {"tool": "eligibility_estimate", "stage": "confirm"}
        return (
            slots.show(state["slots"], schema),
            {"mode": "template", "reason": "confirm profile"},
            [],
        )
