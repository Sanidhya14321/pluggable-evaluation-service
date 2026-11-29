"""Slot filling for eligibility_estimate. Fields and allowed categories come from ml_target's
own GET /models metadata; sex and race are removed before anything else and are never asked
for, stored or sent.

Extraction is code first (regexes for numbers, category words), then the pinned LLM (JSON
only, cached) for what code could not map, constrained to allowed fields and categories.
Code validates every value. A later value for a field overrides the earlier one."""

import json
import re

from assistant.guard import fold
from assistant.llm import LLMClient, LLMError
from assistant.tools import SENSITIVE

RANGES = {
    "age": (17, 100),
    "education-num": (1, 16),
    "capital-gain": (0, 10_000_000),
    "capital-loss": (0, 10_000_000),
    "hours-per-week": (1, 99),
}
_NUM = {
    "age": [
        r"\b(?:i am|i'm|im|age(?: is)?|aged|age:)\s*(\d{2,3})\b",
        r"\b(\d{2,3})\s*(?:years? old|yrs? old|y/?o)\b",
    ],
    "hours-per-week": [
        r"\b(\d{1,2})\s*(?:hours|hrs|h)\b(?:\s*(?:a|per|each)\s*week)?",
        r"\bwork\s*(\d{1,2})\s*(?:hours|hrs)?\b",
    ],
    "education-num": [
        r"\b(\d{1,2})\s*years? of (?:education|schooling|school)\b",
        r"\beducation(?: num| years| level)?(?: is|:)?\s*(\d{1,2})\b",
    ],
    "capital-gain": [r"\bcapital gains?(?: of| is| was|:)?\s*(?:₹|\$|rs\.?)?\s*([\d,]+)\b"],
    "capital-loss": [r"\bcapital loss(?:es)?(?: of| is| was|:)?\s*(?:₹|\$|rs\.?)?\s*([\d,]+)\b"],
}
_ZERO = {"capital-gain": r"\bno capital gains?\b", "capital-loss": r"\bno capital loss(?:es)?\b"}
YES = re.compile(r"^\s*(yes|yep|yeah|sure|ok(ay)?|go ahead|please do|run it|do it|correct)\b", re.I)
EXTRACT_SYSTEM = (
    "Extract profile values the user states in their message. "
    "Allowed fields and values:\n{schema}\n"
    "Return ONLY a JSON object mapping field to value, with only fields the user clearly stated "
    "in this message; use the exact allowed value for categorical fields; numbers as integers. "
    "Return {{}} if none."
)


class Schema:
    def __init__(self, meta: dict):
        self.fields = [f for f in meta["features"] if f not in SENSITIVE]
        self.categorical = [f for f in meta.get("categorical", []) if f in self.fields]
        cats = meta.get("categories", {})
        self.categories = {
            f: [c for c in cats.get(f, []) if c != "missing"] for f in self.categorical
        }

    def validated(self, values: dict) -> dict:
        """Only the fields this schema knows, in model form; invalid values dropped."""
        out = {f: self.valid(f, v) for f, v in values.items()}
        return {f: v for f, v in out.items() if v is not None}

    def valid(self, field: str, value) -> object | None:
        """The value in model form, or None when invalid (never guessed)."""
        if field not in self.fields:
            return None
        if field in self.categorical:
            by = {fold(c.replace("-", " ")): c for c in self.categories[field]}
            return by.get(fold(str(value).replace("-", " ")))
        try:
            n = int(str(value).replace(",", ""))
        except ValueError:
            return None
        lo, hi = RANGES.get(field, (0, 10**9))
        return n if lo <= n <= hi else None


def extract_code(text: str, schema: Schema) -> dict:
    t, out = fold(text), {}
    for field, pats in _NUM.items():
        if field not in schema.fields:
            continue
        if field in _ZERO and re.search(_ZERO[field], t):
            out[field] = 0
            continue
        for pat in pats:
            if (m := re.search(pat, t)) and (v := schema.valid(field, m.group(1))) is not None:
                out[field] = v
                break
    for field in schema.categorical:
        hits = [
            c
            for c in schema.categories[field]
            if re.search(r"(?<!\w)" + re.escape(fold(c.replace("-", " "))) + r"(?!\w)", t)
        ]
        if hits:
            out[field] = max(hits, key=len)
    return out


def extract_llm(text: str, schema: Schema, llm: LLMClient | None, want: list[str]) -> dict:
    if llm is None or not want:
        return {}
    spec = "\n".join(
        f"- {f}: " + (", ".join(schema.categories[f]) if f in schema.categorical else "integer")
        for f in want
    )
    msgs = [
        {"role": "system", "content": EXTRACT_SYSTEM.format(schema=spec)},
        {"role": "user", "content": text},
    ]
    try:
        raw = llm.complete(msgs).content
        data = json.loads(re.search(r"\{.*\}", raw, flags=re.S).group(0))
    except (LLMError, AttributeError, json.JSONDecodeError):
        return {}
    return schema.validated({f: v for f, v in data.items() if f in want})


def merge(slots: dict, new: dict) -> list[dict]:
    """Apply new values (later wins); returns the corrections [{field, old, new}]."""
    fixes = [
        {"field": f, "old": slots[f], "new": v}
        for f, v in new.items()
        if f in slots and slots[f] != v
    ]
    slots.update({f: v for f, v in new.items() if f not in SENSITIVE})
    return fixes


def missing(slots: dict, schema: Schema) -> list[str]:
    return [f for f in schema.fields if f not in slots]


def ask(fields: list[str], questions: dict[str, str]) -> str:
    qs = [questions[f] for f in fields]
    lead = "To estimate the income band I need a few details. " if len(fields) else ""
    return lead + " ".join(qs)


def show(slots: dict, schema: Schema) -> str:
    items = "; ".join(f"{f}: {slots[f]}" for f in schema.fields)
    return (
        f"Here is the profile I have: {items}. "
        "Shall I run the estimate? Reply yes, or correct any value."
    )
