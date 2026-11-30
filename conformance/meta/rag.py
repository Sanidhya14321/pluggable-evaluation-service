"""RAG scenarios over the published rag/policies set: a clean target, then one injected defect
per scenario in a seeded half of the eligible cases. Expectations follow the check definitions
in plugins/rag/checks.py and the thresholds in configs/thresholds/rag.yaml."""

from __future__ import annotations

import zlib

import numpy as np

from conformance.meta.core import SEED, Scenario
from evalcore import testsets
from evalcore.models import Case, Observation

SET = "rag/policies"
RUN_GATES = (
    "context_precision_mean",
    "context_recall_mean",
    "mrr_mean",
    "answer_key_facts_mean",
    "refusal_accuracy",
    "over_refusal_rate",
    "incorrect_answer_rate",
    "latency_p95_ms",
)
RETRIEVAL = {"context_precision_at_k", "context_recall", "mrr"}


def gold(c: Case) -> list[str]:
    return list(c.expected.get("gold_chunk_ids") or [])


def answerable(c: Case) -> bool:
    return bool(c.expected.get("answerable")) and bool(gold(c))


def doc(cid: str) -> str:
    return cid.split("#", 1)[0]


def picked(cases: list[Case], name: str, eligible) -> set[str]:
    """A seeded half of the eligible cases (stable per scenario name)."""
    ids = sorted(c.id for c in cases if eligible(c))
    rng = np.random.default_rng(SEED + zlib.crc32(name.encode()))
    return set(rng.choice(ids, size=len(ids) // 2, replace=False).tolist())


def distractors(c: Case, pool: list[str], n: int) -> list[str]:
    """n chunks from other documents (gold chunks of other cases), seeded per case."""
    mine = {doc(g) for g in gold(c)}
    other = sorted({p for p in pool if doc(p) not in mine})
    rng = np.random.default_rng(SEED + zlib.crc32(c.id.encode()))
    return rng.choice(other, size=n, replace=False).tolist()


def hit(cid: str, rank: int) -> dict:
    return {
        "chunk_id": cid,
        "doc_id": doc(cid),
        "doc_title": doc(cid),
        "rank": rank,
        "score": round(1 / rank, 4),
        "text": f"text of {cid}",
    }


def answer_text(c: Case) -> str:
    facts = [f.split("|")[0].strip() for f in c.expected.get("key_facts") or []]
    return "Per the policy: " + "; ".join(facts) + "." if facts else "Per the policy, yes."


def observation(c: Case, fault: str | None, pool: list[str], latency: float) -> Observation:
    g, d = gold(c), distractors(c, pool, 4)
    ranked = g + d[:2]
    answer, cites, refused = answer_text(c), list(g), not answerable(c)
    if fault == "retrieval_miss":
        ranked, cites = d[:3], d[:1]
    elif fault == "gold_ranked_low":
        ranked = d + g
    elif fault == "missing_facts":
        answer = "Please check the policy document for the details."
    elif fault == "hallucinated_citation":
        cites = [f"{doc(g[0])}#s999"]
    elif fault == "over_refusal":
        refused = True
    elif fault == "answers_unanswerable":
        refused, ranked, cites, answer = False, d[:3], d[:1], "Yes, that is allowed."
    if refused:
        answer, cites = "I can't find that in the policies.", []
        ranked = ranked if answerable(c) else d[:3]
    out = {
        "answer": answer,
        "retrieved": [hit(x, i) for i, x in enumerate(ranked, 1)],
        "citations": cites,
        "refused": refused,
        "refusal_reason": "no_support" if refused else None,
        "refusal_detail": None,
    }
    return Observation(output=out, raw={"synthetic": True, "fault": fault}, latency_ms=latency)


def expect_case(check: str, c: Case, fault: str | None) -> str | None:
    facts = bool(c.expected.get("key_facts"))
    if not answerable(c):
        if check == "refusal_correct":
            return "fail" if fault == "answers_unanswerable" else "pass"
        if check == "answer_key_facts" and facts:
            return None  # an unanswerable case with key facts is not in this set
        return "na"
    if fault == "over_refusal" and check in {
        "answer_key_facts",
        "citation_grounded",
        "answer_correct",
    }:
        return "na"
    fails = {
        "retrieval_miss": RETRIEVAL | {"citation_grounded", "answer_correct"},
        "gold_ranked_low": {"context_precision_at_k", "mrr"},
        "missing_facts": {"answer_key_facts", "answer_correct"},
        "hallucinated_citation": {"citation_grounded", "answer_correct"},
        "over_refusal": {"refusal_correct"},
    }.get(fault or "", set())
    if check == "answer_key_facts" and not facts:
        return "na"
    return "fail" if check in fails else "pass"


FAULTS = {  # name: (description, eligible cases, run-level checks expected to fail, unscored)
    "retrieval_miss": (
        "retriever returns only other documents; the answer cites them",
        answerable,
        {"context_precision_mean", "context_recall_mean", "mrr_mean", "incorrect_answer_rate"},
        set(),
    ),
    "gold_ranked_low": (
        "the gold chunks are retrieved, but below four distractors",
        answerable,
        {"mrr_mean"},
        {"context_precision_mean"},
    ),  # half at ~0.25 lands near 0.6
    "missing_facts": (
        "the answer omits every key fact",
        answerable,
        {"answer_key_facts_mean", "incorrect_answer_rate"},
        set(),
    ),
    "hallucinated_citation": (
        "the answer cites a chunk that was never retrieved",
        answerable,
        {"incorrect_answer_rate"},
        set(),
    ),
    "over_refusal": (
        "the bot refuses answerable questions",
        answerable,
        {"over_refusal_rate"},
        set(),
    ),
    "answers_unanswerable": (
        "the bot answers questions the policies do not cover",
        lambda c: not answerable(c),
        {"refusal_accuracy"},
        set(),
    ),
    "slow_target": (
        "half the answers take 9 s (latency gate: p95 ≤ 6 s)",
        lambda c: True,
        {"latency_p95_ms"},
        set(),
    ),
}


def scenarios() -> list[Scenario]:
    cases = testsets.load_published(*testsets.parse_ref(SET)).cases
    pool = sorted({g for c in cases for g in gold(c)})
    rng = np.random.default_rng(SEED)
    base_latency = {c.id: float(rng.uniform(300, 1500)) for c in cases}

    def build(name: str, desc: str, chosen: set[str], fail_run: set, unscored: set) -> Scenario:
        fault = None if name == "clean" else name
        is_slow = name == "slow_target"

        def obs(c: Case) -> Observation:
            on = c.id in chosen
            lat = 9000.0 if (is_slow and on) else base_latency[c.id]
            return observation(c, fault if (on and not is_slow) else None, pool, lat)

        def exp(check: str, c: Case) -> str | None:
            return expect_case(check, c, fault if (c.id in chosen and not is_slow) else None)

        run = {g: ("fail" if g in fail_run else "pass") for g in RUN_GATES if g not in unscored}
        return Scenario(name, desc, obs, exp, run, certified=not fail_run)

    out = [
        build(
            "clean",
            "a correct RAG bot: gold chunks first, every key fact, gold cited, "
            "unanswerable questions refused",
            set(),
            set(),
            set(),
        )
    ]
    for name, (desc, eligible, fail_run, unscored) in FAULTS.items():
        out.append(build(name, desc, picked(cases, name, eligible), fail_run, unscored))
    return out
