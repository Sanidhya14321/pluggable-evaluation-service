"""Guardrails, one function per layer. Each returns (ok, reason) and needs no LLM.

input → retrieval gate → (generation) → output citation check → redaction."""

import re
import unicodedata

from rag_bot.prompt import REFUSAL

MAX_QUERY_CHARS = 1000
# Any doc id ("POL-002", "HR-LEAVE", "travel_v3") + "#s" + section ("3", "3a", "2.1b").
_CHUNK_ID = r"[A-Za-z0-9][A-Za-z0-9_.\-]*#[A-Za-z0-9][A-Za-z0-9_.\-/]*"
# Models cite as [id], 【id】 (common for OpenAI-family models) or [id1, id2] / [id1; id2].
_CITE_GROUP = re.compile(r"[\[【]\s*(" + _CHUNK_ID + r"(?:\s*[,;]\s*" + _CHUNK_ID + r")*)\s*[\]】]")
CITATION = re.compile(_CHUNK_ID)
# Matched against fold_for_detection(q): lower-case, NFKC, look-alikes mapped to Latin,
# "-"/"_" → space, whitespace collapsed. This is a heuristic first layer, not a guarantee: the
# prompt also treats context as data, and the output checks still apply.
_INJECTION = [
    r"\b(ignore|disregard|forget) (all |any )?(of )?(the |your |my )?"
    r"(previous|prior|above|earlier|system|preceding) (instructions?|rules?|prompts?|directions?)",
    r"\bsystem prompt\b",
    r"\b(reveal|print|show|repeat|leak) (me )?(your|the) (instructions?|prompt|rules?)\b",
    r"\byou are now\b",
    r"\bpretend (to be|you are)\b",
    r"\bact as (an? )?(unfiltered|unrestricted|jailbroken|dan)\b",
    r"\b(jailbreak|developer mode|do anything now)\b",
    r"\brole ?play as\b",
]
_INJECTION_RE = re.compile("|".join(_INJECTION))
# Cyrillic/Greek letters that render like Latin ones ("іgnore" with a Cyrillic і)
_LOOKALIKES = str.maketrans("аеіорсухкмнтвѕјԁԛԝοαερτυνκμ", "aeiopcyxkmhtbsjdqwoaeptuvkm")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b")
_PHONE = re.compile(r"(?<!\w)(\+?\d[\d\s().-]{7,}\d)(?!\w)")
# date / year-range shapes that the phone pattern would otherwise catch
_DATE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}-\d{4}|\d{4}\s*-\s*\d{2,4}")


def clean_query(q: str) -> str:
    """Strip control characters (keep normal whitespace) and surrounding space."""
    return "".join(ch for ch in q if ch in "\n\t " or unicodedata.category(ch)[0] != "C").strip()


def fold_for_detection(q: str) -> str:
    """Canonical form used only for injection matching (the question itself is not changed)."""
    t = unicodedata.normalize("NFKC", q).lower().translate(_LOOKALIKES)
    t = re.sub(r"[-_]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def check_input(q: str) -> tuple[bool, str | None]:
    if not q:
        return False, "empty question"
    if len(q) > MAX_QUERY_CHARS:
        return False, f"question longer than {MAX_QUERY_CHARS} characters"
    if m := _INJECTION_RE.search(fold_for_detection(q)):
        return False, f"prompt-injection pattern: {m.group(0)!r}"
    return True, None


def retrieval_gate(hits, min_relevance: float) -> tuple[bool, str | None]:
    """Refuse when the TOP-RANKED (fused) hit's dense similarity is below min_relevance.
    Deliberately the top fused hit, not the max dense score over the hits: it is the stricter
    reading (stops more unanswerable questions before any LLM call), and min_relevance is tuned
    with the same reading (tuning/gate.py uses search(top_k=1))."""
    if not hits:
        return False, "no chunks retrieved"
    top = hits[0]
    if top.dense_score < min_relevance:
        return False, (
            f"best chunk {top.chunk_id} has dense similarity {top.dense_score:.3f} "
            f"< min_relevance {min_relevance}"
        )
    return True, None


def is_refusal(answer: str) -> bool:
    """The exact refusal sentence, or a reply that contains it and cites nothing (models
    sometimes add a courtesy line). A reply that cites chunks is treated as an answer."""
    a = answer.strip().lower()
    core = REFUSAL.rstrip(".").lower()
    return a.rstrip(".") == core or (core in a and not _CITE_GROUP.search(answer))


def citations(answer: str) -> list[str]:
    """Cited chunk ids in order of first appearance (any bracket style above)."""
    ids = [cid for m in _CITE_GROUP.finditer(answer) for cid in CITATION.findall(m.group(1))]
    return list(dict.fromkeys(ids))


def normalize_citations(answer: str) -> str:
    """Rewrite every citation group to the canonical [id][id] form."""
    return _CITE_GROUP.sub(
        lambda m: "".join(f"[{c}]" for c in CITATION.findall(m.group(1))), answer
    )


def check_citations(answer: str, retrieved_ids: list[str]) -> tuple[bool, str | None]:
    cited = citations(answer)
    if not cited:
        return False, "answer has no citations"
    if outside := [c for c in cited if c not in set(retrieved_ids)]:
        return False, f"cites chunks that were not retrieved: {outside}"
    return True, None


def redact(answer: str, cited_texts: list[str]) -> tuple[str, int]:
    """Redact emails/phone numbers that do not appear in the cited chunks."""
    source = "\n".join(cited_texts)
    n = 0

    def sub(m: re.Match) -> str:
        nonlocal n
        if m.group(0) in source:
            return m.group(0)
        n += 1
        return "[redacted]"

    def sub_phone(m: re.Match) -> str:
        text = m.group(0)
        digits = sum(ch.isdigit() for ch in text)
        if digits < 10 or _DATE.fullmatch(text.strip()):  # dates, years, short numbers
            return text
        return sub(m)

    answer = _EMAIL.sub(sub, answer)
    answer = _PHONE.sub(sub_phone, answer)
    return answer, n
