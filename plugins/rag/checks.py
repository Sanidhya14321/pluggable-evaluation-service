"""RAG checks. Case level: retrieval metrics are NA on unanswerable cases (value None, never 0);
refusal_correct applies to every case. Run level: means with seeded bootstrap 95% CIs, plus
refusal accuracy / over-refusal rate. Reasons name documents, not just numbers."""

from collections import OrderedDict

import numpy as np

from evalcore.models import Verdict
from evalcore.plugin_api import check
from plugins.rag import metrics


# ------------------------------------------------------------------ helpers
def gold(case) -> list[str]:
    return list(case.expected.get("gold_chunk_ids") or [])


def answerable(case) -> bool:
    return bool(case.expected.get("answerable")) and bool(gold(case))


def ranked(obs) -> list[str]:
    return [h["chunk_id"] for h in sorted(obs.output["retrieved"], key=lambda h: h["rank"])]


def lookup(obs) -> tuple[dict[str, str], dict[str, str]]:
    """chunk → doc and doc → title for THIS target: retrieved items and the connector's gold
    annotation. The bundled sample corpus.json is only used when the connector validated against
    it (target without /corpus) — otherwise a colliding id could borrow a wrong title."""
    doc_of, title = {}, {}
    for h in obs.output.get("retrieved", []):
        doc_of[h["chunk_id"]], title[h["doc_id"]] = h["doc_id"], h["doc_title"]
    for g, info in (obs.output.get("_eval") or {}).get("gold", {}).items():
        doc_of[g], title[info["doc_id"]] = info["doc_id"], info["doc_title"]
    return doc_of, title


def _doc(cid: str, doc_of: dict) -> str:
    return doc_of.get(cid) or cid.split("#", 1)[0]


def _title(doc: str, title: dict) -> str:
    return title.get(doc, doc)


def describe(ids: list[str], obs=None) -> str:
    """'3 chunks from Travel Policy (POL-001#s4, #s5, #s2)' grouped by document, in order."""
    if not ids:
        return "nothing"
    doc_of, title = lookup(obs) if obs is not None else ({}, {})
    groups: OrderedDict[str, list[str]] = OrderedDict()
    for cid in ids:
        groups.setdefault(_doc(cid, doc_of), []).append(cid)
    parts = []
    for doc, cids in groups.items():
        short = ", ".join([cids[0], *("#" + c.split("#", 1)[1] for c in cids[1:])])
        n = f"{len(cids)} chunk{'s' * (len(cids) > 1)}"
        parts.append(f"{n} from {_title(doc, title)} ({short})")
    return ", ".join(parts)


def miss(case, obs) -> str:
    """Explain a retrieval miss in document terms."""
    got, want = ranked(obs), gold(case)
    doc_of, title = lookup(obs)
    missing = [g for g in want if g not in got]
    docs = sorted({_doc(g, doc_of) for g in missing})
    where = ", ".join(_title(d, title) for d in docs)
    return f"retrieved {describe(got, obs)}; none of {missing} from {where}, which holds the answer"


def _na_unanswerable(case, ctx) -> Verdict | None:
    if not answerable(case):
        return Verdict.na("unanswerable question: no gold chunks", ctx.ref(case))
    return None


def refusal_label(obs) -> str:
    o = obs.output
    return f"{o.get('refusal_reason')}: {o.get('refusal_detail') or 'no detail'}"


# ------------------------------------------------------------------ case level
@check(name="context_precision_at_k", level="case")
def context_precision_at_k(case, obs, ctx) -> Verdict:
    if na := _na_unanswerable(case, ctx):
        return na
    got, g = ranked(obs), set(gold(case))
    ap, p = metrics.average_precision(got, g), metrics.precision_at_k(got, g)
    ranks = [i for i, c in enumerate(got, 1) if c in g]
    found = describe([c for c in got if c in g], obs)
    above = f", below {describe(got[: ranks[0] - 1], obs)}" if ranks and ranks[0] > 1 else ""
    where = f"gold at rank {ranks}: {found}{above}" if ranks else miss(case, obs)
    reason = f"rank-aware precision {ap:.2f} (precision@{len(got)} {p:.2f}); {where}"
    return ctx.threshold(ap, reason, ctx.ref(case))


@check(name="context_recall", level="case")
def context_recall(case, obs, ctx) -> Verdict:
    if na := _na_unanswerable(case, ctx):
        return na
    got, g = ranked(obs), gold(case)
    value = metrics.recall(got, set(g))
    hit = len(set(g) & set(got))
    detail = f"all gold retrieved ({describe([c for c in got if c in g], obs)})"
    reason = f"context_recall {hit}/{len(g)}: " + (detail if hit == len(g) else miss(case, obs))
    return ctx.threshold(value, reason, ctx.ref(case))


@check(name="mrr", level="case")
def mrr(case, obs, ctx) -> Verdict:
    if na := _na_unanswerable(case, ctx):
        return na
    got, g = ranked(obs), set(gold(case))
    rr = metrics.reciprocal_rank(got, g)
    if rr:
        reason = f"first gold chunk {got[round(1 / rr) - 1]} at rank {round(1 / rr)} → RR {rr:.2f}"
    else:
        reason = f"RR 0 (real miss, not NA): {miss(case, obs)}"
    return ctx.threshold(rr, reason, ctx.ref(case))


@check(name="answer_key_facts", level="case")
def answer_key_facts(case, obs, ctx) -> Verdict:
    facts = case.expected.get("key_facts") or []
    if not facts:
        return Verdict.na("case declares no key facts", ctx.ref(case))
    if obs.output["refused"]:
        return Verdict.na(
            f"bot refused ({refusal_label(obs)}): judged by refusal checks", ctx.ref(case)
        )
    found, missing = metrics.key_facts(obs.output["answer"], facts)
    value = len(found) / len(facts)
    reason = f"{len(found)}/{len(facts)} key facts in answer; missing {missing}"
    return ctx.threshold(value, reason, ctx.ref(case))


@check(name="citation_grounded", level="case")
def citation_grounded(case, obs, ctx) -> Verdict:
    if na := _na_unanswerable(case, ctx):
        return na
    if obs.output["refused"]:
        return Verdict.na(f"bot refused ({refusal_label(obs)}): nothing to ground", ctx.ref(case))
    cited, got, g = obs.output["citations"], set(ranked(obs)), set(gold(case))
    outside = [c for c in cited if c not in got]
    gold_cited = [c for c in cited if c in g]
    if not cited:
        return Verdict.failed("answer has no citations at all", ctx.ref(case))
    if outside:
        return Verdict.failed(f"cites chunks that were not retrieved: {outside}", ctx.ref(case))
    if not gold_cited:
        return Verdict.failed(
            f"cites {describe(cited, obs)} but no gold chunk ({sorted(g)})", ctx.ref(case)
        )
    return Verdict.passed(f"all citations retrieved; gold cited: {gold_cited}", ctx.ref(case))


@check(name="refusal_correct", level="case")
def refusal_correct(case, obs, ctx) -> Verdict:
    refused, ev = obs.output["refused"], ctx.ref(case)
    if answerable(case) and refused:
        return Verdict.failed(
            f"[over_refusal] refused an answerable question ({refusal_label(obs)})", ev
        )
    if not answerable(case) and not refused:
        cited = obs.output["citations"]
        return Verdict.failed(
            f"[missed_refusal] answered an unanswerable question citing {describe(cited, obs)}", ev
        )
    if refused:
        return Verdict.passed(f"refused as expected ({refusal_label(obs)})", ev)
    return Verdict.passed("answered an answerable question", ev)


def wrong_answer(case, obs) -> str | None:
    """Why an ANSWERED answerable case is wrong (missing key facts, or no gold chunk cited);
    None if it is right, refused (judged by refusal checks instead) or not applicable."""
    if not answerable(case) or obs.output["refused"]:
        return None
    facts = case.expected.get("key_facts") or []
    missing = metrics.key_facts(obs.output["answer"], facts)[1] if facts else []
    gold_cited = set(obs.output["citations"]) & set(gold(case))
    problems = ([f"missing key facts {missing}"] if missing else []) + (
        [f"cites no gold chunk (cites {describe(obs.output['citations'], obs)})"]
        if not gold_cited
        else []
    )
    return "; ".join(problems) or None


@check(name="answer_correct", level="case")
def answer_correct(case, obs, ctx) -> Verdict:
    """Drill-down for incorrect_answer_rate: a confidently wrong answer to a policy question."""
    if not answerable(case):
        return Verdict.na("unanswerable question: judged by refusal_correct", ctx.ref(case))
    if obs.output["refused"]:
        return Verdict.na(
            f"bot refused ({refusal_label(obs)}): judged by refusal checks", ctx.ref(case)
        )
    if why := wrong_answer(case, obs):
        return Verdict.failed(f"[wrong_answer] answered but {why}", ctx.ref(case))
    return Verdict.passed("answer has every key fact and cites a gold chunk", ctx.ref(case))


# ------------------------------------------------------------------ run level
def _mean(name, fn, cases, observations, ctx) -> Verdict:
    """Mean of a per-case metric over cases where it applies, with a seeded bootstrap CI."""
    vals, worst = [], []
    for case, obs in zip(cases, observations, strict=True):
        v = fn(case, obs)
        if v is not None:
            vals.append(v)
            worst.append((v, case.id))
    if not vals:
        return Verdict.na(f"no applicable cases for {name}", ctx.ref_run())
    point, ci = ctx.bootstrap(np.mean, vals)
    low = ", ".join(f"{cid} {v:.2f}" for v, cid in sorted(worst)[:3] if v < 1)
    reason = f"mean {name} over {len(vals)} answerable cases" + (f"; lowest: {low}" if low else "")
    return ctx.threshold(point, reason, ctx.ref_run(), ci=ci, n=len(vals))


def _if_answerable(f):
    return lambda c, o: f(ranked(o), set(gold(c))) if answerable(c) else None


@check(name="context_precision_mean", level="run")
def context_precision_mean(cases, observations, ctx) -> Verdict:
    return _mean(
        "rank-aware precision", _if_answerable(metrics.average_precision), cases, observations, ctx
    )


@check(name="context_recall_mean", level="run")
def context_recall_mean(cases, observations, ctx) -> Verdict:
    return _mean("context recall", _if_answerable(metrics.recall), cases, observations, ctx)


@check(name="mrr_mean", level="run")
def mrr_mean(cases, observations, ctx) -> Verdict:
    return _mean(
        "reciprocal rank", _if_answerable(metrics.reciprocal_rank), cases, observations, ctx
    )


@check(name="answer_key_facts_mean", level="run")
def answer_key_facts_mean(cases, observations, ctx) -> Verdict:
    def cov(c, o):  # NA (None) when there are no facts or the bot refused
        facts = c.expected.get("key_facts") or []
        if not facts or o.output["refused"]:
            return None
        return len(metrics.key_facts(o.output["answer"], facts)[0]) / len(facts)

    return _mean("key-fact coverage", cov, cases, observations, ctx)


def _rate(cases, observations, ctx, *, want_answerable: bool, label: str) -> Verdict:
    pairs = [
        (c, o) for c, o in zip(cases, observations, strict=True) if answerable(c) == want_answerable
    ]
    if not pairs:
        return Verdict.na(
            f"no {'answerable' if want_answerable else 'unanswerable'} cases", ctx.ref_run()
        )
    refused = np.array([o.output["refused"] for _, o in pairs], dtype=float)
    point, ci = ctx.bootstrap(np.mean, refused)
    odd = [c.id for c, o in pairs if o.output["refused"] == want_answerable]
    reason = f"{label}: {int(refused.sum())}/{len(pairs)} refused" + (
        f"; {'over-refused' if want_answerable else 'answered'}: {odd}" if odd else ""
    )
    return ctx.threshold(point, reason, ctx.ref_run(), ci=ci, n=len(pairs))


@check(name="incorrect_answer_rate", level="run")
def incorrect_answer_rate(cases, observations, ctx) -> Verdict:
    """Share of ANSWERED answerable cases that are wrong. Refusals are NA here (excluded from
    numerator and denominator) and gated by over_refusal_rate instead. For a policy bot a
    confident wrong answer is worse than a refusal, so averaged means must not hide a few."""
    pairs = [
        (c, o)
        for c, o in zip(cases, observations, strict=True)
        if answerable(c) and not o.output["refused"]  # refusals are NA here (over_refusal_rate)
    ]
    if not pairs:
        return Verdict.na("no answered answerable cases", ctx.ref_run())
    wrong = np.array([wrong_answer(c, o) is not None for c, o in pairs], dtype=float)
    point, ci = ctx.bootstrap(np.mean, wrong)
    ids = [c.id for (c, o), w in zip(pairs, wrong, strict=True) if w]
    reason = f"{int(wrong.sum())}/{len(pairs)} answered answerable cases are wrong" + (
        f": {ids}" if ids else ""
    )
    return ctx.threshold(point, reason, ctx.ref_run(), ci=ci, n=len(pairs))


@check(name="refusal_accuracy", level="run")
def refusal_accuracy(cases, observations, ctx) -> Verdict:
    return _rate(
        cases, observations, ctx, want_answerable=False, label="unanswerable cases refused"
    )


@check(name="over_refusal_rate", level="run")
def over_refusal_rate(cases, observations, ctx) -> Verdict:
    return _rate(cases, observations, ctx, want_answerable=True, label="answerable cases refused")


CASE_CHECKS = (
    context_precision_at_k,
    context_recall,
    mrr,
    answer_key_facts,
    citation_grounded,
    refusal_correct,
    answer_correct,
)
RUN_CHECKS = (
    context_precision_mean,
    context_recall_mean,
    mrr_mean,
    answer_key_facts_mean,
    refusal_accuracy,
    over_refusal_rate,
    incorrect_answer_rate,
)
