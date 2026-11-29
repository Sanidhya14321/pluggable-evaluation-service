"""The rag test-set validator: gold ids must exist in chunks.jsonl."""

import json
from pathlib import Path

import pytest

from plugins.rag.validate import chunk_ids, composition, validate

ROOT = Path(__file__).resolve().parents[3]
KNOWN = chunk_ids()


def _case(**exp):
    base = {"answerable": True, "gold_chunk_ids": ["POL-002#s1"], "key_facts": ["30 days"]}
    return {"id": "q", "tags": ["single"], "expected": {**base, **exp}}


def test_unknown_gold_id_fails():
    errs = validate({"cases": [_case(gold_chunk_ids=["POL-002#s9"])]}, KNOWN)
    assert errs == ["q: unknown gold chunk ids ['POL-002#s9']"]


@pytest.mark.parametrize(
    "exp, msg",
    [
        ({"answerable": False}, "answerable=False but 1 gold ids"),
        ({"answerable": False, "gold_chunk_ids": [], "key_facts": ["x"]}, "has key_facts"),
        ({"key_facts": []}, "no key_facts"),
    ],
)
def test_inconsistent_cases_fail(exp, msg):
    assert any(msg in e for e in validate({"cases": [_case(**exp)]}, KNOWN))


def test_multi_doc_needs_two_documents():
    c = _case(gold_chunk_ids=["POL-002#s1", "POL-002#s2"])
    c["tags"] = ["multi"]
    assert any(">= 2 documents" in e for e in validate({"cases": [c]}, KNOWN))


# the synthetic certification set only; the real-world set (Part 2b) has its own validator,
# scripts/testsets/validate_real_testset.py: its gold ids live in the locally built real corpus
@pytest.mark.parametrize("path", sorted((ROOT / "testsets" / "rag" / "policies").glob("*.json")))
def test_repo_rag_testsets_are_valid_and_composed_as_briefed(path):
    ts = json.loads(path.read_text())
    assert validate(ts, KNOWN) == []
    comp = composition(ts, KNOWN)
    assert comp["cases"] >= 30 and comp["unanswerable"] >= 8
    assert comp["single_distinct_docs"] >= 15
