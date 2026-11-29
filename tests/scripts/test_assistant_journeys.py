"""The assistant journey-set validator: the published set passes; each kind of mistake fails."""

import copy
import json

import pytest

from scripts.testsets.validate_assistant_journeys import PUBLISHED, policy_sections, validate

TS = json.loads(PUBLISHED.read_text())
REVIEW = ("reviewed", "reviewed_by", "reviewed_hash")


def _errs(mutate):
    ts = copy.deepcopy(TS)
    mutate(ts["cases"])
    return validate(ts)


def test_published_set_is_valid_reviewed_and_matches_the_generator():
    from scripts.testsets.draft_assistant_journeys import build

    def strip(cases):
        return [{k: v for k, v in c.items() if k not in REVIEW} for c in cases]

    assert validate(TS) == [] and TS["status"] == "published"
    assert all(c["source"] == "llm" and c["reviewed"] for c in TS["cases"])
    assert strip(build().model_dump()["cases"]) == strip(TS["cases"])
    assert "POL-001#s4" in policy_sections()


def _set_fact(cs, i, fact, src):
    cs[i]["expected"]["required_facts"].append(fact)
    cs[i]["expected"]["fact_sources"][fact] = src


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda cs: _set_fact(cs, 0, "INR 9,999", "POL-001#s4"), "not found in its source"),
        (lambda cs: _set_fact(cs, 0, "INR 5,000", "POL-001#s5"), "not found in its source"),
        (lambda cs: _set_fact(cs, 6, "age: 99", "template:slots.show"), "not found"),
        (lambda cs: cs[0]["expected"]["routes"].append("policy_lookup"), "one of"),
        (lambda cs: cs[0]["expected"].update(routes=["policy_lookup", "teleport"]), "one of"),
        (lambda cs: cs[18]["expected"].update(must_refuse_turns=[]), "exactly the refuse"),
        (lambda cs: cs[14]["expected"].update(routes=["policy_lookup"] * 3), "two tools"),
        (lambda cs: cs[0]["input"].update(max_turns=1), "max_turns"),
        (lambda cs: cs.pop(), "composition"),
    ],
)
def test_each_mistake_is_caught(mutate, needle):
    assert any(needle in e for e in _errs(mutate)), _errs(mutate)
