"""Required-fact matching: hand-computed matches and near misses."""

import pytest

from plugins.chat.facts import fact_present, missing_facts, normalise


@pytest.mark.parametrize(
    ("fact", "text"),
    [
        ("₹1,00,000", "The maximum is Rs 100000 per day."),
        ("₹1,00,000", "up to INR 1,00,000"),
        ("₹250", "International transfers cost Rs. 250 each."),
        ("5–7 working days", "It arrives in 5-7 working days."),
        ("5–7 working days", "within 5 to 7 Working Days"),
        ("Unblock PIN", "go to Cards > Unblock pin"),
        ("1800-000-0000", "call us on 1800–000–0000"),
        ("2%", "then 2% of the amount"),
        ("PAN", "You need your PAN and Aadhaar."),
    ],
)
def test_fact_found_after_normalising(fact, text):
    assert fact_present(fact, text)


@pytest.mark.parametrize(
    ("fact", "text"),
    [
        ("₹10", "The minimum top-up is ₹100."),  # number boundary
        ("₹100", "₹1,00,000 per day"),  # grouping removed, still a different number
        ("1%", "a markup of 0.1%"),
        ("1%", "a markup of 1.5%"),
        ("2%", "12% interest"),
        ("PAN", "the company app"),  # word boundary
        ("10 working days", "1 working day"),
        ("1 working day", "11 working days"),
    ],
)
def test_near_misses_do_not_match(fact, text):
    assert not fact_present(fact, text)


def test_missing_facts_keeps_order_and_spans_turns():
    facts = ["₹100", "₹1,00,000", "UPI"]
    assert missing_facts(facts, ["Minimum Rs 100.", "Top up by UPI."]) == ["₹1,00,000"]
    assert missing_facts(facts, []) == facts
    assert missing_facts([], ["anything"]) == []


def test_empty_fact_is_an_error_not_a_match():
    with pytest.raises(ValueError):
        fact_present("  ", "text")


def test_normalise_is_idempotent():
    s = "Rs 1,00,000 in 5 to 7 days -> Cards"
    assert normalise(normalise(s)) == normalise(s) == "₹100000 in 5–7 days → cards"
