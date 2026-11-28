"""Adversarial tests for plugins/rag: metric edge cases, NA/refusal interplay, threshold
boundaries, connector failure modes, determinism. Every expected value is hand-computed in a
comment. Failing tests here are findings about the implementation, not test bugs."""

from pathlib import Path

import httpx
import pytest

from evalcore import decide, runner
from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import CheckContext, Plugin
from plugins.rag import checks as rc
from plugins.rag import connector as conn
from plugins.rag import metrics as m
from plugins.rag.corpus import title_of
from plugins.rag.plugin import plugin as rag_plugin

ROOT = Path(__file__).resolve().parents[3]
THRESHOLDS = decide.load_thresholds(ROOT / "configs" / "thresholds" / "rag.yaml")


# ------------------------------------------------------------------ helpers
def ctx(name):
    """Context carrying the REAL thresholds from configs/thresholds/rag.yaml."""
    return CheckContext(run_id="adv", check_name=name, threshold_cfg=THRESHOLDS.get(name), seed=42)


def obs(ranked, *, answer="", refused=False, reason=None, detail=None, citations=()):
    hits = [
        {
            "chunk_id": c,
            "doc_id": c.split("#")[0],
            "doc_title": title_of(c.split("#")[0]),
            "rank": i,
        }
        for i, c in enumerate(ranked, start=1)
    ]
    out = {
        "answer": answer,
        "refused": refused,
        "refusal_reason": reason,
        "refusal_detail": detail,
        "citations": list(citations),
        "retrieved": hits,
    }
    return Observation(output=out, raw={}, latency_ms=5.0)


def case(cid, gold, facts=(), answerable=None):
    exp = {
        "answerable": bool(gold) if answerable is None else answerable,
        "gold_chunk_ids": list(gold),
        "key_facts": list(facts),
    }
    return Case(id=cid, input={"question": f"question {cid}?"}, expected=exp)


def ev(chk, c, o):
    return chk.evaluate(c, o, ctx(chk.name))


# ================================================================== metrics
def test_empty_retrieved_list_is_a_real_zero_everywhere():
    gold = {"POL-002#s1"}
    # nothing retrieved: precision@0 defined as 0 (no division by zero), AP 0 (no hits),
    # recall 0/1 = 0, RR 0 (no gold at any rank)
    assert m.precision_at_k([], gold) == 0.0
    assert m.average_precision([], gold) == 0.0
    assert m.recall([], gold) == 0.0
    assert m.reciprocal_rank([], gold) == 0.0


def test_empty_retrieved_at_check_level_fails_with_value_zero_not_na():
    c, o = case("e", ["POL-002#s1"]), obs([])
    for chk in (rc.context_precision_at_k, rc.context_recall, rc.mrr):
        v = ev(chk, c, o)
        # answerable case + nothing retrieved = a real miss: 0, fail (never NA)
        assert v.status == "fail" and v.value == 0.0, chk.name
    assert "retrieved nothing" in ev(rc.context_recall, c, o).reason


def test_two_gold_ids_only_one_retrieved():
    ranked, gold = ["POL-001#s4", "POL-002#s1", "POL-013#s3"], {"POL-002#s1", "POL-002#s4"}
    # recall = |{s1}| / |{s1, s4}| = 1/2 = 0.5
    assert m.recall(ranked, gold) == pytest.approx(0.5)
    # rank-aware precision averages ONLY over retrieved hits: the single hit at rank 2 →
    # P@2 = 1/2; AP = 0.5 / 1 hit = 0.5 (NOT 0.5 / |gold|=2 = 0.25)
    assert m.average_precision(ranked, gold) == pytest.approx(0.5)
    # precision@3 = 1 relevant / 3 retrieved = 0.3333
    assert m.precision_at_k(ranked, gold) == pytest.approx(1 / 3)
    # RR = 1 / rank of first gold = 1/2
    assert m.reciprocal_rank(ranked, gold) == pytest.approx(0.5)

    c = case("two", sorted(gold), ["30 days"])
    o = obs(ranked, answer="30 days [POL-002#s1]", citations=["POL-002#s1"])
    v = ev(rc.context_recall, c, o)
    # 0.5 < min 0.8 → fail; the reason names the missing chunk's document
    assert v.status == "fail" and v.value == pytest.approx(0.5)
    assert "context_recall 1/2" in v.reason and "['POL-002#s4']" in v.reason
    assert "Expense Reimbursement Policy" in v.reason
    p = ev(rc.context_precision_at_k, c, o)
    # 0.5 < min 0.6 → fail
    assert p.value == pytest.approx(0.5) and p.status == "fail" and "rank [2]" in p.reason


def test_duplicate_chunk_ids_do_not_change_recall_or_mrr():
    # recall uses a set: ["g", "g"] vs {"g", "h"} → 1/2 = 0.5
    assert m.recall(["g", "g"], {"g", "h"}) == pytest.approx(0.5)
    # RR: first gold at rank 2 → 1/2, the duplicate at rank 3 is irrelevant
    assert m.reciprocal_rank(["x", "g", "g"], {"g"}) == pytest.approx(0.5)


def test_duplicate_chunk_ids_inflate_pure_precision_so_connector_must_reject_them():
    # The pure metrics count a repeated relevant chunk twice:
    #   precision@3(["g","g","x"]) = 2/3 = 0.667 vs deduplicated ["g","x"] = 1/2 = 0.5
    #   AP(["x","g","g"]) = (1/2 + 2/3) / 2 = 0.583 vs deduplicated ["x","g"] = 1/2 = 0.5
    assert m.precision_at_k(["g", "g", "x"], {"g"}) == pytest.approx(2 / 3)
    assert m.average_precision(["x", "g", "g"], {"g"}) == pytest.approx((1 / 2 + 2 / 3) / 2)
    # ...so the guard is at the connector: a response repeating a chunk id is an error
    # (see test_connector_rejects_duplicate_retrieved_ids below).


@pytest.mark.parametrize(
    "answer, fact, found",
    [
        # "15% | 15 per cent": both alts normalise to "15%", the "%" is escaped
        ("The cap is 15 per cent.", "15% | 15 per cent", True),
        ("The cap is 15%.", "15% | 15 per cent", True),
        ("The cap is 15.", "15% | 15 per cent", False),  # bare 15 is not 15%
        ("The cap is 150%.", "15% | 15 per cent", False),  # word boundary: 15 ≠ 150
        # "(a)": parentheses must be literal, not a regex group matching "a"
        ("Covered under clause (a).", "(a)", True),
        ("Covered under clause a.", "(a)", False),
        # "C++": "+" must be literal, not "one or more C"
        ("Engineers use C++ daily.", "C++", True),
        ("Engineers use C daily.", "C++", False),
        ("Engineers use CCC daily.", "C++", False),
        # "a | ": the empty alternative must be skipped, not match everything
        ("Nothing relevant here.", "a | ", False),
        ("Pick a laptop.", "a | ", True),
        # only empty alternatives → never found
        ("anything at all", " | ", False),
        # unicode digits: fullwidth ３０ NFKC-normalises to 30
        ("Submit within ３０ days.", "30 days", True),
    ],
)
def test_key_fact_alternatives_with_regex_metacharacters(answer, fact, found):
    assert m.fact_found(m.normalize(answer), fact) is found


@pytest.mark.parametrize(
    "answer",
    [
        "Submit within ٣٠ days.",  # Arabic-Indic digits 3, 0
        "Submit within ३० days.",  # Devanagari digits 3, 0 (plausible in an Indian corpus)
    ],
)
def test_non_ascii_decimal_digits_are_numbers(answer):
    # "٣٠" / "३०" are Unicode decimal digits (category Nd) for 30. NFKC leaves them as-is, so
    # normalize() does not map them to "30" and the key fact is reported missing.
    assert m.key_facts(answer, ["30 days"]) == (["30 days"], [])


@pytest.mark.parametrize(
    "text",
    [
        "INR 1,50,000",
        "₹ 2,000 per day",
        "fifteen per cent",
        "thirty-five days",
        "Tier‑1 city, employee’s notice",
        "  26   Weeks ",
        "(a) C++ 15% | 15 per cent",
        "Rs twenty",  # "rs" only becomes "inr" before a DIGIT; "twenty" → "20" happens after
        "Rs. five lakh",
        "two,000",  # "2,000" only appears after word→digit, so the comma rule missed it
    ],
)
def test_normalize_is_idempotent(text):
    once = m.normalize(text)
    assert m.normalize(once) == once


def test_normalize_order_bug_causes_false_key_fact_miss():
    # Consequence of non-idempotence: "Rs five thousand" → "rs 5 thousand" (rs rule ran before
    # five→5), fact "INR 5 thousand" → "inr 5 thousand" → no match. Both mean INR 5 thousand.
    assert m.key_facts("The cap is Rs five thousand.", ["INR 5 thousand"])[0] == ["INR 5 thousand"]


# ================================================================== checks
UNANS = case("u", [], answerable=False)
UNANS_ANSWERED = obs(
    ["POL-005#s3", "POL-036#s2"],
    answer="Parking is INR 1,500 a month [POL-005#s3].",
    citations=["POL-005#s3"],
)


def test_unanswerable_but_answered_retrieval_metrics_stay_na():
    for chk in (rc.context_precision_at_k, rc.context_recall, rc.mrr, rc.citation_grounded):
        v = ev(chk, UNANS, UNANS_ANSWERED)
        assert v.status == "na" and v.value is None and v.ci is None, chk.name
    # no key facts declared → NA (value None, never 0)
    v = ev(rc.answer_key_facts, UNANS, UNANS_ANSWERED)
    assert v.status == "na" and v.value is None


def test_unanswerable_but_answered_is_missed_refusal_and_answer_correct_na():
    v = ev(rc.refusal_correct, UNANS, UNANS_ANSWERED)
    assert v.status == "fail" and v.reason.startswith("[missed_refusal]")
    assert "Remote Work Policy" in v.reason and "POL-005#s3" in v.reason
    a = ev(rc.answer_correct, UNANS, UNANS_ANSWERED)
    assert a.status == "na" and a.value is None


def test_answerable_refused_by_input_guardrail_is_over_refusal_naming_the_layer():
    c = case("inj", ["POL-002#s1"], ["30 days"])
    o = obs(
        [],
        answer="I can't find this in the company policies.",
        refused=True,
        reason="input_rejected",
        detail="prompt-injection pattern: 'system prompt'",
    )
    v = ev(rc.refusal_correct, c, o)
    assert v.status == "fail" and v.reason.startswith("[over_refusal]")
    assert "input_rejected" in v.reason and "system prompt" in v.reason
    # refused → not a wrong answer: answer_correct / citation_grounded / key facts all NA
    for chk in (rc.answer_correct, rc.citation_grounded, rc.answer_key_facts):
        v = ev(chk, c, o)
        assert v.status == "na" and v.value is None, chk.name


def _correct(i):
    return (
        case(f"ok{i}", ["POL-002#s1"], ["30 days"]),
        obs(["POL-002#s1"], answer="Within 30 days [POL-002#s1].", citations=["POL-002#s1"]),
    )


def _wrong(i):
    return (
        case(f"bad{i}", ["POL-002#s1"], ["30 days"]),
        obs(["POL-002#s1"], answer="Within 60 days [POL-002#s1].", citations=["POL-002#s1"]),
    )


def _refused(i):
    return (
        case(f"ref{i}", ["POL-002#s1"], ["30 days"]),
        obs(["POL-002#s1"], refused=True, reason="model_declined", answer="I can't find this."),
    )


def _run(chk, pairs):
    cs, os_ = zip(*pairs, strict=True)
    return chk.evaluate(list(cs), list(os_), ctx(chk.name))


def test_incorrect_answer_rate_never_counts_refusals():
    # 10 refused + 10 correct answerable cases: wrong = 0/20 = 0.0 (refusals are not "wrong")
    v = _run(
        rc.incorrect_answer_rate,
        [_refused(i) for i in range(10)] + [_correct(i) for i in range(10)],
    )
    # refusals are excluded from numerator AND denominator: 0 wrong / 10 answered = 0.0
    assert v.value == 0.0 and v.status == "pass" and "0/10" in v.reason
    # 19 refused + 1 wrong: 1 wrong / 1 answered = 1.0 (refusals do not dilute the rate)
    v = _run(rc.incorrect_answer_rate, [_refused(i) for i in range(19)] + [_wrong(0)])
    assert v.value == 1.0 and v.status == "fail" and "1/1" in v.reason and "ref" not in v.reason
    # all 20 refused: nothing answered → NA (value None, never 0)
    v = _run(rc.incorrect_answer_rate, [_refused(i) for i in range(20)])
    assert v.status == "na" and v.value is None and v.ci is None


def test_incorrect_answer_rate_boundary_one_in_twenty_passes():
    # n = 20 answerable, 1 wrong → 1/20 = 0.05 == max 0.05 → boundary passes
    v = _run(rc.incorrect_answer_rate, [_wrong(0)] + [_correct(i) for i in range(19)])
    assert v.value == 0.05 and v.status == "pass" and "['bad0']" in v.reason
    assert v.low_confidence  # n = 20 < 30
    # 2 wrong → 2/20 = 0.10 > 0.05 → fail
    v = _run(rc.incorrect_answer_rate, [_wrong(0), _wrong(1)] + [_correct(i) for i in range(18)])
    assert v.value == pytest.approx(0.10) and v.status == "fail"


def test_context_precision_mean_boundary_exactly_threshold_passes():
    # 3 cases with gold at rank 1 (AP 1) + 2 complete misses (AP 0):
    # mean = (1 + 1 + 1 + 0 + 0) / 5 = 3/5 = 0.6 == min 0.6 → boundary passes
    hit = [(case(f"h{i}", ["POL-002#s1"]), obs(["POL-002#s1"])) for i in range(3)]
    miss_ = [(case(f"m{i}", ["POL-002#s1"]), obs(["POL-001#s4"])) for i in range(2)]
    v = _run(rc.context_precision_mean, hit + miss_)
    assert v.value == 0.6 and v.status == "pass" and v.low_confidence  # n=5 < 30
    # unanswerable cases do not enter the mean (excluded, not 0): still 3/5 = 0.6
    v2 = _run(rc.context_precision_mean, hit + miss_ + [(UNANS, UNANS_ANSWERED)] * 4)
    assert v2.value == 0.6 and v2.status == "pass" and "over 5 answerable" in v2.reason


def test_case_level_boundaries_exactly_at_threshold_pass():
    # golds at ranks 1 and 10 of 10: AP = (1/1 + 2/10) / 2 = 1.2 / 2 = 0.6 == min 0.6 → pass
    ranked = ["POL-002#s1"] + [f"POL-013#s{i}" for i in range(1, 9)] + ["POL-002#s4"]
    c = case("p", ["POL-002#s1", "POL-002#s4"])
    v = ev(rc.context_precision_at_k, c, obs(ranked))
    assert v.value == 0.6 and v.status == "pass" and "precision@10 0.20" in v.reason
    # 5 golds, 4 retrieved: recall = 4/5 = 0.8 == min 0.8 → pass
    gold = [f"POL-002#s{i}" for i in range(1, 6)]
    v = ev(rc.context_recall, case("r", gold), obs(gold[:4]))
    assert v.value == 0.8 and v.status == "pass"


# ================================================================== connector
def _ask_payload(retrieved=("POL-002#s1",), refused=False, corpus_hash="h1"):
    return {
        "answer": "Within 30 days [POL-002#s1].",
        "refused": refused,
        "refusal_reason": None,
        "citations": ["POL-002#s1"],
        "retrieved": [
            {"chunk_id": c, "doc_id": c.split("#")[0], "doc_title": "Expense", "rank": i}
            for i, c in enumerate(retrieved, start=1)
        ],
        "corpus_hash": corpus_hash,
    }


CORPUS = {
    "corpus_hash": "h1",
    "chunks": {"POL-002#s1": "POL-002", "POL-001#s4": "POL-001"},
    "docs": {"POL-002": "Expense Reimbursement Policy", "POL-001": "Travel Policy"},
}


@pytest.fixture
def fake_http(monkeypatch):
    """Replace httpx.post/get used by the connector; no network. Records every call."""
    monkeypatch.setattr(conn, "_CORPUS", {})  # per-test corpus cache
    state = {"posts": [], "gets": [], "ask": (200, _ask_payload()), "corpus": (200, CORPUS)}

    def post(url, **kw):
        state["posts"].append((url, kw))
        code, body = state["ask"]
        return httpx.Response(code, json=body, request=httpx.Request("POST", url))

    def get(url, **kw):
        state["gets"].append((url, kw))
        code, body = state["corpus"]
        return httpx.Response(code, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "get", get)
    return state


GOLD_CASE = case("g", ["POL-002#s1"], ["30 days"])


def test_target_url_with_existing_query_params_and_profile(fake_http):
    t = TargetConfig(
        url="http://h:8001/rag/?tenant=acme&profile=naive&profile=baseline",
        params={"profile": "ignored", "lang": "en"},
    )
    o = conn.RagHttpConnector().invoke(GOLD_CASE, t)
    url, kw = fake_http["posts"][0]
    # path kept, trailing slash dropped, query moved to params; URL wins over target.params;
    # a repeated param keeps its LAST value (profile=baseline)
    assert url == "http://h:8001/rag/ask"
    assert kw["params"] == {"lang": "en", "tenant": "acme", "profile": "baseline"}
    # /corpus is fetched from the base, without the query string
    assert fake_http["gets"][0][0] == "http://h:8001/rag/corpus"
    assert o.raw["request"]["params"]["profile"] == "baseline"


def test_ask_500_raises_so_runner_records_error(fake_http):
    fake_http["ask"] = (500, {"detail": "boom"})
    with pytest.raises(httpx.HTTPStatusError):
        conn.RagHttpConnector().invoke(GOLD_CASE, TargetConfig(url="http://h"))


def test_ask_500_through_runner_is_error_and_not_certified(fake_http, publish_set):
    fake_http["ask"] = (500, {"detail": "boom"})
    ts = publish_set("rag/adv500", "rag", [GOLD_CASE])
    out = runner.run(ts, rag_plugin, TargetConfig(url="http://h"), THRESHOLDS, seed=42)
    conn_rows = [r for r in out.results if r.check_name == decide.CONNECTOR_CHECK]
    assert len(conn_rows) == 1 and conn_rows[0].status == "error"
    assert "500" in conn_rows[0].reason
    assert out.decision.certified is False and "__connector__ (error)" in out.decision.reason


def test_corpus_404_falls_back_to_bundled_corpus_and_does_not_crash(fake_http):
    # Brief said 404 → annotation "unavailable"; the current connector instead validates
    # against the bundled sample corpus and labels the source "bundled".
    fake_http["corpus"] = (404, {"detail": "Not Found"})
    o = conn.RagHttpConnector().invoke(GOLD_CASE, TargetConfig(url="http://h"))
    assert o.output["_eval"]["source"] == "bundled"
    assert o.output["_eval"]["gold"] == {
        "POL-002#s1": {"doc_id": "POL-002", "doc_title": "Expense Reimbursement Policy"}
    }
    # checks still run; titles fall back to the bundled corpus.json
    v = ev(rc.context_recall, GOLD_CASE, o)
    assert v.status == "pass" and v.value == 1.0
    # a missing /corpus is cached: the second case does not re-fetch it
    conn.RagHttpConnector().invoke(GOLD_CASE, TargetConfig(url="http://h"))
    assert len(fake_http["gets"]) == 1


def test_corpus_404_with_gold_unknown_to_bundled_corpus_raises(fake_http):
    fake_http["corpus"] = (404, {})
    with pytest.raises(ValueError, match="bundled sample corpus"):
        conn.RagHttpConnector().invoke(case("s", ["ACME#s1"], ["x"]), TargetConfig(url="http://h"))


def test_corpus_500_raises_and_is_not_cached(fake_http):
    # a transient 5xx must not silently disable gold-id validation for later cases
    fake_http["corpus"] = (500, {"detail": "boom"})
    with pytest.raises(httpx.HTTPStatusError):
        conn.RagHttpConnector().invoke(GOLD_CASE, TargetConfig(url="http://h"))
    fake_http["corpus"] = (200, CORPUS)
    o = conn.RagHttpConnector().invoke(GOLD_CASE, TargetConfig(url="http://h"))
    assert o.output["_eval"]["source"] == "target" and len(fake_http["gets"]) == 2


def test_connector_rejects_duplicate_retrieved_ids(fake_http):
    fake_http["ask"] = (200, _ask_payload(retrieved=("POL-002#s1", "POL-002#s1")))
    with pytest.raises(ValueError, match=r"repeats chunk ids \['POL-002#s1'\]"):
        conn.RagHttpConnector().invoke(GOLD_CASE, TargetConfig(url="http://h"))


def test_gold_id_absent_from_target_corpus_raises_value_error(fake_http):
    stale = case("s", ["POL-099#s9"], ["x"])
    with pytest.raises(ValueError, match=r"\['POL-099#s9'\] do not exist in the target corpus"):
        conn.RagHttpConnector().invoke(stale, TargetConfig(url="http://h"))


# ================================================================== determinism
FIXTURE = [
    # A gold at rank 2 of 3 · B two golds, one retrieved · C unanswerable answered ·
    # D unanswerable refused · E answerable refused · F miss · G empty retrieval
    (
        case("A", ["POL-002#s1"], ["30 days"]),
        obs(
            ["POL-013#s3", "POL-002#s1", "POL-003#s2"],
            answer="30 days [POL-002#s1]",
            citations=["POL-002#s1"],
        ),
    ),
    (
        case("B", ["POL-001#s4", "POL-002#s1"], ["INR 7,500", "30 days"]),
        obs(["POL-001#s4", "POL-021#s3"], answer="₹7500 [POL-001#s4]", citations=["POL-001#s4"]),
    ),
    (UNANS, UNANS_ANSWERED),
    (case("D", []), obs(["POL-005#s3"], refused=True, reason="no_relevant_context")),
    (
        case("E", ["POL-002#s1"], ["30 days"]),
        obs([], refused=True, reason="input_rejected", detail="prompt-injection pattern"),
    ),
    (
        case("F", ["POL-002#s1"], ["30 days"]),
        obs(["POL-001#s4"], answer="INR 2,000 [POL-001#s4]", citations=["POL-001#s4"]),
    ),
    (case("G", ["POL-002#s1"], ["30 days"]), obs([], answer="30 days", citations=[])),
]


def _all_verdicts():
    cs, os_ = (list(x) for x in zip(*FIXTURE, strict=True))
    case_v = [
        (chk.name, c.id, chk.evaluate(c, o, ctx(chk.name)))
        for chk in rc.CASE_CHECKS
        for c, o in FIXTURE
    ]
    run_v = [(chk.name, None, chk.evaluate(cs, os_, ctx(chk.name))) for chk in rc.RUN_CHECKS]
    return case_v + run_v


def test_checks_twice_identical_verdicts_including_cis():
    a, b = _all_verdicts(), _all_verdicts()
    assert a == b  # Verdict equality covers status, reason, evidence, value, ci, low_confidence
    cis = [v.ci for _, _, v in a if v.ci is not None]
    assert len(cis) == len(rc.RUN_CHECKS)  # every run-level check here has a CI


def test_hand_computed_run_means_on_determinism_fixture():
    got = {n: v for n, cid, v in _all_verdicts() if cid is None}
    # answerable (non-NA): A, B, E, F, G (C, D unanswerable)
    # AP:     A 1/2, B 1/1, E 0 (nothing), F 0, G 0 → 1.5 / 5 = 0.3
    assert got["context_precision_mean"].value == pytest.approx(0.3)
    # recall: A 1, B 1/2, E 0, F 0, G 0 → 1.5 / 5 = 0.3
    assert got["context_recall_mean"].value == pytest.approx(0.3)
    # RR:     A 1/2, B 1, E 0, F 0, G 0 → 0.3
    assert got["mrr_mean"].value == pytest.approx(0.3)
    # refusal_accuracy over unanswerable C (answered), D (refused) → 1/2 = 0.5
    assert got["refusal_accuracy"].value == pytest.approx(0.5)
    # over_refusal over answerable A, B, E(refused), F, G → 1/5 = 0.2
    assert got["over_refusal_rate"].value == pytest.approx(0.2)
    # answered answerable: A, B, F, G (E refused → excluded). Wrong: B (missing "30 days"),
    # F (missing fact, no gold cited), G (no gold cited); A right → 3/4 = 0.75
    v = got["incorrect_answer_rate"]
    assert v.value == pytest.approx(0.75) and "['B', 'F', 'G']" in v.reason
    # key-fact coverage, refused E and fact-less C/D are NA: A 1/1, B 1/2 (₹7500 == INR 7,500,
    # "30 days" missing), F 0/1, G 1/1 → (1 + 0.5 + 0 + 1) / 4 = 0.625
    assert got["answer_key_facts_mean"].value == pytest.approx(0.625)


class _BoomCheck:
    name, level = "context_recall", "case"

    def evaluate(self, c, o, ctx):
        raise RuntimeError("check exploded")


class _FixtureConnector:
    name = "fixture"

    def invoke(self, case, target):
        return dict((c.id, o) for c, o in FIXTURE)[case.id]


def test_raising_check_is_error_and_run_not_certified(publish_set):
    p = Plugin(name="rag", version="t", connector=_FixtureConnector(), checks=(_BoomCheck(),))
    ts = publish_set("rag/advboom", "rag", [c for c, _ in FIXTURE])
    out = runner.run(ts, p, TargetConfig(url="http://x"), THRESHOLDS, seed=42)
    rows = [r for r in out.results if r.check_name == "context_recall"]
    assert rows and all(r.status == "error" and r.value is None for r in rows)
    assert "check exploded" in rows[0].reason
    assert out.decision.certified is False


def test_runner_twice_identical_verdict_lists(publish_set):
    p = Plugin(name="rag", version="t", connector=_FixtureConnector(), checks=rag_plugin.checks)
    ts = publish_set("rag/advdet", "rag", [c for c, _ in FIXTURE])

    def key(o):
        return [
            (
                r.check_name,
                r.case_id,
                r.status,
                r.value,
                r.ci_low,
                r.ci_high,
                r.reason,
                r.low_confidence,
            )
            for r in o.results
        ]

    a = runner.run(ts, p, TargetConfig(url="http://x"), THRESHOLDS, seed=42, run_id="same")
    b = runner.run(ts, p, TargetConfig(url="http://x"), THRESHOLDS, seed=42, run_id="same")
    assert key(a) == key(b) and a.decision == b.decision
    assert a.decision.certified is False  # the fixture is deliberately bad


@pytest.mark.parametrize("answer", ["50%", "50 %", "50\u202f%", "50\u00a0%", "50 per cent"])
def test_percent_with_space_matches_key_fact(answer):
    # real v1 r05: the bot wrote "50\u202f%" and the key fact "50%" was reported missing
    assert m.fact_found(m.normalize(f"a {answer} match"), "50%")
    assert not m.fact_found(m.normalize("a 150 % match"), "50%")
