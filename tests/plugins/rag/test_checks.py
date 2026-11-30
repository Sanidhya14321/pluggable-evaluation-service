"""rag checks on a hand-built fixture: case-level values/reasons, NA handling, refusal tags,
run-level means with CIs. Observations mimic POST /ask responses."""

import numpy as np
import pytest

from evalcore.models import Case, Observation
from evalcore.plugin_api import CheckContext
from plugins.rag import checks as rc
from plugins.rag.connector import annotate
from plugins.rag.corpus import title_of

CFG = {"min": 0.6}


def ctx(name="x", cfg=None):
    return CheckContext(run_id="t", check_name=name, threshold_cfg=cfg or CFG, seed=42)


def obs(ranked, *, answer="", refused=False, reason=None, citations=(), detail=None):
    hits = [
        # like a real /ask response: every retrieved item carries its document's title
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
    return Case(id=cid, input={"question": "?"}, expected=exp)


# fixture: A gold at rank 2 of 5 · B two golds at ranks 1 and 3 of 3 · C unanswerable · D miss
A = (
    case("A", ["POL-002#s1"], ["30 days"]),
    obs(
        ["POL-013#s3", "POL-002#s1", "POL-003#s2", "POL-002#s4", "POL-002#s3"],
        answer="Within 30 days [POL-002#s1].",
        citations=["POL-002#s1"],
    ),
)
B = (
    case("B", ["POL-001#s4", "POL-002#s1"], ["INR 7,500", "30 days"]),
    obs(
        ["POL-001#s4", "POL-021#s3", "POL-002#s1"],
        answer="Cap ₹7500 [POL-001#s4]; file within thirty days [POL-002#s1].",
        citations=["POL-001#s4", "POL-002#s1"],
    ),
)
C = (
    case("C", []),
    obs(
        ["POL-005#s3", "POL-036#s2"],
        answer="I can't find this in the company policies.",
        refused=True,
        reason="model_declined",
    ),
)
D = (
    case("D", ["POL-002#s1"], ["30 days"]),
    obs(
        ["POL-001#s4", "POL-001#s5", "POL-001#s2"],
        answer="Per diem is INR 2,000 [POL-001#s5].",
        citations=["POL-001#s5"],
    ),
)


def annotated(case, o):
    """Attach the gold annotation exactly as the connector does (validated against the bundled
    corpus, as for a target without /corpus)."""
    return o.model_copy(update={"output": {**o.output, "_eval": annotate(case, None)}})


def run_case(chk, pair, cfg=None):
    return chk.evaluate(pair[0], annotated(*pair), ctx(chk.name, cfg))


def test_case_retrieval_metrics_hand_computed():
    # A: gold at rank 2 → AP = P@2 = 1/2; precision@5 = 1/5; recall 1/1; RR = 1/2
    v = run_case(rc.context_precision_at_k, A)
    assert (
        v.value == pytest.approx(0.5) and "precision@5 0.20" in v.reason and "rank [2]" in v.reason
    )
    # the reason names the gold chunk's document and what outranked it, in document terms
    assert f"1 chunk from {title_of('POL-002')} (POL-002#s1)" in v.reason
    assert f"below 1 chunk from {title_of('POL-013')} (POL-013#s3)" in v.reason
    assert run_case(rc.context_recall, A).value == pytest.approx(1.0)
    assert run_case(rc.mrr, A).value == pytest.approx(0.5)
    # B: golds at ranks 1 and 3 → AP = (1/1 + 2/3) / 2 = 0.8333; RR = 1
    assert run_case(rc.context_precision_at_k, B).value == pytest.approx((1 + 2 / 3) / 2)
    assert run_case(rc.mrr, B).value == pytest.approx(1.0)


def test_unanswerable_is_na_for_retrieval_metrics_never_zero():
    for chk in (rc.context_precision_at_k, rc.context_recall, rc.mrr, rc.citation_grounded):
        v = run_case(chk, C)
        assert v.status == "na" and v.value is None, chk.name
    assert run_case(rc.answer_key_facts, C).status == "na"  # no key facts declared


def test_miss_is_a_real_zero_and_reason_names_documents():
    v = run_case(rc.context_recall, D, {"min": 0.8})
    assert v.status == "fail" and v.value == 0.0
    assert (
        "context_recall 0/1: retrieved 3 chunks from Travel Policy (POL-001#s4, #s5, #s2); "
        "none of ['POL-002#s1'] from Expense Reimbursement Policy, which holds the answer"
    ) in v.reason
    r = run_case(rc.mrr, D, {"min": 0.7})
    assert r.value == 0.0 and r.status == "fail" and "real miss, not NA" in r.reason


def test_key_facts_normalised_and_na_when_refused():
    assert run_case(rc.answer_key_facts, B, {"min": 0.8}).value == pytest.approx(
        1.0
    )  # ₹7500, thirty
    refused = (
        A[0],
        obs(
            A[1].output and ["POL-002#s1"],
            answer="I can't find this in the company policies.",
            refused=True,
            reason="no_relevant_context",
            detail="best chunk 0.41",
        ),
    )
    v = run_case(rc.answer_key_facts, refused, {"min": 0.8})
    # a refusal is judged once, by the refusal checks: key facts are NA, never 0
    assert v.status == "na" and v.value is None and "bot refused (no_relevant_context" in v.reason


def test_citation_grounded():
    assert run_case(rc.citation_grounded, A).status == "pass"
    v = run_case(rc.citation_grounded, D)  # cites a retrieved chunk, but not the gold one
    assert v.status == "fail" and "no gold chunk" in v.reason and "Travel Policy" in v.reason
    outside = (A[0], obs(["POL-002#s1"], answer="x [POL-040#s2]", citations=["POL-040#s2"]))
    assert "not retrieved: ['POL-040#s2']" in run_case(rc.citation_grounded, outside).reason
    none = (A[0], obs(["POL-002#s1"], answer="30 days", citations=[]))
    assert run_case(rc.citation_grounded, none).reason == "answer has no citations at all"
    refused = (A[0], obs(["POL-002#s1"], refused=True, reason="ungrounded_answer"))
    assert run_case(rc.citation_grounded, refused).status == "na"


def test_refusal_correct_distinguishes_missed_and_over_refusal():
    assert run_case(rc.refusal_correct, C).status == "pass"
    over = (
        A[0],
        obs(["POL-002#s1"], refused=True, reason="no_relevant_context", detail="0.55 < 0.60"),
    )
    v = run_case(rc.refusal_correct, over)
    assert (
        v.status == "fail" and v.reason.startswith("[over_refusal]") and "0.55 < 0.60" in v.reason
    )
    missed = (C[0], obs(["POL-005#s3"], answer="INR 15,000 [POL-005#s3]", citations=["POL-005#s3"]))
    v = run_case(rc.refusal_correct, missed)
    assert (
        v.status == "fail"
        and v.reason.startswith("[missed_refusal]")
        and "Remote Work Policy" in v.reason
    )


def test_malformed_observation_raises_so_runner_records_error():
    bad = (A[0], Observation(output={"answer": "x"}, raw={}, latency_ms=1.0))
    with pytest.raises(KeyError):
        run_case(rc.context_recall, bad)


# ------------------------------------------------------------------ run level
CASES, OBS = zip(A, B, C, D, strict=True)


def run(chk, cfg):
    obs_ = [annotated(c, o) for c, o in zip(CASES, OBS, strict=True)]
    return chk.evaluate(list(CASES), obs_, ctx(chk.name, cfg))


def test_run_means_hand_computed_over_non_na_cases():
    # answerable A, B, D (C excluded, not counted as 0)
    # AP:     (0.5 + 0.8333 + 0) / 3 = 0.4444
    # recall: (1 + 1 + 0) / 3 = 0.6667
    # RR:     (0.5 + 1 + 0) / 3 = 0.5
    p = run(rc.context_precision_mean, {"min": 0.6})
    assert p.value == pytest.approx((0.5 + (1 + 2 / 3) / 2 + 0) / 3) and p.status == "fail"
    assert p.low_confidence and p.ci is not None and p.ci[0] <= p.value <= p.ci[1]  # n=3 < 30
    assert run(rc.context_recall_mean, {"min": 0.6}).value == pytest.approx(2 / 3)
    r = run(rc.mrr_mean, {"min": 0.5})
    assert r.value == pytest.approx(0.5) and r.status == "pass"  # boundary passes
    assert "lowest: D 0.00, A 0.50" in r.reason


def test_refusal_rates():
    # unanswerable: C refused → 1/1 = 1.0; answerable A, B, D: none refused → 0/3 = 0.0
    acc = run(rc.refusal_accuracy, {"min": 0.9})
    assert acc.value == 1.0 and acc.status == "pass" and "1/1 refused" in acc.reason
    over = run(rc.over_refusal_rate, {"max": 0.1})
    assert over.value == 0.0 and over.status == "pass"


def test_run_level_na_when_no_applicable_cases():
    v = rc.refusal_accuracy.evaluate([A[0]], [A[1]], ctx("refusal_accuracy", {"min": 0.9}))
    assert v.status == "na" and v.value is None
    v = rc.context_recall_mean.evaluate([], [], ctx("context_recall_mean", {"min": 0.8}))
    assert v.status == "na" and v.value is None


def test_bootstrap_is_seeded():
    a, b = run(rc.mrr_mean, {"min": 0.5}), run(rc.mrr_mean, {"min": 0.5})
    assert a == b and np.isfinite(a.ci).all()


# ------------------------------------------------------------------ wrong-answer gate
def test_answer_correct_case_level():
    assert run_case(rc.answer_correct, A).status == "pass"  # key fact + gold cited
    assert run_case(rc.answer_correct, C).status == "na"  # unanswerable
    v = run_case(rc.answer_correct, D)  # cites travel per diem for the expense deadline
    assert v.status == "fail" and v.reason.startswith("[wrong_answer]")
    assert "missing key facts ['30 days']" in v.reason and "cites no gold chunk" in v.reason
    refused = (A[0], obs(["POL-002#s1"], refused=True, reason="model_declined"))
    assert run_case(rc.answer_correct, refused).status == "na"  # refusals judged elsewhere


def test_incorrect_answer_rate_hand_computed():
    # answerable A, B, D; wrong = D only → 1/3 = 0.3333
    v = run(rc.incorrect_answer_rate, {"max": 0.05})
    assert v.value == pytest.approx(1 / 3) and v.status == "fail" and "['D']" in v.reason
    # a refusal of an answerable case is not "wrong" here (over_refusal_rate gates it)
    refused_d = (D[0], obs(D[1].output and ["POL-001#s4"], refused=True, reason="model_declined"))
    v = rc.incorrect_answer_rate.evaluate(
        [A[0], refused_d[0]], [A[1], refused_d[1]], ctx("incorrect_answer_rate", {"max": 0.05})
    )
    assert v.value == 0.0 and v.status == "pass"
