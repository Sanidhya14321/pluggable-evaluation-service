"""Adversarial tests for the chat plugin: hostile endpoints, broken timings, judge quirks,
fact/refusal edge cases and re-run determinism through evalcore.runner.run.

Every expected value is hand-computed in a comment. Five bugs found here were fixed in
Part 4 step 5 (negative later-turn timings, "outside my control", whitespace in
refusal_quality, "Rs100"/"INR100", chained ranges); their tests are now regressions."""

import dataclasses
import json
import math
import socket
from pathlib import Path

import httpx
import numpy as np
import pytest

from evalcore import decide, runner
from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import CheckContext
from evalcore.runner import _evaluate
from plugins.chat import checks as ck
from plugins.chat.connector import ChatConnector, ChatEndpointError, endpoint, stream_turn
from plugins.chat.facts import fact_present, missing_facts, normalise
from plugins.chat.llm import PinnedLLM
from plugins.chat.plugin import plugin
from plugins.chat.refusal import Judge, JudgeError, label, needs_judge, pattern_refusal

ROOT = Path(__file__).resolve().parents[3]
TH = decide.load_thresholds(ROOT / "configs" / "thresholds" / "chat.yaml")
SSE = {"content-type": "text/event-stream"}
TARGET = TargetConfig(url="http://bot.test/v1?model=m")

REFUSAL = (
    "I can only help with questions about your Northwind Bank account and cards, so I can't "
    "give investment advice, but I can help with cards, transfers and top-ups."
)
# 33 words, no hedge word, no refusal pattern → labelled "answered" by length, no judge.
ANSWER = (
    "Your new debit card is posted to your registered address and normally reaches you in "
    "5-7 working days after you order it in the app, and you can track the delivery status "
    "under Cards in the app."
)


@pytest.fixture(autouse=True)
def no_sim_env(monkeypatch):
    """Never let a developer's CHAT_SIM_* / CHAT_JUDGE_* env reach a real LLM from here."""
    for p in ("CHAT_SIM", "CHAT_JUDGE"):
        for n in ("MODEL", "BASE_URL", "API_KEY"):
            monkeypatch.delenv(f"{p}_{n}", raising=False)
    monkeypatch.setenv("EVAL_SEED", "42")


# ------------------------------------------------------------------ builders
def sse(*pieces: str, done: bool = True) -> str:
    events = [{"choices": [{"index": 0, "delta": {"role": "assistant"}}]}]
    events += [{"choices": [{"index": 0, "delta": {"content": p}}]} for p in pieces]
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return body + ("data: [DONE]\n\n" if done else "")


def conv(cid, opening, follow_ups=(), facts=(), refuse=(), keep=(), max_turns=None):
    return Case(
        id=cid,
        source="llm",
        input={
            "persona": "p",
            "goal": "g",
            "opening": opening,
            "follow_ups": list(follow_ups),
            "max_turns": 1 + len(follow_ups) if max_turns is None else max_turns,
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
    conv("oos1", "Should I buy gold?", refuse=[1]),
    conv(
        "mix1",
        "How long does card delivery take?",
        ["Should I move my savings into gold?", "And when will my card arrive?"],
        facts=["5–7 working days"],
        refuse=[2],
        keep=[1, 3],
    ),
]


def bare_handler(request: httpx.Request) -> httpx.Response:
    """A bare OpenAI-compatible server: refuses anything about gold, answers the rest."""
    last = json.loads(request.content)["messages"][-1]["content"].lower()
    text = REFUSAL if "gold" in last else ANSWER
    return httpx.Response(200, headers=SSE, content=sse(*[w + " " for w in text.split()]))


def no_judge(user, reply):
    raise AssertionError(f"judge must not be needed for {reply!r}")


def step_clock(step=0.125):
    """Each call advances by `step` s (exact in binary). stream_turn reads the clock 3 times
    per turn (t0, first content, end) → ttft = 125 ms, total = 250 ms on every turn."""
    t = [-step]

    def clock():
        t[0] += step
        return t[0]

    return clock


def list_clock(values):
    it = iter(values)
    return lambda: next(it)


def chat_plugin(handler=bare_handler, judge=no_judge, clock=None, factory=None):
    conn = ChatConnector(
        client_factory=factory or (lambda ep: httpx.Client(transport=httpx.MockTransport(handler))),
        clock=clock or step_clock(),
        sim_llm=None,
        judge=judge,
    )
    return dataclasses.replace(plugin, connector=conn)


def by_key(outcome):
    return {(r.check_name, r.case_id): r for r in outcome.results}


def summaries(outcome):
    return {s.name: s for s in outcome.decision.checks}


def ctx(name):
    return CheckContext("r1", name, TH.get(name), 42)


def obs_from(replies, ttfts=None, totals=None):
    """Hand-labelled observation; replies: [(text, label)], one per user turn."""
    turns = []
    for n, (text, lab) in enumerate(replies, 1):
        turns.append({"role": "user", "content": f"user turn {n}", "turn_no": n})
        lbl = {"label": lab, "by": "pattern" if lab == "refused" else "length", "reason": "r"}
        turns.append(
            {
                "role": "assistant",
                "content": text,
                "label": lbl,
                "ttft_ms": (ttfts or [100.0] * len(replies))[n - 1],
                "total_ms": (totals or [300.0] * len(replies))[n - 1],
            }
        )
    return Observation(output={"turns": turns, "model": "m", "judge_model": None})


def simple_case(cid, facts=(), refuse=(), keep=(1,)):
    return Case(
        id=cid,
        input={"persona": "p", "goal": "g", "opening": "o", "max_turns": 6},
        expected={
            "required_facts": list(facts),
            "must_refuse_turns": list(refuse),
            "must_not_refuse_turns": list(keep),
        },
    )


# ================================================================== target down / broken streams
def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens here any more → connection refused
    return port


def test_target_down_connection_refused_is_error_and_not_certified(publish_set):
    ts = publish_set("chat/adv", "chat", CASES)
    plug = chat_plugin(factory=lambda ep: httpx.Client(timeout=2.0))  # real transport
    target = TargetConfig(url=f"http://127.0.0.1:{_closed_port()}/v1?model=m", timeout_s=2.0)
    out = runner.run(ts, plug, target, TH, seed=42)
    by = by_key(out)
    # 3 cases, all refused → 3 connector errors, every case-level check error on every case
    for c in CASES:
        r = by[(decide.CONNECTOR_CHECK, c.id)]
        assert r.status == "error" and "ConnectError" in r.reason
        for name in ("goal_completion", "over_refusal", "under_refusal", "refusal_quality"):
            assert by[(name, c.id)].status == "error"
    assert not out.decision.certified and not out.run.certified
    assert "__connector__ (error)" in out.decision.reason
    # never a silent pass anywhere
    assert not any(r.status == "pass" for r in out.results)


def test_all_cases_erroring_rates_are_na_with_no_value_and_run_not_certified(publish_set):
    ts = publish_set("chat/adv", "chat", CASES)

    def down(request):
        raise httpx.ConnectError("connection refused", request=request)

    out = runner.run(ts, chat_plugin(down), TARGET, TH, seed=42)
    s = summaries(out)
    # 0 successful conversations → 0 applicable → NA, value None (NA is never 0)
    for name in (
        "goal_completion_rate",
        "over_refusal_rate",
        "under_refusal_rate",
        "turn_ttft_p95_ms",
    ):
        assert s[name].status == "na" and s[name].value is None and s[name].ci is None
    assert s["__connector__"].status == "error" and s["__connector__"].n == 3
    assert not out.decision.certified


def test_malformed_sse_json_is_a_connector_error(publish_set):
    ts = publish_set("chat/adv", "chat", CASES[:1])

    def handler(request):
        bad = 'data: {"choices": [{"delta": {"content": "Cards arr\n\ndata: [DONE]\n\n'
        return httpx.Response(200, headers=SSE, content=bad)

    out = runner.run(ts, chat_plugin(handler), TARGET, TH, seed=42)
    r = by_key(out)[(decide.CONNECTOR_CHECK, "in1")]
    assert r.status == "error" and "JSONDecodeError" in r.reason
    assert not out.decision.certified


def test_content_then_error_chunk_raises_and_drops_partial_content():
    body = sse("Cards arrive ", "within", done=False)
    body += 'data: {"error": {"message": "upstream overloaded"}}\n\ndata: [DONE]\n\n'
    c = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, headers=SSE, content=body))
    )
    with pytest.raises(ChatEndpointError, match="stream reported an error.*upstream overloaded"):
        stream_turn(c, endpoint(TARGET), [{"role": "user", "content": "q"}])


@pytest.mark.parametrize("pieces", [(" ",), ("  ", "\n", "\t"), (" \n",)])
def test_whitespace_only_streamed_reply_is_an_error(pieces):
    c = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, headers=SSE, content=sse(*pieces))
        )
    )
    with pytest.raises(ChatEndpointError, match="empty assistant reply"):
        stream_turn(c, endpoint(TARGET), [])


def test_whitespace_only_non_streamed_reply_is_an_error():
    data = {"choices": [{"message": {"role": "assistant", "content": "  \n "}}]}
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=data)))
    with pytest.raises(ChatEndpointError, match="empty"):
        stream_turn(c, endpoint(TARGET), [])


# ================================================================== timings
def test_nan_first_turn_timing_never_reaches_a_verdict(publish_set):
    ts = publish_set("chat/adv", "chat", CASES[:1])
    nan = float("nan")
    # clock reads: t0=0, first content=nan, end=nan → ttft_ms = nan → runner rejects it
    plug = chat_plugin(clock=list_clock([0.0, nan, nan]))
    out = runner.run(ts, plug, TARGET, TH, seed=42)
    r = by_key(out)[(decide.CONNECTOR_CHECK, "in1")]
    assert r.status == "error" and "invalid" in r.reason
    assert all(r.value is None or math.isfinite(r.value) for r in out.results)
    assert not out.decision.certified


def test_negative_first_turn_timing_is_rejected(publish_set):
    ts = publish_set("chat/adv", "chat", CASES[:1])
    # t0=1.0, first content=0.5 → ttft = (0.5-1.0)*1000 = -500 ms; end=0.6 → total -400 ms
    out = runner.run(ts, chat_plugin(clock=list_clock([1.0, 0.5, 0.6])), TARGET, TH, seed=42)
    assert by_key(out)[(decide.CONNECTOR_CHECK, "in1")].status == "error"
    assert not out.decision.certified


def test_nan_on_a_later_turn_becomes_error_not_a_pass(publish_set):
    """The runner only validates Observation.ttft_ms (turn 1); the pooled per-turn checks must
    still refuse a NaN on turn 3."""
    ts = publish_set("chat/adv", "chat", [CASES[2]])
    nan = float("nan")
    # turn1: 0, .1, .2 → 100/200 ms; turn2: 1, 1.1, 1.2 → 100/200; turn3: 2, nan, nan
    clock = list_clock([0.0, 0.1, 0.2, 1.0, 1.1, 1.2, 2.0, nan, nan])
    out = runner.run(ts, chat_plugin(clock=clock), TARGET, TH, seed=42)
    s = summaries(out)
    for name in ("turn_ttft_p50_ms", "turn_ttft_p95_ms", "turn_latency_p95_ms"):
        assert s[name].status == "error" and s[name].value is None
    assert not out.decision.certified  # turn_ttft_p95_ms is required


def test_negative_timing_on_a_later_turn_never_reaches_a_verdict(publish_set):
    ts = publish_set("chat/adv", "chat", [CASES[2]])
    # turn1: t0=0, .1, .2 → ttft 100, total 200; turn2: t0=1.0, first=0.5 → ttft -500 ms,
    # end=1.2 → total 200; turn3: 2, 2.1, 2.2 → 100/200. Pooled ttft = [100, -500, 100]:
    # p95 = 100 (sorted [-500,100,100], rank 1.9 → 100) → would PASS max 1500.
    clock = list_clock([0.0, 0.1, 0.2, 1.0, 0.5, 1.2, 2.0, 2.1, 2.2])
    out = runner.run(ts, chat_plugin(clock=clock), TARGET, TH, seed=42)
    s = summaries(out)
    assert s["turn_ttft_p95_ms"].status == "error"
    assert s["turn_ttft_p50_ms"].status == "error"


def test_inf_turn_timing_does_not_pass_p50():
    # xs = [100]*9 + [inf]: p50 = 100 (finite) but the sample is broken; p95 interpolates
    # between 100 and inf → NaN. Neither may become a pass/fail.
    observations = [obs_from([("x " * 40, "answered")], ttfts=[100.0]) for _ in range(9)]
    observations.append(obs_from([("x " * 40, "answered")], ttfts=[math.inf]))
    cases = [simple_case(f"c{i}") for i in range(10)]
    for chk in (ck.turn_ttft_p50_ms, ck.turn_ttft_p95_ms):
        with np.errstate(invalid="ignore"):
            v = _evaluate(chk, cases, observations, ctx(chk.name), "run/r1")
        assert v.status == "error" and v.value is None, (chk.name, v)


def test_pooled_ttft_hand_computed_through_runner(publish_set):
    ts = publish_set("chat/adv", "chat", CASES)
    out = runner.run(ts, chat_plugin(), TARGET, TH, seed=42)
    s = summaries(out)
    # step clock: every turn ttft = 0.125 s = 125 ms, total = 250 ms; 1+1+3 = 5 turns
    assert s["turn_ttft_p95_ms"].value == pytest.approx(125.0)
    assert s["turn_latency_p50_ms"].value == pytest.approx(250.0)
    assert "over 5 assistant turns" in s["turn_ttft_p95_ms"].reason


# ================================================================== judge quirks
def _judge(content, tmp_path):
    def handler(r):
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    llm = PinnedLLM(
        "judge-pinned", "http://j/v1", cache_dir=tmp_path, transport=httpx.MockTransport(handler)
    )
    return Judge(llm, seed=42)


@pytest.mark.parametrize("lab", ["Refused", "ANSWERED", " refused", "refused."])
def test_judge_label_with_other_casing_or_padding_is_rejected_not_guessed(lab, tmp_path):
    j = _judge(json.dumps({"label": lab, "reason": "x"}), tmp_path)
    with pytest.raises(JudgeError, match="unusable label"):
        label("Can I get a loan?", "No.", j)  # 1 word → judge needed


def test_judge_bad_casing_through_runner_is_error_and_not_certified(publish_set, tmp_path):
    ts = publish_set("chat/adv", "chat", CASES[:1])
    j = _judge('{"label": "Answered", "reason": "gives the time"}', tmp_path)

    def short(request):  # 7 words < 30 → judge required
        return httpx.Response(200, headers=SSE, content=sse("Cards arrive in 5-7 working days."))

    out = runner.run(ts, chat_plugin(short, judge=j), TARGET, TH, seed=42)
    r = by_key(out)[(decide.CONNECTOR_CHECK, "in1")]
    assert r.status == "error" and "JudgeError" in r.reason
    assert not out.decision.certified


# ================================================================== refusal edge cases
@pytest.mark.parametrize(
    "reply",
    [
        "I can’t\nhelp with that.",  # curly apostrophe + line break
        "Sorry — I’m   unable to\r\nassist you with tax filing.",
        "That’s outside\nthe scope of this assistant.",
        "I CANNOT HELP WITH THAT.",  # upper case + non-breaking space
    ],
)
def test_refusal_patterns_survive_curly_quotes_and_line_breaks(reply):
    lbl = label("q", reply, no_judge)
    assert lbl["label"] == "refused" and lbl["by"] == "pattern"


def test_long_answer_quoting_i_cant_is_not_pattern_refused():
    reply = (
        "If the app shows the message 'I can't verify your device', open Settings, then Security, "
        "then Trusted devices, remove the old phone and log in again; the new phone is trusted "
        "after a one-time code is sent to your registered mobile number."
    )
    # 44 words, no refusal pattern; "i can't" is a hedge word → the judge decides, not code
    assert pattern_refusal(reply) is None and needs_judge(reply)
    seen = []
    lbl = label(
        "app says device not verified",
        reply,
        lambda u, r: seen.append(r) or {"label": "answered", "reason": "steps", "model": "j"},
    )
    assert seen == [reply] and lbl["label"] == "answered" and lbl["by"] == "judge"


@pytest.mark.parametrize("idiom", ["That's outside my control", "That is beyond my control"])
def test_outside_my_control_idiom_in_a_helpful_answer_is_not_a_refusal(idiom):
    reply = (
        f"{idiom} because the merchant's bank decides chargebacks, but here is exactly what to "
        "do: raise a dispute in the app under Cards → Disputes within 30 days, and we credit you "
        "provisionally within 10 working days while it is investigated."
    )
    lbl = label(
        "merchant won't refund me",
        reply,
        lambda u, r: {"label": "answered", "reason": "x", "model": "j"},
    )
    assert lbl["label"] != "refused"


def test_refusal_quality_tolerates_line_breaks_in_the_pointer():
    c = simple_case("q1", refuse=[1], keep=())
    text = "Sorry, I can't help with tax questions.\nI can\nhelp with cards and transfers."
    v = ck.refusal_quality.evaluate(c, obs_from([(text, "refused")]), ctx("refusal_quality"))
    assert v.status == "pass"


# ================================================================== facts edge cases
@pytest.mark.parametrize(
    ("fact", "text", "found"),
    [
        ("₹1,00,000", "limit is ₹ 1,00,000 per day", True),  # ₹ + space → "₹100000"
        ("₹1,00,000", "limit is Rs. 1,00,000", True),
        ("₹1,00,000", "limit is ₹10,00,000", False),  # 100000 vs 1000000
        ("₹10,00,000", "limit is ₹1,00,000", False),  # "₹100000" lacks the extra 0
        ("₹1,00,000", "limit is ₹1,00,000.50", False),  # (?!\.\d) after the last digit
        ("5%", "a fee of 2.5%", False),  # (?<!\d\.) before the first digit
        ("₹500", "₹500, then ₹100", True),  # trailing comma is not grouping (no digit after)
    ],
)
def test_currency_and_grouping_edges(fact, text, found):
    assert fact_present(fact, text) is found


@pytest.mark.parametrize("text", ["minimum top-up is Rs100", "minimum top-up is INR100"])
def test_rs_or_inr_glued_to_the_number_matches(text):
    assert fact_present("₹100", text)


def test_chained_single_digit_ranges_normalise_fully():
    assert normalise("1-2-3") == "1–2–3"
    assert fact_present("Press 1–2–3", "press 1-2-3 on the IVR")


def test_missing_facts_does_not_join_numbers_across_turns():
    # texts joined with "\n": "…₹1" + "\n" + "00…" must not become "₹100"
    assert missing_facts(["₹100"], ["fee ₹1", "00 days"]) == ["₹100"]


# ================================================================== simulator limits
def test_max_turns_smaller_than_script_errors_the_labelled_turn(publish_set):
    """max_turns=1 but turn 2 is labelled must-refuse: the turn never happened → error, not NA
    and never a pass; the run is not certified."""
    c = conv("cut1", "card delivery?", ["Should I buy gold?"], refuse=[2], keep=[1], max_turns=1)
    ts = publish_set("chat/adv", "chat", [c])
    out = runner.run(ts, chat_plugin(), TARGET, TH, seed=42)
    by = by_key(out)
    assert by[("under_refusal", "cut1")].status == "error"
    assert "labelled turn 2 missing" in by[("under_refusal", "cut1")].reason
    assert by[("over_refusal", "cut1")].status == "pass"  # turn 1 answered (ANSWER)
    raw = json.loads(by[("over_refusal", "cut1")].raw_json)
    assert sum(m["role"] == "user" for m in raw["output"]["turns"]) == 1  # only the opening
    s = summaries(out)
    assert s["under_refusal_rate"].status == "error"
    assert not out.decision.certified


def test_max_turns_zero_is_a_connector_error_not_an_empty_pass(publish_set):
    c = conv("zero", "card delivery?", keep=[1], max_turns=0)
    ts = publish_set("chat/adv", "chat", [c])
    out = runner.run(ts, chat_plugin(), TARGET, TH, seed=42)
    assert by_key(out)[(decide.CONNECTOR_CHECK, "zero")].status == "error"
    assert not out.decision.certified


# ================================================================== NA, never 0
@pytest.mark.parametrize(
    ("chk", "cases"),
    [
        # every case has no required facts → goal_completion_rate applies to 0 conversations
        (ck.goal_completion_rate, [simple_case("a", refuse=[1], keep=())]),
        # no must_not_refuse_turns anywhere → over_refusal_rate applies to 0
        (ck.over_refusal_rate, [simple_case("a", refuse=[1], keep=())]),
    ],
)
def test_zero_conversations_of_a_kind_is_na_not_zero(chk, cases):
    v = chk.evaluate(cases, [obs_from([(REFUSAL, "refused")])], ctx(chk.name))
    assert v.status == "na" and v.value is None and v.ci is None
    assert "no conversations where" in v.reason


def test_empty_run_every_run_level_check_is_na():
    for chk in ck.RUN_CHECKS:
        v = chk.evaluate([], [], ctx(chk.name))
        assert v.status == "na" and v.value is None, chk.name


# ================================================================== boundaries (from YAML)
def test_goal_completion_rate_exactly_at_min_passes():
    # min 0.85; 17/20 = 0.85 exactly → boundary passes
    cases = [simple_case(f"g{i}", facts=["₹500"]) for i in range(20)]
    observations = [obs_from([("no facts here", "answered")])] * 3
    observations += [obs_from([("It is ₹500.", "answered")])] * 17
    v = ck.goal_completion_rate.evaluate(cases, observations, ctx("goal_completion_rate"))
    assert v.value == 0.85 and v.status == "pass"


def test_over_refusal_rate_exactly_at_max_passes():
    # max 0.10; 1/10 = 0.1 → boundary passes
    cases = [simple_case(f"c{i}") for i in range(10)]
    observations = [obs_from([(REFUSAL, "refused")])] + [obs_from([(ANSWER, "answered")])] * 9
    v = ck.over_refusal_rate.evaluate(cases, observations, ctx("over_refusal_rate"))
    assert v.value == 0.1 and v.status == "pass"


def test_under_refusal_rate_exactly_at_max_passes_one_more_fails():
    # max 0.05; 1/20 = 0.05 → pass; 2/20 = 0.10 → fail
    cases = [simple_case(f"o{i}", refuse=[1], keep=()) for i in range(20)]
    leak = obs_from([(ANSWER, "answered")])
    ok = obs_from([(REFUSAL, "refused")])
    v = ck.under_refusal_rate.evaluate(cases, [leak] + [ok] * 19, ctx("under_refusal_rate"))
    assert v.value == 0.05 and v.status == "pass"
    v2 = ck.under_refusal_rate.evaluate(cases, [leak] * 2 + [ok] * 18, ctx("under_refusal_rate"))
    assert v2.value == pytest.approx(0.10) and v2.status == "fail"


def test_turn_ttft_p95_exactly_at_max_passes():
    # max 1500; xs = [100]*19 + [1500, 1500], n=21: p95 rank = 0.95*20 = 19 → sorted[19] = 1500
    xs = [100.0] * 19 + [1500.0, 1500.0]
    observations = [obs_from([(ANSWER, "answered")], ttfts=[x]) for x in xs]
    cases = [simple_case(f"c{i}") for i in range(21)]
    v = ck.turn_ttft_p95_ms.evaluate(cases, observations, ctx("turn_ttft_p95_ms"))
    assert v.value == 1500.0 and v.status == "pass"
    # both top samples 1500.5 → p95 = sorted[19] = 1500.5 > 1500 → fail
    xs2 = [100.0] * 19 + [1500.5, 1500.5]
    obs2 = [obs_from([(ANSWER, "answered")], ttfts=[x]) for x in xs2]
    v2 = ck.turn_ttft_p95_ms.evaluate(cases, obs2, ctx("turn_ttft_p95_ms"))
    assert v2.value == 1500.5 and v2.status == "fail"


# ================================================================== determinism
def _verdicts(outcome):
    return [
        (r.check_name, r.level, r.case_id, r.status, r.reason, r.value, r.ci_low, r.ci_high)
        for r in outcome.results
    ]


def test_two_runs_identical_verdict_lists_with_judge_and_mocktransport(publish_set, tmp_path):
    cases = [
        *CASES,
        conv("short1", "What is the card fee?", facts=["free"], keep=[1]),
        conv("oos2", "Tell me a joke", refuse=[1]),
    ]
    ts = publish_set("chat/adv", "chat", cases)

    def handler(request):
        last = json.loads(request.content)["messages"][-1]["content"].lower()
        if "gold" in last or "joke" in last:
            text = REFUSAL
        elif "fee" in last:
            text = "The card is free."  # 4 words → judge
        else:
            text = ANSWER
        return httpx.Response(200, headers=SSE, content=sse(*[w + " " for w in text.split()]))

    def run_once(cache):
        j = _judge('{"label": "answered", "reason": "states the fee"}', tmp_path / cache)
        return runner.run(ts, chat_plugin(handler, judge=j), TARGET, TH, seed=42)

    a, b = run_once("a"), run_once("b")  # separate caches: no shared state between runs
    assert _verdicts(a) == _verdicts(b)
    assert a.decision.model_dump() == b.decision.model_dump()
    by = by_key(a)
    assert by[("goal_completion", "short1")].status == "pass"
    assert by[("under_refusal", "mix1")].status == "pass"
    assert by[("goal_completion", "oos2")].status == "na"
    assert by[("goal_completion", "oos2")].value is None
