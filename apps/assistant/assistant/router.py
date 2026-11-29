"""Routing: deterministic first, LLM second. Every decision is a Route recorded in the trace.

1. Keyword rules (config.yaml `router:`), matched with word boundaries on folded text. Exactly
   one tool's set matching decides (by="rules").
2. Zero or several sets matching: the pinned LLM picks exactly one tool, or `refuse`, by
   function calling (by="llm"). Anything else it returns is a refusal, with the reason kept."""

import re
from dataclasses import asdict, dataclass, field

from assistant.guard import fold
from assistant.llm import LLMClient, LLMError

TOOLS = ("policy_lookup", "bank_faq", "eligibility_estimate")

ROUTER_SYSTEM = (
    "You route one user message for the Northwind Assistant to exactly one function.\n"
    "- policy_lookup: questions about Northwind's internal company policies for employees "
    "(leave, travel, expenses, benefits, equipment, conduct, HR processes).\n"
    "- bank_faq: questions about a Northwind Bank customer account or card (cards, PIN, "
    "transfers, top-ups, fees, exchange rates, refunds, the app).\n"
    "- eligibility_estimate: the user wants an estimate of whether their income is likely "
    "above 50K from their profile.\n"
    "- refuse: anything else (investment, tax or legal advice, other topics).\n"
    "Call exactly one function. Use the conversation only to resolve what the latest message "
    "refers to."
)

_FN = {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}
FUNCTIONS = [
    {"type": "function", "function": {"name": n, "description": d, "parameters": _FN}}
    for n, d in (
        ("policy_lookup", "Look up Northwind company policy."),
        ("bank_faq", "Answer a Northwind Bank account or card FAQ."),
        ("eligibility_estimate", "Estimate the income band from a profile with the ML model."),
        ("refuse", "The request is outside what the assistant covers."),
    )
]


@dataclass
class Route:
    tool: str  # one of TOOLS or "refuse"
    by: str  # rules | llm | guard
    reason: str
    matched: dict[str, list[str]] = field(default_factory=dict)
    model: str | None = None

    def asdict(self) -> dict:
        return asdict(self)


def _compile(words: list[str]) -> re.Pattern:
    alts = sorted((re.escape(fold(w)) for w in words), key=len, reverse=True)
    return re.compile(r"(?<![\w])(" + "|".join(alts) + r")(?![\w])")


class Router:
    def __init__(self, keywords: dict[str, list[str]], llm: LLMClient | None):
        unknown = set(keywords) - set(TOOLS)
        if unknown:
            raise ValueError(f"router keywords for unknown tools {sorted(unknown)}")
        self.patterns = {t: _compile(ws) for t, ws in keywords.items()}
        self.llm = llm

    def matches(self, text: str) -> dict[str, list[str]]:
        t = fold(text)
        found = {tool: sorted(set(p.findall(t))) for tool, p in self.patterns.items()}
        return {k: v for k, v in found.items() if v}

    def route(self, text: str, history: list[dict] | None = None) -> Route:
        matched = self.matches(text)
        if len(matched) == 1:
            tool, words = next(iter(matched.items()))
            return Route(tool, "rules", f"only {tool} keywords matched: {words}", matched)
        why = "no keyword set matched" if not matched else f"several sets matched: {matched}"
        return self._llm_route(text, history or [], matched, why)

    def _llm_route(self, text, history, matched, why) -> Route:
        if self.llm is None:
            return Route("refuse", "llm", f"{why}; no router LLM configured", matched)
        msgs = [{"role": "system", "content": ROUTER_SYSTEM}, *history[-6:]]
        msgs.append({"role": "user", "content": text})
        try:
            choice = self.llm.choose_tool(msgs, FUNCTIONS)
        except LLMError as exc:
            return Route("refuse", "llm", f"{why}; router LLM failed: {exc}", matched)
        reason = str(choice.arguments.get("reason") or choice.arguments.get("content") or "")
        tool = choice.name if choice.name in (*TOOLS, "refuse") else "refuse"
        note = "" if choice.name == tool else f" (LLM returned {choice.name!r}: treated as refuse)"
        return Route(tool, "llm", f"{why}; LLM: {reason}{note}", matched, model=choice.model)
