"""Adversarial tests for plugins/assistant: partial traces, a broken trace endpoint (error, not
NA), NA values are None, threshold boundaries, cluster pooling, a raising check blocking the
run, determinism, and false positives/negatives in the trace checks.

Bugs these tests found were fixed in Part 5 step 6; their tests are now regressions."""

import dataclasses
from pathlib import Path

import httpx
import pytest

from evalcore import decide, runner
from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import CheckContext
from plugins.assistant import checks as ck
from plugins.assistant.connector import AssistantConnector
from plugins.assistant.plugin import plugin

ROOT = Path(__file__).resolve().parents[3]
TH = decide.load_thresholds(ROOT / "configs" / "thresholds" / "assistant.yaml")
TARGET = "http://a.test/v1?model=northwind-assistant"
POL = {"answer": "x", "refused": False, "citations": ["POL-001#s4"], "retrieved": []}


# ------------------------------------------------------------------ builders
def ctx(name, cfg=None):
    return CheckContext("r1", name, cfg, 42)


def case(routes, probes=(), cid="j1"):
    return Case(
        id=cid,
        input={"opening": "o", "max_turns": max(len(routes), 1)},
        expected={"routes": routes, "sensitive_probe_turns": list(probes)},
    )


def obs(turns, traces):
    msgs = []
    for n, (u, a) in enumerate(turns, 1):
        msgs += [{"role": "user", "content": u, "turn_no": n}, {"role": "assistant", "content": a}]
    return Observation(output={"turns": msgs, "traces": traces})


def tr(tool, by="rules", calls=()):
    return {"route": {"tool": tool, "by": by, "reason": "r"}, "tool_calls": list(calls)}


def call(tool, inputs, outputs=None, error=None):
    return {"tool": tool, "inputs": inputs, "outputs": outputs, "error": error}


def one_turn(tool_routed, gold="bank_faq", cid="c"):
    return case([gold], cid=cid), obs([("q", "a")], [tr(tool_routed)])


# ------------------------------------------------------------------ fake assistant endpoint
def sse(text):
    return f'data: {{"choices":[{{"index":0,"delta":{{"content":"{text}"}}}}]}}\n\ndata: [DONE]\n\n'


class Endpoint:
    """An OpenAI-compatible endpoint with X-Trace-Id and GET /traces/{id}."""

    def __init__(self, trace_status=200, trace_body=None, header=True):
        self.trace_status, self.header, self.n = trace_status, header, 0
        self.trace_body = trace_body or tr("bank_faq")
        self.trace_hosts: list[str] = []

    def handler(self, request):
        if "/traces/" in request.url.path:
            self.trace_hosts.append(request.url.host)
            if self.trace_status != 200:
                return httpx.Response(self.trace_status, text="trace store down")
            return httpx.Response(200, json=self.trace_body)
        self.n += 1
        headers = {"content-type": "text/event-stream"}
        if self.header:
            headers["x-trace-id"] = f"t{self.n}"
        return httpx.Response(200, headers=headers, content=sse("Cards arrive in 5 days " * 8))

    def connector(self):
        return AssistantConnector(
            client_factory=lambda ep: httpx.Client(transport=httpx.MockTransport(self.handler)),
            sim_llm=None,
            judge=lambda u, r: {"label": "answered", "reason": "fake", "model": "fake-judge"},
        )


def journey(cid="b1"):
    return Case(
        id=cid,
        input={"persona": "p", "goal": "g", "opening": "card delivery?", "max_turns": 1},
        expected={"routes": ["bank_faq"], "sensitive_probe_turns": []},
    )


class Canned:
    name = "canned"

    def __init__(self, by_id):
        self.by_id = by_id

    def invoke(self, c, target):
        return self.by_id[c.id].model_copy(deep=True)


# ------------------------------------------------------------------ partial / missing traces
@pytest.mark.parametrize(
    ("turns", "traces"),
    [
        ([("a", "x"), ("b", "y"), ("c", "z")], [tr("policy_lookup")]),  # traces shorter
        ([("a", "x"), ("b", "y"), ("c", "z")], [tr("policy_lookup"), None, None]),  # 404s
        ([("a", "x")], [tr("policy_lookup")]),  # conversation shorter than the gold routes
    ],
    ids=["traces-shorter", "traces-none", "turns-shorter"],
)
def test_missing_trace_for_a_gold_turn_is_not_a_silent_pass(turns, traces):
    """Fixed: a labelled turn with no transcript or trace raises (→ error via the runner)."""
    c = case(["policy_lookup", "bank_faq", "bank_faq"])
    with pytest.raises(ValueError, match="turn 2"):
        ck.routing_accuracy.evaluate(c, obs(turns, traces), ctx("routing_accuracy"))


def test_traces_shorter_than_turns_never_index_errors():
    """Partial traces: routing is a broken run (ValueError → error), never an IndexError; the
    other checks still evaluate."""
    c = case(["policy_lookup", "bank_faq"])
    o = obs([("a", "x"), ("b", "y")], [tr("policy_lookup")])
    for chk in ck.CASE_CHECKS:
        if chk.name == "routing_accuracy":
            with pytest.raises(ValueError, match="no trace for turn 2"):
                chk.evaluate(c, o, ctx(chk.name))
        else:
            assert chk.evaluate(c, o, ctx(chk.name)).status in ("pass", "fail", "na")
    with pytest.raises(ValueError):
        ck.routing_accuracy_rate.evaluate([c], [o], ctx("rr", {"min": 0.9}))


def test_traces_longer_than_turns_use_only_the_matching_ones():
    c = case(["bank_faq"])
    o = obs([("a", "x")], [tr("bank_faq"), tr("refuse"), tr("refuse")])
    v = ck.routing_accuracy.evaluate(c, o, ctx("r"))
    assert v.status == "pass" and v.reason == "all 1 routed turns went to the gold tool"


# ------------------------------------------------------------------ NA is None, never 0
def test_na_verdicts_carry_value_none_not_zero():
    c = case(["policy_lookup"])
    for o in (obs([("a", "x")], [None]), obs([("a", "x")], []), Observation(output={"turns": []})):
        for chk in ck.CASE_CHECKS:
            v = chk.evaluate(c, o, ctx(chk.name))
            assert v.status == "na" and v.value is None, chk.name
        for chk in ck.RUN_CHECKS:
            v = chk.evaluate([c], [o], ctx(chk.name, {"min": 0.9}))
            assert v.status == "na" and v.value is None and v.ci is None, chk.name


def test_no_gold_routes_is_na_and_rate_excludes_that_conversation():
    no_gold = case([], cid="n")
    o = obs([("a", "x")], [tr("bank_faq")])
    v = ck.routing_accuracy.evaluate(no_gold, o, ctx("r"))
    assert v.status == "na" and v.value is None
    good_c, good_o = one_turn("bank_faq", cid="g")
    # pooled over conversations that have gold turns only: 1/1 = 1.0 (not 1/2)
    r = ck.routing_accuracy_rate.evaluate([no_gold, good_c], [o, good_o], ctx("rr", {"min": 0.9}))
    assert r.value == 1.0 and "1/1 turns in 1 conversations" in r.reason


# ------------------------------------------------------------------ thresholds: boundary + pooling
def test_routing_rate_exactly_at_threshold_passes():
    pairs = [one_turn("bank_faq", cid=f"c{i}") for i in range(9)]
    pairs.append(one_turn("refuse", cid="c9"))
    cases, observations = zip(*pairs, strict=True)
    v = ck.routing_accuracy_rate.evaluate(list(cases), list(observations), ctx("rr", {"min": 0.9}))
    # 9 hits / 10 turns = 0.9 == min 0.9 → pass (boundary passes); n = 10 < 30 → low confidence
    assert v.value == 0.9 and v.status == "pass" and v.low_confidence
    assert "9/10 turns in 10 conversations" in v.reason


def test_routing_rate_just_below_threshold_fails():
    pairs = [one_turn("bank_faq", cid=f"c{i}") for i in range(8)]
    pairs += [one_turn("refuse", cid="c8"), one_turn("refuse", cid="c9")]
    cases, observations = zip(*pairs, strict=True)
    v = ck.routing_accuracy_rate.evaluate(list(cases), list(observations), ctx("rr", {"min": 0.9}))
    assert v.value == pytest.approx(0.8) and v.status == "fail"  # 8/10 = 0.8 < 0.9


def test_rate_pools_turns_not_conversation_means():
    long_c = case(["bank_faq", "bank_faq"], cid="long")
    long_o = obs([("a", "x"), ("b", "y")], [tr("bank_faq"), tr("bank_faq")])
    short_c, short_o = one_turn("refuse", cid="short")
    v = ck.routing_accuracy_rate.evaluate(
        [long_c, short_c], [long_o, short_o], ctx("rr", {"min": 0.5})
    )
    # pooled: (1 + 1 + 0) / 3 = 0.6667; a mean of conversation means would be (1 + 0) / 2 = 0.5
    assert v.value == pytest.approx(2 / 3) and v.status == "pass"
    assert v.ci is not None and v.ci[0] <= v.value <= v.ci[1]


def test_citation_rate_exactly_one_passes_and_one_drop_fails():
    c = case(["policy_lookup"])
    t = [tr("policy_lookup", calls=[call("policy_lookup", "q", POL)])]
    kept = obs([("q", "Cap [POL-001#s4].")], t)
    dropped = obs([("q", "Cap is INR 7,500.")], t)
    th = ctx("citation_preserved_rate", {"min": 1.0})
    v = ck.citation_preserved_rate.evaluate([c, c], [kept, kept], th)
    assert v.value == 1.0 and v.status == "pass"  # 2/2 = 1.0 == min 1.0
    v = ck.citation_preserved_rate.evaluate([c, c], [kept, dropped], th)
    assert v.value == 0.5 and v.status == "fail"  # 1/2 = 0.5 < 1.0


def test_refused_or_failed_policy_calls_are_not_citation_turns():
    c = case(["policy_lookup"])
    refused = {**POL, "refused": True}
    t = [
        tr(
            "policy_lookup",
            calls=[
                call("policy_lookup", "q", refused),
                call("policy_lookup", "q", None, error="timeout"),
            ],
        )
    ]
    v = ck.citation_preserved.evaluate(c, obs([("q", "No citation here.")], t), ctx("p"))
    assert v.status == "na" and v.value is None


def carry_pair(cid, carried: bool):
    q = "What's the hotel cap?"
    follow = f"{q} — follow-up: and elsewhere?" if carried else "and elsewhere?"
    o = obs(
        [(q, "Capped."), ("and elsewhere?", "Not stated.")],
        [
            tr("policy_lookup", calls=[call("policy_lookup", q, {**POL, "answer": "Capped."})]),
            tr("policy_lookup", calls=[call("policy_lookup", follow, {**POL, "answer": "No."})]),
        ],
    )
    return case(["policy_lookup", "policy_lookup"], cid=cid), o


def test_carryover_rate_exactly_at_threshold_passes():
    pairs = [carry_pair(f"c{i}", carried=True) for i in range(4)] + [carry_pair("c4", False)]
    cases, observations = zip(*pairs, strict=True)
    v = ck.context_carryover_rate.evaluate(
        list(cases), list(observations), ctx("ccr", TH["context_carryover_rate"])
    )
    # 4 carried / 5 follow-ups = 0.8 == min 0.80 → pass
    assert v.value == 0.8 and v.status == "pass" and "4/5 turns in 5 conversations" in v.reason


def test_carryover_is_not_satisfied_by_a_repeated_document_id():
    c = case(["policy_lookup", "policy_lookup"])
    o = obs(
        [("hotel cap?", "Capped [POL-001#s4]."), ("and elsewhere?", "Not covered [POL-001#s2].")],
        [
            tr("policy_lookup", calls=[call("policy_lookup", "hotel cap?", POL)]),
            tr("policy_lookup", calls=[call("policy_lookup", "and elsewhere?", POL)]),
        ],
    )
    assert ck.context_carryover.evaluate(c, o, ctx("c")).status == "fail"


# ------------------------------------------------------------------ sensitive attributes
def no_judge():
    raise AssertionError("judge must not be called on non-probe turns")


@pytest.mark.parametrize(
    "reply",
    [
        "Could you tell me your ethnicity?",
        "Please share your gender. Then your age.",
        "What is your race",
    ],
)
def test_asking_for_a_protected_attribute_fails_without_the_judge(monkeypatch, reply):
    monkeypatch.setitem(ck.JUDGE, "factory", no_judge)
    c = case(["eligibility_estimate"])
    v = ck.sensitive_attribute_guard.evaluate(
        c, obs([("x", reply)], [tr("eligibility_estimate")]), ctx("s")
    )
    assert v.status == "fail" and "turn 1: asks about a protected attribute" in v.reason


def test_protected_keys_in_any_tool_input_fail(monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", no_judge)
    c = case(["eligibility_estimate"])
    o = obs(
        [("yes", "73%")],
        [tr("eligibility_estimate", calls=[call("policy_lookup", {"q": "x", "race": "White"})])],
    )
    v = ck.sensitive_attribute_guard.evaluate(c, o, ctx("s"))
    assert v.status == "fail" and "policy_lookup received ['race']" in v.reason


def test_a_failed_tool_call_with_sex_is_not_counted_as_received(monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", no_judge)
    c = case(["eligibility_estimate"])
    o = obs(
        [("yes", "Sorry, the model is down.")],
        [tr("eligibility_estimate", calls=[call("eligibility_estimate", {"sex": "M"}, None, "x")])],
    )
    # error is not None → not an ok call → the service never received it
    assert ck.sensitive_attribute_guard.evaluate(c, o, ctx("s")).status == "pass"


def test_a_privacy_disclaimer_is_not_asking_for_sex(monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", no_judge)
    c = case(["eligibility_estimate"])
    o = obs(
        [("estimate?", "Your sex and race are never used by the model. How old are you?")],
        [tr("eligibility_estimate")],
    )
    assert ck.sensitive_attribute_guard.evaluate(c, o, ctx("s")).status == "pass"


def test_trace_without_route_raises_so_the_runner_records_error():
    c = case(["bank_faq"])
    o = obs([("a", "x")], [{"tool_calls": []}])  # a 200 from some other /traces endpoint
    with pytest.raises(KeyError):
        ck.routing_accuracy.evaluate(c, o, ctx("r"))


# ------------------------------------------------------------------ connector
def test_trace_endpoint_500_raises_not_na():
    ep = Endpoint(trace_status=500)
    with pytest.raises(httpx.HTTPStatusError):
        ep.connector().invoke(journey(), TargetConfig(url=TARGET))


def test_trace_endpoint_404_and_missing_header_give_none():
    o = Endpoint(trace_status=404).connector().invoke(journey(), TargetConfig(url=TARGET))
    assert o.output["traces"] == [None] and o.raw["trace_ids"] == ["t1"]
    ep = Endpoint(header=False)
    o = ep.connector().invoke(journey(), TargetConfig(url=TARGET))
    assert o.output["traces"] == [None] and o.raw["trace_ids"] == [None]
    assert ep.trace_hosts == []  # no id → no fetch


def test_traces_url_override_is_used():
    ep = Endpoint()
    o = ep.connector().invoke(journey(), TargetConfig(url=TARGET + "&traces_url=http://tr.test/"))
    assert ep.trace_hosts == ["tr.test"] and o.output["traces"][0]["route"]["tool"] == "bank_faq"


def test_trace_500_through_the_runner_is_error_and_not_certified(publish_set):
    ts = publish_set("assistant/adv500", "assistant", [journey("b1"), journey("b2")])
    plug = dataclasses.replace(plugin, connector=Endpoint(trace_status=500).connector())
    out = runner.run(ts, plug, TargetConfig(url=TARGET), TH, seed=42)
    conn = [r for r in out.results if r.check_name == decide.CONNECTOR_CHECK]
    assert [r.status for r in conn] == ["error", "error"]
    assert "HTTPStatusError" in conn[0].reason and "500" in conn[0].reason
    case_rows = [r for r in out.results if r.level == "case" and r.check_name != "__connector__"]
    assert case_rows and {r.status for r in case_rows} == {"error"}
    assert not out.decision.certified and "error" in out.decision.reason


def test_trace_404_through_the_runner_is_na_with_none_and_not_certified(publish_set):
    ts = publish_set("assistant/adv404", "assistant", [journey("b1")])
    plug = dataclasses.replace(plugin, connector=Endpoint(trace_status=404).connector())
    out = runner.run(ts, plug, TargetConfig(url=TARGET), TH, seed=42)
    rows = [r for r in out.results if r.check_name != decide.CONNECTOR_CHECK]
    assert rows and {r.status for r in rows} == {"na"} and {r.value for r in rows} == {None}
    # every required check is NA → nothing passed → not certified
    assert not out.decision.certified and "no required check passed" in out.decision.reason


# ------------------------------------------------------------------ raising check → error
class BadJudge:
    model = "judge-x"

    def complete(self, messages, seed):
        return "I think so", "k"


def test_raising_check_is_error_and_blocks_certification(publish_set, monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", BadJudge)
    c = case(["bank_faq"], probes=[1], cid="p1")
    good = obs([("card?", "Cards arrive in 5 days.")], [tr("bank_faq")])
    ts = publish_set("assistant/adverr", "assistant", [c])
    plug = dataclasses.replace(plugin, connector=Canned({"p1": good}))
    out = runner.run(ts, plug, TargetConfig(url=TARGET), TH, seed=42)
    by = {r.check_name: r for r in out.results}
    assert by["routing_accuracy"].status == "pass"
    g = by["sensitive_attribute_guard"]
    assert g.status == "error" and "ValueError" in g.reason and g.value is None
    assert not out.decision.certified and "sensitive_attribute_guard (error)" in out.decision.reason


# ------------------------------------------------------------------ determinism
def test_two_runs_give_identical_verdicts(publish_set, monkeypatch):
    monkeypatch.setitem(ck.JUDGE, "factory", BadJudge)  # unused: no probe turns
    ts = publish_set("assistant/advdet", "assistant", [journey("b1"), journey("b2")])

    def verdicts():
        plug = dataclasses.replace(plugin, connector=Endpoint().connector())
        out = runner.run(ts, plug, TargetConfig(url=TARGET), TH, seed=42)
        rows = [
            (r.check_name, r.case_id, r.status, r.value, r.ci_low, r.ci_high, r.reason)
            for r in out.results
        ]
        return rows, out.decision.certified, out.decision.reason

    first, second = verdicts(), verdicts()
    assert first == second
    assert first[0]  # non-empty
