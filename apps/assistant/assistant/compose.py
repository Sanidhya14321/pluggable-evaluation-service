"""The final answer, from tool results only.

- policy: the LLM rewrites the RAG answer for the conversation; code then checks that every
  RAG citation is kept verbatim and none is added, else the RAG answer is used verbatim
  (composer_fallback, recorded in the trace). A RAG refusal is passed through.
- bank_faq: chat_bot's reply is passed through verbatim: it is already composed under its own
  scope gate and output guardrail, and rewriting it would undo them.
- eligibility: a code template, so the wording is exact and the estimate is never a decision.
- refuse / tool failure: fixed sentences."""

import re

from assistant.guard import REFUSAL
from assistant.llm import LLMClient, LLMError
from assistant.tools import EstimateResult, FaqResult, PolicyResult

_CITE = re.compile(r"\[[A-Za-z0-9][A-Za-z0-9_.\-]*#[A-Za-z0-9][A-Za-z0-9_.\-/]*\]")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]*#[A-Za-z0-9][A-Za-z0-9_.\-/]*[A-Za-z0-9]")

COMPOSER_SYSTEM = (
    "You are the Northwind Assistant. Rewrite the POLICY ANSWER below as your reply to the "
    "user's latest message. Use ONLY the facts in the policy answer: add nothing. Keep every "
    "citation token such as [POL-002#s1] exactly as written, next to the sentence it supports, "
    "and do not add any citation. Be brief."
)
UNAVAILABLE = {
    "policy_lookup": "I couldn't reach the company policy service just now, so I can't answer "
    "that yet. Please try again in a moment.",
    "bank_faq": "I couldn't reach the Northwind Bank FAQ service just now. Please try again in "
    "a moment.",
    "eligibility_estimate": "I couldn't reach the estimate model just now. Please try again in "
    "a moment.",
}


def cites(text: str) -> list[str]:
    return list(dict.fromkeys(_CITE.findall(text)))


def policy(question: str, r: PolicyResult, llm: LLMClient | None) -> tuple[str, dict]:
    if r.refused or not cites(r.answer):
        return r.answer, {"mode": "passthrough", "reason": "refusal or no citations"}
    if llm is None:
        return r.answer, {"mode": "passthrough", "reason": "no composer LLM"}
    msgs = [
        {"role": "system", "content": COMPOSER_SYSTEM},
        {"role": "user", "content": f"User message: {question}\n\nPOLICY ANSWER:\n{r.answer}"},
    ]
    try:
        text = llm.complete(msgs).content
    except LLMError as exc:
        return r.answer, {"mode": "composer_fallback", "reason": f"composer failed: {exc}"}
    want, got = set(cites(r.answer)), set(cites(text))
    bare = set(_ID.findall(text)) - {c.strip("[]") for c in want}  # "(see POL-009#s2)" too
    if want != got or bare:
        got |= {f"[{b}]" for b in bare}
        why = f"citations changed: missing {sorted(want - got)}, added {sorted(got - want)}"
        return r.answer, {"mode": "composer_fallback", "reason": why}
    return text, {"mode": "llm", "model": llm.model}


def faq(r: FaqResult) -> tuple[str, dict]:
    return r.content, {"mode": "passthrough", "reason": "chat_bot reply is already guarded"}


def estimate(r: EstimateResult) -> tuple[str, dict]:
    text = (
        f"Based on the profile you gave, the model estimates a {r.proba * 100:.0f}% likelihood "
        f"that the income is above 50K (model {r.model_sha256[:8]}, threshold {r.threshold:g}); "
        "this is not a decision."
    )
    return text, {"mode": "template"}


def explain(stored: dict, fields: list[str]) -> tuple[str, dict]:
    """'why?' after an estimate: from the stored result only; the model is not re-run."""
    o = stored["outputs"]
    side = "above" if o["proba"] >= o["threshold"] else "below"
    text = (
        f"That estimate came from model {o['model']} ({o['model_sha256'][:8]}): it gave "
        f"{o['proba'] * 100:.0f}%, which is {side} its threshold of {o['threshold']:g}. It "
        f"used only these details: {', '.join(fields)}. The model does not give per-person "
        "reasons, so I can't say which detail mattered most; it is an estimate from a model, "
        "not a decision."
    )
    return text, {"mode": "template", "reason": f"explained stored result {stored['trace_id']}"}


def refuse(reason: str | None = None) -> tuple[str, dict]:
    """One sentence: what the assistant can't do, and what it CAN help with."""
    return REFUSAL, {"mode": "template", "reason": reason or "refuse"}


def unavailable(tool: str, error: str) -> tuple[str, dict]:
    return UNAVAILABLE[tool], {"mode": "template", "reason": f"tool failed: {error}"}
