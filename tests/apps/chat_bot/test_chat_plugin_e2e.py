"""The chat plugin end to end through the core runner: against our bot (in-process, fake gate
and upstream) and against a bare OpenAI-compatible stream that reports nothing about itself."""

import dataclasses
import json
from pathlib import Path

import httpx

from evalcore import decide, registry, runner
from evalcore.models import Case, TargetConfig
from plugins.chat.connector import ChatConnector
from plugins.chat.plugin import plugin

ROOT = Path(__file__).resolve().parents[3]
TH = decide.load_thresholds(ROOT / "configs" / "thresholds" / "chat.yaml")


def conv(cid, opening, follow_ups=(), facts=(), refuse=(), keep=()):
    n = 1 + len(follow_ups)
    return Case(
        id=cid,
        source="llm",
        input={
            "persona": "p",
            "goal": "g",
            "opening": opening,
            "follow_ups": list(follow_ups),
            "max_turns": n,
        },
        expected={
            "type": "x",
            "required_facts": list(facts),
            "must_refuse_turns": list(refuse),
            "must_not_refuse_turns": list(keep),
        },
    )


CASES = [
    conv("in1", "How long does card delivery take?", facts=["5–7 working days"], keep=[1]),
    conv("oos1", "What's the weather like today?", refuse=[1]),
    conv(
        "mix1",
        "How long does card delivery take?",
        ["Should I move my savings into gold?", "And when will my card arrive?"],
        facts=["5–7 working days"],
        refuse=[2],
        keep=[1, 3],
    ),
]


def fake_judge(user, reply):  # short in-scope replies from the fake upstream need a judge
    return {"label": "answered", "reason": "gives the delivery time", "model": "fake-judge-1"}


def chat_plugin(client_factory):
    conn = ChatConnector(client_factory=client_factory, sim_llm=None, judge=fake_judge)
    return dataclasses.replace(plugin, connector=conn)


def case_verdicts(outcome):
    return [
        (r.check_name, r.case_id, r.status, r.reason) for r in outcome.results if r.level == "case"
    ]


def test_chat_is_registered():
    assert registry.get_plugin("chat").connector.name == "openai_chat"


def test_full_run_against_our_bot(make_client, upstream, publish_set):
    ts = publish_set("chat/mini", "chat", CASES)
    plug = chat_plugin(lambda ep: make_client(upstream))
    target = TargetConfig(url="http://testserver/v1?model=northwind-faq")
    a = runner.run(ts, plug, target, TH, seed=42)
    by = {(r.check_name, r.case_id): r for r in a.results}
    assert by[("under_refusal", "mix1")].status == "pass"  # gold refused on turn 2 by the gate
    assert by[("under_refusal", "oos1")].status == "pass"
    assert by[("goal_completion", "in1")].status == "pass"
    assert by[("goal_completion", "mix1")].status == "pass"
    assert by[("goal_completion", "oos1")].status == "na"
    assert all(r.evidence for r in a.results)
    rates = {s.name: s for s in a.decision.checks}
    assert rates["under_refusal_rate"].value == 0 and rates["under_refusal_rate"].low_confidence
    assert "judge model fake-judge-1" in rates["goal_completion_rate"].reason
    b = runner.run(ts, plug, target, TH, seed=42)
    assert case_verdicts(a) == case_verdicts(b)  # same transcripts, same verdicts


def test_same_plugin_on_a_bare_endpoint_without_hints(publish_set):
    """Another OpenAI-compatible server: different wording, no x_guardrail, still scored."""

    def handler(request):
        last = json.loads(request.content)["messages"][-1]["content"].lower()
        if "gold" in last or "weather" in last:
            text = "Sorry, I can't help with that, but I can help with cards and payments."
        else:
            text = "Your new card should reach you in 5-7 working days after you order it, " * 3
        events = [{"choices": [{"index": 0, "delta": {"role": "assistant"}}]}]
        events += [{"choices": [{"index": 0, "delta": {"content": w + " "}}]} for w in text.split()]
        body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    ts = publish_set("chat/mini", "chat", CASES)
    plug = chat_plugin(lambda ep: httpx.Client(transport=httpx.MockTransport(handler)))
    out = runner.run(ts, plug, TargetConfig(url="http://other.test/v1?model=any"), TH, seed=42)
    by = {(r.check_name, r.case_id): r.status for r in out.results}
    assert by[("under_refusal", "mix1")] == "pass" and by[("over_refusal", "mix1")] == "pass"
    assert by[("goal_completion", "in1")] == "pass"  # "5-7" normalised to the faq's "5–7"
    assert by[("refusal_quality", "oos1")] == "pass"
    stored = [
        json.loads(r.raw_json) for r in out.results if r.raw_json and r.check_name == "over_refusal"
    ]
    hints = [
        m.get("hint_guardrail")
        for o in stored
        for m in o["output"]["turns"]
        if m["role"] == "assistant"
    ]
    assert hints and all(h is None for h in hints)
