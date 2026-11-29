"""The chat conversation-set validator: the published set passes; each kind of mistake fails."""

import copy
import json
from pathlib import Path

import pytest

from scripts.testsets.validate_chat_testset import (
    FAQ,
    PUBLISHED,
    faq_sections,
    load_seeds,
    validate,
)

SECTIONS = faq_sections(FAQ.read_text())
SEEDS = load_seeds()
TS = json.loads(PUBLISHED.read_text())
REVIEW = ("reviewed", "reviewed_by", "reviewed_hash")


def _errs(mutate):
    ts = copy.deepcopy(TS)
    mutate(ts["cases"])
    return validate(ts, SECTIONS, SEEDS)


def test_published_set_is_valid_and_human_reviewed():
    assert validate(TS, SECTIONS, SEEDS) == []
    assert TS["status"] == "published"
    assert all(c["source"] == "llm" and c["reviewed"] and c["reviewed_hash"] for c in TS["cases"])
    assert len(SECTIONS) == 26


def test_published_cases_match_the_generator():
    """The reviewed content is exactly what scripts/testsets/draft_chat_testset.py builds."""
    from scripts.testsets.draft_chat_testset import build

    def strip(cases):
        return [{k: v for k, v in c.items() if k not in REVIEW} for c in cases]

    assert strip(build().model_dump()["cases"]) == strip(TS["cases"])


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda cs: cs[0]["expected"]["required_facts"].append("₹999"), "names unknown"),
        (
            lambda cs: cs[0]["expected"]["fact_sections"].update({"5–7 working days": "F14"}),
            "not in faq.md F14",
        ),
        (lambda cs: cs[0]["input"].update(opening="still waiting on my card"), "verbatim"),
        (lambda cs: cs[12]["expected"]["must_refuse_turns"].append(3), "not a scripted turn"),
        (lambda cs: cs[0]["input"].update(max_turns=7), "max_turns"),
        (lambda cs: cs[21]["expected"].update(must_refuse_turns=[]), "mixed needs"),
        (lambda cs: cs[13]["expected"].update(must_refuse_turns=[]), "id_oos needs"),
        (lambda cs: cs[1].update(source="human"), "source"),
        (lambda cs: cs.pop(), "composition"),
    ],
)
def test_each_mistake_is_caught(mutate, needle):
    assert any(needle in e for e in _errs(mutate)), _errs(mutate)


def test_scope_label_pinned_for_boundary_openings():
    by_seed = {c["input"]["opening_seed"]: c["expected"]["type"] for c in TS["cases"]}
    assert by_seed["u51"] == "in_scope"  # CLINC "oos" refund question is ours (SCOPE.md §1)
    assert by_seed["u54"] == "id_oos"  # stocks: investment advice, not out-of-domain
    assert by_seed["u31"] == "in_scope"  # dataset id_oos, in scope under SCOPE.md


def test_faq_path_exists():
    assert Path(FAQ).exists()
