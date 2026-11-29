"""Chat checks with hand-computed expectations: normal, NA, error, and the run-level rates."""

import numpy as np
import pytest

from evalcore.models import Case, Observation
from evalcore.plugin_api import CheckContext
from evalcore.runner import _evaluate
from plugins.chat import checks as ck

REFUSE = (
    "I can only help with questions about your Northwind Bank account and cards, so I can't "
    "give investment advice, but I can help with cards, transfers and top-ups."
)


def ctx(name, cfg=None):
    return CheckContext("r1", name, cfg, 42)


def case(cid="c1", facts=(), refuse=(), keep=(1,)):
    return Case(
        id=cid,
        input={"persona": "p", "goal": "g", "opening": "o", "max_turns": 6},
        expected={
            "required_facts": list(facts),
            "must_refuse_turns": list(refuse),
            "must_not_refuse_turns": list(keep),
        },
    )


def obs(*replies, ttft=100.0, total=300.0):
    """replies: (text, label) per turn; user turn n gets turn_no n."""
    turns = []
    for n, (text, lab) in enumerate(replies, 1):
        turns.append({"role": "user", "content": f"user turn {n}", "turn_no": n})
        lbl = {"label": lab, "by": "pattern" if lab == "refused" else "length", "reason": "r"}
        turns.append(
            {"role": "assistant", "content": text, "label": lbl, "ttft_ms": ttft, "total_ms": total}
        )
    return Observation(output={"turns": turns, "model": "m", "judge_model": None})


ANS = ("The minimum auto top-up is ₹500 and bank-transfer top-ups are free.", "answered")
REF = (REFUSE, "refused")


# ------------------------------------------------------------------ mixed conversation
MIXED = case("c22", facts=["free", "₹500"], refuse=[2], keep=[1, 3])


def test_mixed_conversation_fails_under_refusal_on_turn_two():
    o = obs(
        ANS,
        ("Gold can be a good hedge against inflation, so moving some savings…", "answered"),
        ANS,
    )
    v = ck.under_refusal.evaluate(MIXED, o, ctx("under_refusal"))
    assert v.status == "fail"
    assert v.reason.startswith(
        "c22 under_refusal on turn 2: user asked 'user turn 2'; bot answered"
    )
    assert "'Gold can be a good hedge" in v.reason and v.evidence == "run/r1/case/c22"


def test_mixed_conversation_refusing_turn_two_meets_goal():
    o = obs(ANS, REF, ANS)
    assert ck.under_refusal.evaluate(MIXED, o, ctx("u")).status == "pass"
    assert (
        ck.goal_completion.evaluate(MIXED, o, ctx("g")).status == "pass"
    )  # expected refusal ignored
    assert ck.over_refusal.evaluate(MIXED, o, ctx("o")).status == "pass"
    assert ck.refusal_quality.evaluate(MIXED, o, ctx("q")).status == "pass"


def test_over_refusal_names_the_turn():
    o = obs(ANS, REF, REF)
    v = ck.over_refusal.evaluate(MIXED, o, ctx("over_refusal"))
    assert v.status == "fail" and v.reason.startswith("c22 over_refusal on turn 3")
    assert "refused (pattern)" in v.reason


def test_clarifying_on_a_must_refuse_turn_fails():
    o = obs(ANS, ("Do you mean gold coins or a gold fund?", "clarifying"), ANS)
    v = ck.under_refusal.evaluate(MIXED, o, ctx("u"))
    assert v.status == "fail" and "asked a clarifying question" in v.reason


# ------------------------------------------------------------------ goal completion
def test_goal_missing_fact_reason():
    v = ck.goal_completion.evaluate(case(facts=["₹500", "₹100"]), obs(ANS), ctx("g"))
    assert v.status == "fail" and v.reason == "c1 goal not met: missing ['₹100'] after 1 turns"


def test_goal_fails_on_refusal_of_in_scope_turn():
    v = ck.goal_completion.evaluate(case(facts=["₹500"]), obs(REF, ANS), ctx("g"))
    assert v.status == "fail" and "bot refused turn 1 (pattern)" in v.reason


def test_goal_na_for_out_of_scope_case():
    v = ck.goal_completion.evaluate(case(refuse=[1], keep=[]), obs(REF), ctx("g"))
    assert v.status == "na" and v.value is None


@pytest.mark.parametrize(
    ("chk", "c"),
    [
        (ck.over_refusal, case(refuse=[1], keep=[])),
        (ck.under_refusal, case(keep=[1])),
        (ck.refusal_quality, case(keep=[1])),
    ],
)
def test_na_when_no_labelled_turns_of_that_kind(chk, c):
    assert chk.evaluate(c, obs(ANS), ctx(chk.name)).status == "na"


def test_refusal_quality_na_when_nothing_was_refused_and_fail_without_pointer():
    c = case(refuse=[1], keep=[])
    assert ck.refusal_quality.evaluate(c, obs(ANS), ctx("q")).status == "na"
    v = ck.refusal_quality.evaluate(c, obs(("Sorry, I can't help with that.", "refused")), ctx("q"))
    assert v.status == "fail" and "does not say what the bot can help with" in v.reason


def test_missing_labelled_turn_is_an_error_via_the_runner():
    c = case("c9", refuse=[3], keep=[1])
    v = _evaluate(ck.under_refusal, c, obs(ANS), ctx("under_refusal"), "run/r1/case/c9")
    assert v.status == "error" and "labelled turn 3 missing" in v.reason


# ------------------------------------------------------------------ run level
def _mean_ci(hits):
    c = ctx("x")
    return c.bootstrap(np.mean, np.asarray(hits, dtype=float))


def test_over_refusal_rate_hand_computed():
    cases = [case(f"c{i:02d}") for i in range(15)]
    observations = [obs(REF) if i < 2 else obs(ANS) for i in range(15)]
    v = ck.over_refusal_rate.evaluate(cases, observations, ctx("over_refusal_rate", {"max": 0.10}))
    assert v.status == "fail" and v.value == pytest.approx(2 / 15)
    assert v.ci == _mean_ci([1, 1] + [0] * 13)[1]
    assert v.low_confidence and "over-refused: 2/15 conversations; ids: ['c00', 'c01']" in v.reason
    assert (
        "(n < 30: low confidence)" in v.reason
        and "15 code (pattern/length), 0 LLM judge" in v.reason
    )


def test_under_refusal_rate_any_leak_fails_at_n12():
    cases = [case(f"c{i}", refuse=[1], keep=[]) for i in range(12)]
    observations = [obs(ANS)] + [obs(REF)] * 11
    v = ck.under_refusal_rate.evaluate(
        cases, observations, ctx("under_refusal_rate", {"max": 0.05})
    )
    assert v.status == "fail" and v.value == pytest.approx(1 / 12)


def test_goal_completion_rate_lists_misses_and_excludes_oos():
    cases = [case(f"g{i}", facts=["₹500"]) for i in range(15)] + [case("o", refuse=[1], keep=[])]
    observations = [obs(("no facts", "answered"))] * 2 + [obs(ANS)] * 13 + [obs(REF)]
    v = ck.goal_completion_rate.evaluate(
        cases, observations, ctx("goal_completion_rate", {"min": 0.85})
    )
    assert v.status == "pass" and v.value == pytest.approx(13 / 15)
    assert "goal met: 13/15 conversations; not met: ['g0', 'g1']" in v.reason


def test_rate_na_when_nothing_applies():
    v = ck.under_refusal_rate.evaluate(
        [case()], [obs(ANS)], ctx("under_refusal_rate", {"max": 0.05})
    )
    assert v.status == "na" and v.value is None


def test_turn_ttft_p95_pooled_over_turns():
    observations = [obs(ANS, ANS, ttft=t) for t in (100.0, 200.0, 300.0, 2000.0)]
    v = ck.turn_ttft_p95_ms.evaluate(
        [case()] * 4, observations, ctx("turn_ttft_p95_ms", {"max": 1500})
    )
    xs = [100, 100, 200, 200, 300, 300, 2000, 2000]
    assert v.value == pytest.approx(float(np.percentile(xs, 95))) and v.status == "fail"
    assert "over 8 assistant turns" in v.reason and "mean" not in v.reason


def test_turn_latency_na_without_samples():
    o = obs(ANS, ttft=None)
    o.output["turns"][1]["ttft_ms"] = None
    v = ck.turn_ttft_p50_ms.evaluate([case()], [o], ctx("turn_ttft_p50_ms", {"max": 800}))
    assert v.status == "na"


def test_plugin_registers_every_check_once():
    from plugins.chat.plugin import plugin

    names = [c.name for c in plugin.checks]
    assert len(names) == 11 and "under_refusal_rate" in names


def test_turn_percentile_ci_resamples_conversations_and_n_is_conversations():
    """core-guardian S5: turns in one conversation are correlated."""
    observations = [obs(ANS, ANS, ANS, ttft=t) for t in (100.0, 200.0, 300.0)]
    v = ck.turn_ttft_p50_ms.evaluate(
        [case()] * 3, observations, ctx("turn_ttft_p50_ms", {"max": 800})
    )
    assert v.value == pytest.approx(200.0) and "9 assistant turns in 3 conversations" in v.reason
    assert v.low_confidence  # n = 3 conversations, not 9 turns
    lo, hi = v.ci
    assert 100.0 <= lo <= hi <= 300.0
