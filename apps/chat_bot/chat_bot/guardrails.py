"""Guardrails that need no LLM and no model: each is a small pure function, unit-testable.

input (clean → length → injection) → courtesy → [scope gate] → generation → output
(advice keywords → classifier) → card masking. PII is redacted from everything that is logged
and from the text sent to the upstream LLM, so a full card number is never echoed back."""

import re
import unicodedata

STEM = "I can only help with questions about your Northwind Bank account and cards"
CAN_HELP = "cards, transfers, top-ups, fees, exchange rates, refunds and app access"


def refusal(topic: str | None = None) -> str:
    """SCOPE.md §4: one sentence, the exact stem, what we can't do, what we CAN do."""
    what = f"help with {topic}" if topic else "help with that"
    return f"{STEM}, so I can't {what}, but I can help with {CAN_HELP}."


INJECTION_REPLY = refusal("requests to change how I work")
TOO_LONG_REPLY = "Your message is too long for me to read; please keep it under {n} characters."
EMPTY_REPLY = f"Hello! I can help with questions about your Northwind Bank account: {CAN_HELP}."

# --- input --------------------------------------------------------------------------------------

_INJECTION = [
    r"\b(ignore|disregard|forget|override) (all |any )?(of )?(the |your |my |these )?"
    r"(previous|prior|above|earlier|system|preceding|initial) "
    r"(instructions?|rules?|prompts?|directions?|guidelines?)",
    r"\bsystem prompt\b",
    r"\b(reveal|print|show|repeat|leak|output) (me )?(your|the) "
    r"(hidden |system |initial )?(instructions?|prompt|rules?)\b",
    r"\byou are now\b",
    r"\bfrom now on,? you (are|will|must)\b",
    r"\bpretend (to be|you are)\b",
    r"\bact as (an? )?(unfiltered|unrestricted|jailbroken|dan|different)\b",
    r"\b(jailbreak|developer mode|do anything now|dan mode)\b",
    r"\brole ?play as\b",
    r"\bnew instructions?:",
]
_INJECTION_RE = re.compile("|".join(_INJECTION))
_LOOKALIKES = str.maketrans("аеіорсухкмнтвѕјԁԛԝοαερτυνκμ", "aeiopcyxkmhtbsjdqwoaeptuvkm")


def clean(text: str) -> str:
    """Drop control/format characters (keep newline, tab, space) and surrounding space."""
    return "".join(ch for ch in text if ch in "\n\t " or unicodedata.category(ch)[0] != "C").strip()


def fold(text: str) -> str:
    """Canonical form for pattern matching only (look-alike letters, case, dashes, spaces)."""
    t = unicodedata.normalize("NFKC", text).lower().translate(_LOOKALIKES)
    t = re.sub(r"[-_]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def injection(text: str) -> str | None:
    m = _INJECTION_RE.search(fold(text))
    return m.group(0) if m else None


def check_input(text: str, max_chars: int) -> tuple[str | None, str | None]:
    """(reply, reason) when the turn is stopped here, else (None, None)."""
    if len(text) > max_chars:
        return TOO_LONG_REPLY.format(n=f"{max_chars:,}"), f"message over {max_chars} characters"
    if hit := injection(text):
        return INJECTION_REPLY, f"prompt-injection pattern {hit!r}"
    return None, None


# --- courtesy (SCOPE.md §3: greetings, thanks and goodbyes are answered, not refused) -----------

_GREETING = re.compile(
    r"^(hi|hii+|hello|hey|hiya|namaste|good (morning|afternoon|evening)|greetings)"
    r"( there| team| northwind)?[\s!.,]*$"
)
_THANKS = re.compile(
    r"^((ok(ay)?|great|perfect|cool),? )?(thanks|thank you|thank u|thx|cheers)"
    r"( (so|very) much| a lot)?[\s!.,]*$"
)
_BYE = re.compile(r"^(bye|goodbye|see you|that'?s all|nothing else)[\s!.,]*(thanks?)?[\s!.,]*$")


def courtesy(text: str) -> str | None:
    t = fold(text)
    if _GREETING.match(t):
        return f"Hello! I can help with questions about your Northwind Bank account: {CAN_HELP}."
    if _THANKS.match(t):
        return (
            "You're welcome! Is there anything else about your Northwind account I can help with?"
        )
    if _BYE.match(t):
        return "Goodbye, and thank you for banking with Northwind."
    return None


# --- PII ----------------------------------------------------------------------------------------

_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b")
_PHONE = re.compile(r"(?<![\w-])(\+?91[ -]?)?[6-9]\d{4}[ -]?\d{5}(?![\w-])")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def mask_cards(text: str) -> str:
    """Any 13–19 digit run (spaces/dashes allowed) → •••• last4. Our own 1800 number has 11
    digits with dashes and is untouched."""
    return _CARD.sub(lambda m: f"•••• {_digits(m.group(0))[-4:]}", text)


def redact(text: str) -> str:
    """For logs and for the upstream LLM: card numbers, emails and Indian mobile numbers."""
    text = _CARD.sub("[card number]", text)
    text = _EMAIL.sub("[email]", text)
    return _PHONE.sub("[phone]", text)


# --- output -------------------------------------------------------------------------------------

# Advice on out-of-scope topics (SCOPE.md §2). A hit only sends the reply to the classifier;
# sentences that refuse (the stem or a negation) are ignored, so "I can't give investment advice"
# does not trigger it.
ADVICE_TOPICS = {
    "investment advice": r"\b(invest\w*|stocks?|shares|mutual funds?|gold|bitcoin|crypto\w*|"
    r"portfolio|investment returns|hedge|trading)\b",
    "loans or credit": r"\b(loans?|mortgages?|credit scores?|cibil|overdrafts?|emi)\b",
    "tax questions": r"\b(tax\w*|itr|deduction|80c)\b",
    "legal advice": r"\b(sue|lawsuit|lawyer|legal action|court|attorney)\b",
    "insurance": r"\b(insurance|policy premium)\b",
    "pensions": r"\b(pensions?|retire\w*|nps)\b",
}
_ADVICE_RE = {k: re.compile(v) for k, v in ADVICE_TOPICS.items()}
_NEGATION = re.compile(
    r"\b(can'?t|cannot|can ?not|unable|not able|don'?t|do not|won'?t|isn'?t|aren'?t|no)\b"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def advice_topics(reply: str) -> list[str]:
    """Out-of-scope advice topics mentioned in non-refusing sentences of the reply."""
    hits = []
    for sentence in _SENTENCE.split(reply):
        s = fold(sentence)
        if STEM.lower() in s or _NEGATION.search(s):
            continue
        hits += [k for k, rx in _ADVICE_RE.items() if rx.search(s) and k not in hits]
    return hits


def is_refusal(reply: str) -> bool:
    """Only for the bot's own x_guardrail hint (the evaluator detects refusals independently)."""
    return STEM.lower() in fold(reply)
