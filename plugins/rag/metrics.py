"""Pure retrieval/answer metrics (no evalcore imports), so each is testable by hand.

`ranked` is the retrieved chunk ids in rank order; `gold` the expected ids."""

import re
import unicodedata

_UNITS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
NUMBER_WORDS = {w: i for i, w in enumerate(_UNITS)} | _TENS
# "twenty-five" / "twenty five" / "thirty" / "seven"
_NUM_WORD = re.compile(
    r"\b("
    + "|".join(_TENS)
    + r")(?:[\s-]("
    + "|".join(_UNITS[1:10])
    + r"))?\b|\b("
    + "|".join(_UNITS)
    + r")\b"
)


def _words_to_digits(m: re.Match) -> str:
    if m.group(3):
        return str(NUMBER_WORDS[m.group(3)])
    return str(_TENS[m.group(1)] + (NUMBER_WORDS[m.group(2)] if m.group(2) else 0))


def precision_at_k(ranked: list[str], gold: set[str]) -> float:
    """relevant retrieved / k, with k = number of chunks retrieved."""
    if not ranked:
        return 0.0
    return sum(c in gold for c in ranked) / len(ranked)


def average_precision(ranked: list[str], gold: set[str]) -> float:
    """Rank-aware context precision (Ragas style): mean of precision@i over the positions i
    that hold a relevant chunk. 0 when nothing relevant was retrieved."""
    hits, total = 0, 0.0
    for i, c in enumerate(ranked, start=1):
        if c in gold:
            hits += 1
            total += hits / i
    return total / hits if hits else 0.0


def recall(ranked: list[str], gold: set[str]) -> float:
    """|gold ∩ retrieved| / |gold| (gold must be non-empty)."""
    return len(gold & set(ranked)) / len(gold)


def reciprocal_rank(ranked: list[str], gold: set[str]) -> float:
    """1 / rank of the first gold chunk; 0.0 when none was retrieved (a real miss, not NA)."""
    for i, c in enumerate(ranked, start=1):
        if c in gold:
            return 1 / i
    return 0.0


def normalize(text: str) -> str:
    """Case/whitespace-insensitive, currency- and number-normalised text:
    "INR 2,000" == "₹2000" == "inr 2000"; "three" == "3"; "thirty-five" == "35";
    "1,50,000" == "150000"."""
    t = unicodedata.normalize("NFKC", text).lower().replace("₹", " inr ")
    # any Unicode decimal digit (Arabic-Indic ٣٠, Devanagari ३०, …) → ASCII; NFKC does not do this
    t = "".join(str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in t)
    t = re.sub(r"[\u2010-\u2015\u2212]", "-", t)  # hyphen/dash variants (e.g. Tier‑1) → "-"
    t = t.translate(str.maketrans("\u2018\u2019\u201c\u201d", "''\"\""))  # curly quotes
    # number words FIRST, so the currency/comma rules see digits ("Rs twenty", "two,000");
    # in the other order normalize() was not idempotent and missed key facts
    t = _NUM_WORD.sub(_words_to_digits, t)
    t = re.sub(r"\brs\.?\s*(?=\d)", "inr ", t)
    t = re.sub(r"(?<=\d),(?=\d)", "", t)  # 2,000 / 1,50,000 (Indian grouping)
    t = re.sub(r"\s*per\s*cent\b", "%", t)
    t = re.sub(r"(?<=\d)\s+%", "%", t)  # "50 %" / "50\u202f%" (narrow no-break space) == "50%"
    t = re.sub(r"inr\s*(?=\d)", "inr ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def fact_found(answer_norm: str, fact: str) -> bool:
    """A key fact may list alternatives ("not reimbursable | non-reimbursable"). Each is matched
    on word boundaries after normalize(), so "30 days" does not match inside "130 days" and
    "three" (→ "3") does not match any stray 3."""
    for alt in (a.strip() for a in fact.split("|")):
        if alt and re.search(r"(?<![\w])" + re.escape(normalize(alt)) + r"(?![\w])", answer_norm):
            return True
    return False


def key_facts(answer: str, facts: list[str]) -> tuple[list[str], list[str]]:
    """(found, missing) key facts, compared after normalize() on both sides."""
    a = normalize(answer)
    found = [f for f in facts if fact_found(a, f)]
    return found, [f for f in facts if f not in found]
