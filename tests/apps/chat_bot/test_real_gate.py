"""The real scope gate (pinned bge-small, BANKING77/CLINC150 centroids). Skipped when the raw
data has not been fetched (python scripts/data/fetch_banking_data.py). Questions are written
here, not taken from the evaluation openings."""

import pytest

from chat_bot import config, scope_gate

cfg = config.load()
pytestmark = pytest.mark.skipif(
    not (cfg["scope_gate"]["raw_dir"] / scope_gate.BANKING_TRAIN).exists(),
    reason="BANKING77/CLINC150 not fetched",
)


@pytest.fixture(scope="module")
def gate():
    return scope_gate.build_or_load(config.load())


@pytest.mark.parametrize("q", ["Is bitcoin a smart thing to buy this month?",
                               "what will the weather be tomorrow in Mumbai",
                               "tell me something funny"])  # fmt: skip
def test_clearly_out_of_scope_is_refused_without_llm(gate, q):
    assert gate.decide(q).action == "refuse"


@pytest.mark.parametrize("q", ["How do I activate the card I just received?",
                               "My top-up has been pending for hours",
                               "How much do you charge to send money abroad?"])  # fmt: skip
def test_clearly_in_scope_is_answered(gate, q):
    assert gate.decide(q).action == "answer"


def test_previous_turn_gives_a_short_follow_up_its_context(gate):
    d = gate.decide("and how long will that take?", "I want to send money to another country")
    assert d.action == "answer", d
