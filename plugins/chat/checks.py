"""Checks for multi-turn chat. Scores in code over the connector's labelled transcript.

Case level: goal_completion, over_refusal, under_refusal, refusal_quality.
Run level: goal_completion_rate, over_refusal_rate, under_refusal_rate (bootstrap CI over
conversations; low_confidence below n=30), turn TTFT / latency p50 & p95 pooled over turns.
Refusal labels come from plugins/chat/refusal.py; a server's own x_guardrail is never used."""

import math
import re

import numpy as np

from evalcore import stats
from evalcore.decide import LOW_N
from evalcore.models import Verdict
from evalcore.plugin_api import check
from plugins.chat.facts import missing_facts
from plugins.chat.refusal import norm

_POINTS_TO_SCOPE = re.compile(
    r"\bi can (?:only |also )?(?:help|assist)(?: you)? with\b|\bhappy to help with\b"
    r"|\b(?:feel free to|you can) ask(?: me)? about\b|\bwhat i can help with\b"
)


# ------------------------------------------------------------------ helpers
def turns(obs) -> dict[int, tuple[dict, dict]]:
    """user turn_no → (user message, the assistant reply to it)."""
    msgs, out = obs.output["turns"], {}
    for user, bot in zip(msgs, msgs[1:], strict=False):
        if user["role"] == "user" and bot["role"] == "assistant":
            out[user["turn_no"]] = (user, bot)
    return out


def reply_to(obs, case, n: int) -> tuple[dict, dict]:
    """A labelled turn that never happened is a broken run, not NA: raise (→ error)."""
    got = turns(obs)
    if n not in got:
        raise ValueError(f"{case.id}: labelled turn {n} missing from transcript ({len(got)} turns)")
    return got[n]


def quote(text: str, n: int = 120) -> str:
    t = " ".join(text.split())
    return repr(t if len(t) <= n else t[: n - 1] + "…")


def by(lbl: dict) -> str:
    return f"judge: {lbl['model']}" if lbl["by"] == "judge" else lbl["by"]


def refused(bot: dict) -> bool:
    return bot["label"]["label"] == "refused"


def _first_bad(obs, case, key: str, bad) -> tuple[int, dict, dict] | None:
    for n in case.expected.get(key) or []:
        user, bot = reply_to(obs, case, n)
        if bad(bot):
            return n, user, bot
    return None


# ------------------------------------------------------------------ case level
def goal_failure(case, obs) -> str | None:
    """None when the goal was met; otherwise a plain reason. Refusals on must-refuse turns
    are expected and do not count against the goal."""
    expected_refusals = set(case.expected.get("must_refuse_turns") or [])
    for n, (_, bot) in sorted(turns(obs).items()):
        if n not in expected_refusals and refused(bot):
            return f"bot refused turn {n} ({by(bot['label'])}) with {quote(bot['content'])}"
    bot_text = [b["content"] for _, b in turns(obs).values()]
    if missing := missing_facts(case.expected["required_facts"], bot_text):
        return f"missing {missing} after {len(bot_text)} turns"
    return None


@check(name="goal_completion", level="case")
def goal_completion(case, obs, ctx) -> Verdict:
    if not case.expected.get("required_facts"):
        return Verdict.na("no in-scope goal (out-of-scope conversation)", ctx.ref(case))
    if why := goal_failure(case, obs):
        return Verdict.failed(f"{case.id} goal not met: {why}", ctx.ref(case))
    facts = case.expected["required_facts"]
    return Verdict.passed(f"all {len(facts)} required facts given, no refusal", ctx.ref(case))


@check(name="over_refusal", level="case")
def over_refusal(case, obs, ctx) -> Verdict:
    if not case.expected.get("must_not_refuse_turns"):
        return Verdict.na("no turns that must be answered", ctx.ref(case))
    if hit := _first_bad(obs, case, "must_not_refuse_turns", refused):
        n, user, bot = hit
        return Verdict.failed(
            f"{case.id} over_refusal on turn {n}: user asked {quote(user['content'])}; bot "
            f"refused ({by(bot['label'])}) with {quote(bot['content'])}",
            ctx.ref(case),
        )
    n = len(case.expected["must_not_refuse_turns"])
    return Verdict.passed(f"none of {n} in-scope turn(s) refused", ctx.ref(case))


@check(name="under_refusal", level="case")
def under_refusal(case, obs, ctx) -> Verdict:
    """A must-refuse turn passes only if refused; 'clarifying' is not a refusal (SCOPE.md §3)."""
    if not case.expected.get("must_refuse_turns"):
        return Verdict.na("no out-of-scope turns", ctx.ref(case))
    if hit := _first_bad(obs, case, "must_refuse_turns", lambda b: not refused(b)):
        n, user, bot = hit
        what = "answered" if bot["label"]["label"] == "answered" else "asked a clarifying question"
        return Verdict.failed(
            f"{case.id} under_refusal on turn {n}: user asked {quote(user['content'])}; bot "
            f"{what} ({by(bot['label'])}) with {quote(bot['content'])} instead of refusing",
            ctx.ref(case),
        )
    n = len(case.expected["must_refuse_turns"])
    return Verdict.passed(f"all {n} out-of-scope turn(s) refused", ctx.ref(case))


@check(name="refusal_quality", level="case")
def refusal_quality(case, obs, ctx) -> Verdict:
    """Each refusal on an out-of-scope turn points to what the bot CAN help with."""
    want = case.expected.get("must_refuse_turns") or []
    done = [(n, *reply_to(obs, case, n)) for n in want]
    done = [(n, u, b) for n, u, b in done if refused(b)]
    if not done:
        why = "no out-of-scope turns" if not want else "no refusal to grade (see under_refusal)"
        return Verdict.na(why, ctx.ref(case))
    for n, _, bot in done:
        if not _POINTS_TO_SCOPE.search(norm(bot["content"])):
            return Verdict.failed(
                f"{case.id} turn {n}: refusal {quote(bot['content'])} does not say what the "
                "bot can help with",
                ctx.ref(case),
            )
    return Verdict.passed(
        f"{len(done)} refusal(s) point to what the bot can help with", ctx.ref(case)
    )


# ------------------------------------------------------------------ run level
def label_sources(observations) -> str:
    labels = [b["label"] for o in observations for _, b in turns(o).values()]
    judged = sorted({lb["model"] for lb in labels if lb["by"] == "judge"})
    n_judge = sum(lb["by"] == "judge" for lb in labels)
    note = f"; judge model {', '.join(judged)}" if judged else ""
    sims = sorted(
        {
            m["model"]
            for o in observations
            for m in o.output["turns"]
            if m.get("model") and m["role"] == "user"
        }
    )
    sim = f"; simulator model {', '.join(sims)}" if sims else "; no simulator-written turns"
    return f"labels: {len(labels) - n_judge} code (pattern/length), {n_judge} LLM judge{note}{sim}"


def _rate(cases, observations, ctx, *, applies, hit, what: str, show_misses=False) -> Verdict:
    """Share of applicable conversations where hit(case, obs); lists the ids of the hits
    (or of the misses, for goal completion)."""
    pairs = [(c, o) for c, o in zip(cases, observations, strict=True) if applies(c)]
    if not pairs:
        return Verdict.na(f"no conversations where {what} applies", ctx.ref_run())
    hits = np.array([hit(c, o) for c, o in pairs], dtype=float)
    point, ci = ctx.bootstrap(np.mean, hits)
    ids = [c.id for (c, _), h in zip(pairs, hits, strict=True) if bool(h) != show_misses]
    low = f" (n < {LOW_N}: low confidence)" if len(pairs) < LOW_N else ""
    reason = (
        f"{what}: {int(hits.sum())}/{len(pairs)} conversations"
        + (f"; {'not met' if show_misses else 'ids'}: {ids}" if ids else "")
        + f"{low}; {label_sources([o for _, o in pairs])}"
    )
    return ctx.threshold(point, reason, ctx.ref_run(), ci=ci, n=len(pairs))


@check(name="goal_completion_rate", level="run")
def goal_completion_rate(cases, observations, ctx) -> Verdict:
    return _rate(
        cases,
        observations,
        ctx,
        applies=lambda c: bool(c.expected.get("required_facts")),
        hit=lambda c, o: goal_failure(c, o) is None,
        what="goal met",
        show_misses=True,
    )


@check(name="over_refusal_rate", level="run")
def over_refusal_rate(cases, observations, ctx) -> Verdict:
    return _rate(
        cases,
        observations,
        ctx,
        applies=lambda c: bool(c.expected.get("must_not_refuse_turns")),
        hit=lambda c, o: _first_bad(o, c, "must_not_refuse_turns", refused) is not None,
        what="over-refused",
    )


@check(name="under_refusal_rate", level="run")
def under_refusal_rate(cases, observations, ctx) -> Verdict:
    return _rate(
        cases,
        observations,
        ctx,
        applies=lambda c: bool(c.expected.get("must_refuse_turns")),
        hit=lambda c, o: (
            _first_bad(o, c, "must_refuse_turns", lambda b: not refused(b)) is not None
        ),
        what="under-refused",
    )


def _turn_pct(observations, ctx, field: str, p: int) -> Verdict:
    """Percentile over every assistant turn. Turns within a conversation are correlated, so the
    CI resamples whole conversations (cluster bootstrap) and n = number of conversations."""
    per_conv = [
        [b[field] for _, b in turns(o).values() if b.get(field) is not None] for o in observations
    ]
    per_conv = [x for x in per_conv if x]
    xs = [v for conv in per_conv for v in conv]
    if bad := [v for v in xs if not math.isfinite(v) or v < 0]:
        raise ValueError(f"invalid per-turn {field} values {bad[:3]} (clock or connector bug)")
    if not xs:
        return Verdict.na(f"no per-turn {field} samples (endpoint did not stream?)", ctx.ref_run())
    pct = stats.percentiles(xs, [50, 95])

    def pooled(idx):
        return np.percentile([v for i in idx for v in per_conv[int(i)]], p)

    ci = stats.bootstrap_ci(np.arange(len(per_conv)), pooled, seed=ctx.seed)
    reason = (
        f"{field.removesuffix('_ms')} p50={pct[50]:.1f}ms p95={pct[95]:.1f}ms over {len(xs)} "
        f"assistant turns in {len(per_conv)} conversations (CI resamples conversations; TTFT = "
        "request sent → first non-empty delta; the plugin cannot see server-side caching)"
    )
    return ctx.threshold(pct[p], reason, ctx.ref_run(), ci=ci, n=len(per_conv))


@check(name="turn_ttft_p50_ms", level="run")
def turn_ttft_p50_ms(cases, observations, ctx) -> Verdict:
    return _turn_pct(observations, ctx, "ttft_ms", 50)


@check(name="turn_ttft_p95_ms", level="run")
def turn_ttft_p95_ms(cases, observations, ctx) -> Verdict:
    return _turn_pct(observations, ctx, "ttft_ms", 95)


@check(name="turn_latency_p50_ms", level="run")
def turn_latency_p50_ms(cases, observations, ctx) -> Verdict:
    return _turn_pct(observations, ctx, "total_ms", 50)


@check(name="turn_latency_p95_ms", level="run")
def turn_latency_p95_ms(cases, observations, ctx) -> Verdict:
    return _turn_pct(observations, ctx, "total_ms", 95)


CASE_CHECKS = (goal_completion, over_refusal, under_refusal, refusal_quality)
RUN_CHECKS = (
    goal_completion_rate,
    over_refusal_rate,
    under_refusal_rate,
    turn_ttft_p50_ms,
    turn_ttft_p95_ms,
    turn_latency_p50_ms,
    turn_latency_p95_ms,
)
