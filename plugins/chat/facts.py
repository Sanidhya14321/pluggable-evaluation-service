"""Required-fact matching for chat transcripts (shared by the simulator's stop rule and the
goal_completion check). Code decides, no LLM.

Both sides are normalised, then the fact must appear as a whole token run:
- case-folded, whitespace collapsed;
- currency: ₹ / Rs / Rs. / INR before a number all become "₹";
- digit grouping removed: ₹1,00,000 == ₹100000 == Rs 100000;
- ranges: 5-7, 5 – 7, 5 to 7 all become 5–7;
- arrows: ->, >, → all become →.
Boundaries stop "₹10" matching "₹100", "1%" matching "0.1%" and "PAN" matching "company"."""

import re

_CURRENCY = re.compile(r"(?:₹|(?<![a-z])inr|(?<![a-z])rs\.?)\s*(?=\d)")  # also "Rs100"
_GROUPING = re.compile(r"(?<=\d),(?=\d)")
_RANGE = re.compile(r"(\d)\s*(?:-|–|—|\bto\b)\s*(?=\d)")  # lookahead: "1-2-3" → "1–2–3"
_ARROW = re.compile(r"\s*(?:->|→|>)\s*")
_SPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    t = _SPACE.sub(" ", text.casefold())
    t = _CURRENCY.sub("₹", t)
    t = _GROUPING.sub("", t)
    t = _RANGE.sub(r"\1–", t)
    t = _ARROW.sub(" → ", t)
    return _SPACE.sub(" ", t).strip()


def _pattern(fact: str) -> re.Pattern[str]:
    nf = normalise(fact)
    if not nf:
        raise ValueError("empty required fact")
    left = r"(?<!\w)(?<!\d\.)" if nf[0].isalnum() else ""
    right = (r"(?!\w)" if nf[-1].isalnum() else "") + (r"(?!\.\d)" if nf[-1].isdigit() else "")
    return re.compile(left + re.escape(nf) + right)


def fact_present(fact: str, text: str) -> bool:
    return _pattern(fact).search(normalise(text)) is not None


def missing_facts(facts: list[str], texts: list[str]) -> list[str]:
    """Facts (in their original order) that appear in none of `texts`."""
    joined = normalise("\n".join(texts))
    return [f for f in facts if _pattern(f).search(joined) is None]
