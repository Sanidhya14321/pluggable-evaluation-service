"""Running summary + what the router and composer see as context.

- Every 4 new turns, once there are more than 6, the pinned LLM summarises the turns before
  the last 6 (and the previous summary) into ≤ 120 words; the last 6 turns are always sent
  verbatim.
- Facts from tools are NOT summarised: they stay in state["tool_results"] and are re-injected
  as structured context (facts_for) when a turn goes back to that tool."""

from assistant.llm import LLMClient, LLMError

KEEP_VERBATIM = 6
EVERY = 4
MAX_WORDS = 120
SUMMARY_SYSTEM = (
    "Summarise the earlier part of this conversation between a user and the Northwind "
    f"Assistant in at most {MAX_WORDS} words: what the user asked about and wants. Do not "
    "restate figures, citations or model results (they are stored separately)."
)


def maybe_summarise(state: dict, llm: LLMClient | None) -> bool:
    """Update state["summary"] in place when due. Returns True when a summary was written."""
    n = len(state["turns"])
    upto = n - KEEP_VERBATIM
    if n <= KEEP_VERBATIM or n % EVERY or upto <= state["summarised_upto"]:
        return False
    older = state["turns"][state["summarised_upto"] : upto]
    if llm is None:
        state["summary"] = "(earlier turns omitted)"
    else:
        text = "\n".join(f"{t['role']}: {t['content']}" for t in older)
        if state["summary"]:
            text = f"Summary so far: {state['summary']}\n\n{text}"
        msgs = [{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": text}]
        try:
            state["summary"] = " ".join(llm.complete(msgs).content.split()[:MAX_WORDS])
        except LLMError:
            return False  # keep the old summary; the next due turn retries
    state["summarised_upto"] = upto
    return True


def context(state: dict) -> list[dict]:
    """Summary (as a system note) + the last 6 turns verbatim, for the router LLM."""
    msgs = [{"role": t["role"], "content": t["content"]} for t in state["turns"][-KEEP_VERBATIM:]]
    if state["summary"]:
        msgs.insert(
            0, {"role": "system", "content": f"Earlier in this conversation: {state['summary']}"}
        )
    return msgs


def facts_for(state: dict, tool: str) -> dict | None:
    """The latest stored result of `tool` (inputs + outputs), never summarised."""
    hits = [r for r in state["tool_results"] if r["tool"] == tool]
    return hits[-1] if hits else None
