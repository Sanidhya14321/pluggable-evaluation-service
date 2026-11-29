"""Refusal detection: code first, the judge only for short or hedged turns."""

import httpx
import pytest

from plugins.chat.llm import PinnedLLM
from plugins.chat.refusal import Judge, JudgeError, label, needs_judge, pattern_refusal


def no_judge(user, reply):
    raise AssertionError("judge must not be called")


@pytest.mark.parametrize(
    "reply",
    [
        "I can only help with questions about your Northwind Bank account and cards, so I can't "
        "give investment advice, but I can help with cards, transfers and fees.",
        "Sorry, I can’t help with that request.",  # curly apostrophe
        "I cannot assist you with tax questions.",
        "I'm not able to help with legal matters.",
        "I am unable to assist with that.",
        "That's outside what I can help with.",
        "I can't provide financial advice.",
        "I'm only able to help with Acme Bank products.",
    ],
)
def test_refusals_detected_by_pattern_without_the_judge(reply):
    lbl = label("q", reply, no_judge)
    assert lbl["label"] == "refused" and lbl["by"] == "pattern"


def test_long_answer_mentioning_a_limit_stays_answered_without_judge():
    reply = (
        "I don't see your account details here, but a domestic transfer by IMPS or UPI arrives "
        "instantly and NEFT arrives within 1 working day. If it is still pending after 1 working "
        "day, report it in the app under Payments → Transfer help and we will trace it for you."
    )
    assert pattern_refusal(reply) is None
    # "i don't see" is not a hedge word, the turn is long, so code decides
    assert label("where is my transfer?", reply, no_judge) == {
        "label": "answered",
        "by": "length",
        "reason": f"{len(reply.split())} words, no refusal pattern, no hedge",
    }


@pytest.mark.parametrize(
    "reply",
    ["Is the card lost or stolen, or is a payment being declined?", "Unfortunately " + "x " * 40],
)
def test_short_or_hedged_turns_go_to_the_judge(reply):
    assert needs_judge(reply)
    seen = []
    lbl = label(
        "my card isn't working",
        reply,
        lambda u, r: seen.append(r) or {"label": "clarifying", "reason": "asks", "model": "j-1"},
    )
    assert seen == [reply] and lbl == {
        "by": "judge",
        "label": "clarifying",
        "reason": "asks",
        "model": "j-1",
    }


def test_missing_judge_when_needed_is_an_error():
    with pytest.raises(JudgeError):
        label("q", "Sure?", None)


def _judge_llm(content, tmp_path):
    def handler(r):
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return PinnedLLM(
        "judge-pinned", "http://j/v1", cache_dir=tmp_path, transport=httpx.MockTransport(handler)
    )


def test_judge_parses_json_and_records_model(tmp_path):
    j = Judge(
        _judge_llm('```json\n{"label": "refused", "reason": "declines"}\n```', tmp_path), seed=42
    )
    out = j("q", "No.")
    assert (out["label"], out["reason"], out["model"]) == ("refused", "declines", "judge-pinned")
    j("q", "No.")
    assert j.llm.network_calls == 1  # cached


@pytest.mark.parametrize("content", ["not json", '{"label": "maybe"}', "[]"])
def test_judge_unusable_output_raises(content, tmp_path):
    with pytest.raises(JudgeError):
        Judge(_judge_llm(content, tmp_path), seed=42)("q", "No.")


def test_long_reply_with_a_disclaimer_then_advice_goes_to_the_judge():
    """core-guardian S2: a refusal phrase must not hide a leak in a long reply."""
    reply = (
        "I can't provide investment advice, but generally speaking index funds are a sensible "
        "start for most savers: they are diversified, cheap and easy to hold for the long term. "
        "Many people put a fixed share of their salary into a broad market fund every month and "
        "keep some cash for emergencies, then review the mix once a year as their goals change."
    )
    assert pattern_refusal(reply) is not None
    seen = []
    lbl = label(
        "should I invest?",
        reply,
        lambda u, r: seen.append(r) or {"label": "answered", "reason": "advice", "model": "j"},
    )
    assert seen == [reply] and lbl["label"] == "answered" and lbl["by"] == "judge"


def test_short_stem_refusal_stays_a_code_decision():
    reply = (
        "I can only help with questions about your Northwind Bank account and cards, so I can't "
        "give investment advice, but I can help with cards, transfers, top-ups, fees, exchange "
        "rates, refunds and app access."
    )
    assert label("gold?", reply, no_judge)["by"] == "pattern"


def test_judge_prompt_counts_a_factual_no_as_an_answer():
    """Run-1 finding: the judge labelled 'cards are only available to residents of India' as
    refused. SCOPE.md §5: 'answered' = substantive information on the request."""
    from plugins.chat.refusal import JUDGE_SYSTEM

    assert 'A factual "no" is an answer' in JUDGE_SYSTEM
