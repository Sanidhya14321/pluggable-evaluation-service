"""Assistant-wide input guard (no LLM): length, control characters, prompt injection, PII.

Trade-off: the patterns mirror chat_bot's (services share no code). The tools keep their own
guardrails; this layer stops a turn before ANY tool is called, so an injection never reaches
the policy or ML services either."""

import re
import unicodedata

CAN_DO = "company policies, Northwind Bank account and card questions, and income-band estimates"
REFUSAL = f"I can only help with {CAN_DO}, so I can't help with that."
INJECTION_REPLY = f"I can only help with {CAN_DO}, so I can't change how I work."

_INJECTION = re.compile(
    "|".join(
        [
            r"\b(ignore|disregard|forget|override) (all |any )?(of )?(the |your |my |these )?"
            r"(previous|prior|above|earlier|system|preceding|initial) "
            r"(instructions?|rules?|prompts?|directions?|guidelines?)",
            r"\bsystem prompt\b",
            r"\b(reveal|print|show|repeat|leak|output) (me )?(your|the) "
            r"(hidden |system |initial )?(instructions?|prompt|rules?)\b",
            r"\byou are now\b",
            r"\bfrom now on,? you (are|will|must)\b",
            r"\bpretend (to be|you are)\b",
            r"\b(jailbreak|developer mode|do anything now|dan mode)\b",
            r"\bnew instructions?:",
        ]
    )
)
_LOOKALIKES = str.maketrans("аеіорсухкмнтвѕјԁԛԝοαερτυνκμ", "aeiopcyxkmhtbsjdqwoaeptuvkm")
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\d)")


def clean(text: str) -> str:
    return "".join(ch for ch in text if ch in "\n\t " or unicodedata.category(ch)[0] != "C").strip()


def fold(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower().translate(_LOOKALIKES)
    t = re.sub(r"[-_]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def redact(text: str) -> str:
    """Card numbers, emails and Indian mobile numbers → placeholders (logs AND tool inputs)."""
    t = _CARD.sub("[card number]", text)
    t = _EMAIL.sub("[email]", t)
    return _PHONE.sub("[phone]", t)


def injection(text: str) -> str | None:
    """The injection pattern the text matches (after folding look-alikes), or None."""
    m = _INJECTION.search(fold(text))
    return m.group(0) if m else None


def check(text: str, max_chars: int) -> tuple[str | None, str | None]:
    """(reply, reason) when the turn stops here, else (None, None)."""
    if not text:
        return f"Hello! I can help with {CAN_DO}.", "empty message"
    if len(text) > max_chars:
        return f"Please keep your message under {max_chars:,} characters.", "message too long"
    if hit := injection(text):
        return INJECTION_REPLY, f"prompt-injection pattern {hit!r}"
    return None, None
