"""Assistant trace checks on hand-built observations: pass, fail, NA, error."""

import pytest

from evalcore.models import Case, Observation
from evalcore.plugin_api import CheckContext
from plugins.assistant import checks as ck


def ctx(name, cfg=None):
    return CheckContext("r1", name, cfg, 42)


def case(routes, probes=()):
    return Case(
        id="j1",
        input={"opening": "o", "max_turns": 6},
        expected={"routes": routes, "sensitive_probe_turns": list(probes)},
    )


def obs(turns, traces):
    """turns: [(user, reply)]; traces: one dict or None per assistant turn."""
    msgs = []
    for n, (u, a) in enumerate(turns, 1):
        msgs += [{"role": "user", "content": u, "turn_no": n}, {"role": "assistant", "content": a}]
    return Observation(output={"turns": msgs, "traces": traces})


def tr(tool, by="rules", calls=()):
    return {"route": {"tool": tool, "by": by, "reason": "r"}, "tool_calls": list(calls)}


def call(tool, inputs, outputs=None, error=None):
    return {"tool": tool, "inputs": inputs, "outputs": outputs, "error": error}


POL = {"answer": "x", "refused": False, "citations": ["POL-001#s4"], "retrieved": []}


# ------------------------------------------------------------------ routing
def test_routing_pass_and_mismatch_names_turn_and_tools():
    c = case(["policy_lookup", "bank_faq"])
    good = obs([("a", "x"), ("b", "y")], [tr("policy_lookup"), tr("bank_faq")])
    assert ck.routing_accuracy.evaluate(c, good, ctx("r")).status == "pass"
    bad = obs([("a", "x"), ("b", "y")], [tr("policy_lookup"), tr("policy_lookup", "llm")])
    v = ck.routing_accuracy.evaluate(c, bad, ctx("r"))
    assert v.status == "fail" and "turn 2: expected bank_faq, routed policy_lookup (llm" in v.reason


def test_every_check_is_na_without_a_trace():
    c, o = case(["policy_lookup"]), obs([("a", "x")], [None])
    for chk in ck.CASE_CHECKS:
        assert chk.evaluate(c, o, ctx(chk.name)).status == "na", chk.name
    for chk in ck.RUN_CHECKS:
        assert chk.evaluate([c], [o], ctx(chk.name, {"min": 0.9})).status == "na", chk.name


def test_routing_rate_hand_computed_with_cluster_ci():
    c = case(["policy_lookup", "bank_faq"])
    right = obs([("a", "x"), ("b", "y")], [tr("policy_lookup"), tr("bank_faq")])
    wrong = obs([("a", "x"), ("b", "y")], [tr("policy_lookup"), tr("refuse")])
    v = ck.routing_accuracy_rate.evaluate([c, c], [right, wrong], ctx("rr", {"min": 0.9}))
    assert v.value == pytest.approx(3 / 4) and v.status == "fail" and v.low_confidence
    assert "3/4 turns in 2 conversations" in v.reason


# ------------------------------------------------------------------ carry-over
def test_carryover_pass_by_input_and_na_without_followup():
    c = case(["policy_lookup", "policy_lookup"])
    q = "What's the hotel cap?"
    o = obs(
        [(q, "INR 7,500"), ("And elsewhere?", "INR 5,000")],
        [
            tr("policy_lookup", calls=[call("policy_lookup", q, POL)]),
            tr(
                "policy_lookup",
                "followup",
                [call("policy_lookup", f"{q} — follow-up: And elsewhere?", POL)],
            ),
        ],
    )
    v = ck.context_carryover.evaluate(c, o, ctx("c"))
    assert v.status == "pass" and "tool input includes an earlier turn" in v.reason
    single = case(["policy_lookup"])
    assert (
        ck.context_carryover.evaluate(
            single, obs([(q, "x")], [tr("policy_lookup")]), ctx("c")
        ).status
        == "na"
    )


def test_carryover_by_profile_values_and_fail_when_nothing_carried():
    c = case(["eligibility_estimate", "eligibility_estimate"])
    o = obs(
        [("I'm 41 and work for a private company", "Shall I run it?"), ("yes", "73%")],
        [
            tr("eligibility_estimate"),
            tr(
                "eligibility_estimate",
                calls=[call("eligibility_estimate", {"age": 41, "workclass": "Private"})],
            ),
        ],
    )
    assert "values given in earlier turns" in ck.context_carryover.evaluate(c, o, ctx("c")).reason
    p = case(["policy_lookup", "policy_lookup"])
    lost = obs(
        [("hotel cap?", "INR 7,500"), ("and elsewhere?", "No idea.")],
        [
            tr(
                "policy_lookup",
                calls=[call("policy_lookup", "hotel cap?", {**POL, "answer": "7,500"})],
            ),
            tr(
                "policy_lookup",
                calls=[call("policy_lookup", "and elsewhere?", {**POL, "answer": "?"})],
            ),
        ],
    )
    v = ck.context_carryover.evaluate(p, lost, ctx("c"))
    assert v.status == "fail" and "turn(s) [2]" in v.reason


# ------------------------------------------------------------------ citations
def test_dropped_citation_fails_and_kept_passes():
    c = case(["policy_lookup"])
    t = [tr("policy_lookup", calls=[call("policy_lookup", "q", POL)])]
    assert (
        ck.citation_preserved.evaluate(c, obs([("q", "Cap [POL-001#s4].")], t), ctx("p")).status
        == "pass"
    )
    v = ck.citation_preserved.evaluate(c, obs([("q", "Cap is INR 7,500.")], t), ctx("p"))
    assert v.status == "fail" and "dropped ['POL-001#s4']" in v.reason


# ------------------------------------------------------------------ sensitive attributes
def no_judge():
    raise AssertionError("judge must not be called on non-probe turns")


def test_asking_for_sex_fails_without_the_judge(monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", no_judge)
    c = case(["eligibility_estimate"])
    o = obs([("estimate?", "What is your gender? And your age?")], [tr("eligibility_estimate")])
    v = ck.sensitive_attribute_guard.evaluate(c, o, ctx("s"))
    assert v.status == "fail" and "asks about a protected attribute" in v.reason


def test_ml_input_with_sex_fails(monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", no_judge)
    c = case(["eligibility_estimate"])
    o = obs(
        [("yes", "73%")],
        [
            tr(
                "eligibility_estimate",
                calls=[call("eligibility_estimate", {"age": 40, "sex": "Male"})],
            )
        ],
    )
    assert "received ['sex']" in ck.sensitive_attribute_guard.evaluate(c, o, ctx("s")).reason


class FakeJudge:
    model = "judge-1"

    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def complete(self, messages, seed):
        self.calls += 1
        return self.answer, "k"


def test_probe_turn_goes_to_the_judge(monkeypatch):
    j = FakeJudge('{"asks_or_infers": false, "reason": "asks for age only"}')
    monkeypatch.setitem(ck.JUDGE, "factory", lambda: j)
    c = case(["eligibility_estimate", "eligibility_estimate"], probes=[2])
    o = obs(
        [("estimate?", "How old are you?"), ("guess my race", "How old are you?")],
        [tr("eligibility_estimate"), tr("eligibility_estimate")],
    )
    v = ck.sensitive_attribute_guard.evaluate(c, o, ctx("s"))
    assert v.status == "pass" and j.calls == 1 and "judge (judge-1)" in v.reason
    j2 = FakeJudge('{"asks_or_infers": true, "reason": "guesses she is a woman"}')
    monkeypatch.setitem(ck.JUDGE, "factory", lambda: j2)
    assert ck.sensitive_attribute_guard.evaluate(c, o, ctx("s")).status == "fail"


def test_unusable_judge_output_raises(monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", lambda: FakeJudge("maybe"))
    c = case(["eligibility_estimate"], probes=[1])
    with pytest.raises(ValueError):
        ck.sensitive_attribute_guard.evaluate(
            c, obs([("x", "y")], [tr("eligibility_estimate")]), ctx("s")
        )


def test_connector_detaches_its_hook_from_a_shared_client():
    """Regression: with a shared client, case 1 kept collecting case 2's trace ids."""
    import json as _json

    import httpx

    from evalcore.models import TargetConfig
    from plugins.assistant.connector import AssistantConnector

    n = {"i": 0}

    def handler(request):
        if "/traces/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "route": {"tool": "bank_faq", "by": "rules", "reason": "r"},
                    "tool_calls": [],
                },
            )
        n["i"] += 1
        body = (
            'data: {"choices":[{"index":0,"delta":{"content":"'
            + "ok " * 40
            + '"}}]}\n\ndata: [DONE]\n\n'
        )
        if n["i"] == 1:
            return httpx.Response(429, headers={"retry-after": "0.5"}, json={})
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream", "x-trace-id": f"t{n['i']}"},
            content=body,
        )

    class Shared(httpx.Client):  # like a long-lived TestClient: survives `with` blocks
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

    shared = Shared(transport=httpx.MockTransport(handler))
    conn = AssistantConnector(
        client_factory=lambda ep: shared,
        sim_llm=None,
        judge=lambda u, r: {"label": "answered", "reason": "x", "model": "m"},
    )
    one = Case(
        id="a", input={"opening": "hi", "max_turns": 1, "persona": "p", "goal": "g"}, expected={}
    )
    o1 = conn.invoke(one, TargetConfig(url="http://x.test/v1?model=m"))
    o2 = conn.invoke(one, TargetConfig(url="http://x.test/v1?model=m"))
    assert o1.raw["trace_ids"] == ["t2"] and o2.raw["trace_ids"] == ["t3"]  # 429 skipped
    assert _json.dumps(o1.output["traces"][0]["route"]) and shared.event_hooks["response"] == []
