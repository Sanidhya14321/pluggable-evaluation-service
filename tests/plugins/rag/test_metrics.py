"""plugins/rag/metrics.py — every expected value computed by hand in the comments."""

import pytest

from plugins.rag import metrics as m


def test_precision_and_rank_aware_precision():
    ranked = ["x1", "g1", "x2", "x3", "g2"]
    gold = {"g1", "g2"}
    # precision@5 = 2 relevant / 5 = 0.4
    assert m.precision_at_k(ranked, gold) == pytest.approx(0.4)
    # relevant at ranks 2 and 5: P@2 = 1/2, P@5 = 2/5 → AP = (0.5 + 0.4) / 2 = 0.45
    assert m.average_precision(ranked, gold) == pytest.approx(0.45)
    assert m.average_precision(["g1", "g2", "x"], gold) == pytest.approx(1.0)  # (1/1 + 2/2) / 2
    assert m.average_precision(["x", "y"], gold) == 0.0
    assert m.precision_at_k([], gold) == 0.0


def test_recall_and_reciprocal_rank():
    assert m.recall(["g1", "x"], {"g1", "g2"}) == pytest.approx(0.5)  # 1 of 2
    assert m.reciprocal_rank(["x", "x2", "g1"], {"g1"}) == pytest.approx(1 / 3)
    assert m.reciprocal_rank(["x", "y"], {"g1"}) == 0.0  # a real miss scores 0


@pytest.mark.parametrize(
    "a, b",
    [
        ("INR 2,000", "₹2000"),
        ("INR 1,50,000", "inr 150000"),
        ("Rs. 7,500", "INR 7500"),
        ("three written quotes", "3 written quotes"),
        ("within thirty days", "within 30 days"),
        ("twenty-six weeks", "26 weeks"),
        ("ninety five", "95"),
        # what gpt-oss-120b actually emits: narrow no-break spaces and non-breaking hyphens
        ("INR\u202f7,500 within\u202f30\u202fdays", "INR 7,500 within 30 days"),
        ("Tier\u20111 city", "Tier-1 city"),
        ("employee\u2019s notice", "employee's notice"),
        ("15 per cent", "15%"),
        ("  26   Weeks ", "26 weeks"),
    ],
)
def test_normalize_equivalences(a, b):
    assert m.normalize(a) == m.normalize(b)


def test_key_facts_found_and_missing():
    found, missing = m.key_facts(
        "Within thirty days? No: 30 days [POL-002#s1], ₹7,500 cap.",
        ["30 days", "INR 7,500", "60 days"],
    )
    assert found == ["30 days", "INR 7,500"] and missing == ["60 days"]
    assert m.key_facts("I can't find this in the company policies.", ["30 days"]) == (
        [],
        ["30 days"],
    )


def test_key_fact_alternatives_and_word_boundaries():
    assert m.key_facts("Alcohol is non‑reimbursable.", ["not reimbursable | non-reimbursable"])[0]
    # substring matching used to accept these
    assert m.key_facts("within 130 days", ["30 days"]) == ([], ["30 days"])
    assert m.key_facts("INR 2,00,000 limit", ["three"]) == ([], ["three"])  # "3" ≠ any stray 3
    assert m.key_facts("needs three written quotes", ["3 written quotes"])[0]
