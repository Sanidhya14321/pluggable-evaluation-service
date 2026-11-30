"""RAG connector pacing: min_interval_s waits between calls to one target, is never sent to the
target, and a bad value is a configuration error (the runner turns it into `error`)."""

import pytest

from plugins.rag import connector


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(connector, "_LAST_ASK", {})


def test_second_call_waits_out_the_interval_and_param_is_removed():
    slept: list[float] = []
    p1, p2 = {"profile": "baseline", "min_interval_s": "5"}, {"min_interval_s": "5"}
    connector.pace("https://rag", p1, sleep=slept.append)
    connector.pace("https://rag", p2, sleep=slept.append)
    assert p1 == {"profile": "baseline"} and p2 == {}  # never forwarded to /ask
    assert len(slept) == 1 and 4.5 < slept[0] <= 5.0  # first call does not wait


def test_targets_are_paced_independently_and_zero_means_no_wait():
    slept: list[float] = []
    connector.pace("https://a", {"min_interval_s": "5"}, sleep=slept.append)
    connector.pace("https://b", {"min_interval_s": "5"}, sleep=slept.append)
    connector.pace("https://a", {}, sleep=slept.append)
    assert slept == []


@pytest.mark.parametrize("bad", ["-1", "61", "abc"])
def test_out_of_range_or_non_numeric_interval_raises(bad):
    with pytest.raises(ValueError):
        connector.pace("https://rag", {"min_interval_s": bad}, sleep=lambda s: None)
