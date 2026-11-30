"""run(published_set, plugin, target, thresholds) → every Result, run metrics and the Decision.

The runner is the only place exceptions are caught: a raising connector or check becomes an
`error` Verdict, which decide.py counts as fail. Latency/TTFT p50/p95 are computed for every
run; they become gated run-level checks when the thresholds YAML names them."""

import json
import math
import os
import random
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sqlalchemy import Engine
from sqlmodel import Session

from common import outbound
from evalcore import db, decide, llm, registry, stats, testsets
from evalcore.db import Result, Run
from evalcore.models import Case, Observation, TargetConfig, TestSet, Verdict
from evalcore.plugin_api import BUILTIN_METRICS, Check, CheckContext, Plugin


def default_seed() -> int:
    return int(os.environ.get("EVAL_SEED", "42"))


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)


@dataclass
class RunOutcome:
    run: Run
    results: list[Result]
    decision: decide.Decision
    metrics: dict[str, Any]
    testset: TestSet


# --------------------------------------------------------------------------- helpers
def _result(run_id: str, name: str, level: str, case_id: str | None, v: Verdict, obs=None):
    return Result(
        run_id=run_id,
        check_name=name,
        level=level,
        case_id=case_id,
        status=v.status,
        reason=v.reason,
        evidence=v.evidence,
        value=v.value,
        ci_low=v.ci[0] if v.ci else None,
        ci_high=v.ci[1] if v.ci else None,
        low_confidence=v.low_confidence,
        raw_json=obs.model_dump_json() if obs is not None else None,
        data_json=json.dumps(v.data) if v.data is not None else None,
    )


def _invoke(plugin: Plugin, case: Case, target: TargetConfig) -> Observation:
    try:
        obs = plugin.connector.invoke(case, target)
        if not isinstance(obs, Observation):
            raise TypeError(f"connector returned {type(obs).__name__}, not Observation")
        for field in ("latency_ms", "ttft_ms"):
            x = getattr(obs, field)
            if x is not None and (not math.isfinite(x) or x < 0):
                raise ValueError(f"connector reported invalid {field}={x!r}")
        if obs.error:
            raise RuntimeError(f"connector set error: {obs.error}")
        obs.model_dump_json()  # the observation is stored as evidence: it must serialise
        return obs
    except Exception as exc:  # crash → recorded, never swallowed
        return Observation(error=f"{type(exc).__name__}: {exc}")


def _evaluate(chk: Check, subject: Any, observed: Any, ctx: CheckContext, evidence: str) -> Verdict:
    try:
        v = chk.evaluate(subject, observed, ctx)
    except Exception as exc:
        return Verdict.error(f"check {chk.name!r} raised {type(exc).__name__}: {exc}", evidence)
    if not isinstance(v, Verdict):
        return Verdict.error(
            f"check {chk.name!r} returned {type(v).__name__}, not Verdict", evidence
        )
    try:  # re-validate: model_copy/model_construct can bypass the honesty rules
        return Verdict.model_validate(v.model_dump())
    except ValueError as exc:
        return Verdict.error(f"check {chk.name!r} returned an invalid Verdict: {exc}", evidence)


def run_metrics(observations: list[Observation]) -> dict[str, Any]:
    """p50/p95 of latency and TTFT over successful observations (None when no samples)."""
    out: dict[str, Any] = {}
    for field in ("latency_ms", "ttft_ms"):
        xs = [getattr(o, field) for o in observations if getattr(o, field) is not None]
        pct = stats.percentiles(xs, [50, 95])
        out[field] = None if pct is None else {"p50": pct[50], "p95": pct[95], "n": len(xs)}
    return out


def _builtin_verdict(name: str, observations: list[Observation], ctx: CheckContext) -> Verdict:
    field, p = BUILTIN_METRICS[name]
    xs = [getattr(o, field) for o in observations if getattr(o, field) is not None]
    if not xs:
        return Verdict.na(f"no {field} samples (target did not report it)", ctx.ref_run())
    pct = stats.percentiles(xs, [50, 95])
    _, ci = ctx.bootstrap(lambda a: np.percentile(a, p), xs)
    unit = field.removesuffix("_ms")
    reason = f"{unit} p50={pct[50]:.1f}ms p95={pct[95]:.1f}ms over n={len(xs)}"
    v = ctx.threshold(pct[p], reason, ctx.ref_run(), ci=ci, n=len(xs))
    return v.model_copy(update={"data": {"distribution": _distribution(xs, pct)}})


MAX_SAMPLES = 1000  # keeps Verdict.data far below its cap: display data never changes a status


def _distribution(xs: list[float], pct: dict) -> dict[str, Any]:
    """Sorted samples for display; above MAX_SAMPLES, evenly spaced order statistics
    (labelled), so the chart keeps its shape. p50/p95 are always from every sample."""
    ys = sorted(xs)
    shown = ys
    if len(ys) > MAX_SAMPLES:
        idx = np.linspace(0, len(ys) - 1, MAX_SAMPLES).round().astype(int)
        shown = [ys[i] for i in idx]
    return {
        "unit": "ms",
        "p50": pct[50],
        "p95": pct[95],
        "n": len(ys),
        "downsampled": len(shown) < len(ys),
        "samples": shown,
    }


# --------------------------------------------------------------------------- run
# Seeding and LLM-usage tracking are process-wide, so runs are serialised (the API runs
# handlers in a threadpool). Runs are synchronous anyway; this keeps them independent.
_RUN_LOCK = threading.Lock()


def run(*args: Any, **kwargs: Any) -> "RunOutcome":
    """See _run. Holds the process-wide run lock."""
    with _RUN_LOCK:
        try:
            return _run(*args, **kwargs)
        finally:
            llm.end_run()


def _run(
    testset: TestSet,
    plugin: Plugin,
    target: TargetConfig,
    thresholds: dict[str, dict[str, Any]],
    *,
    seed: int | None = None,
    run_id: str | None = None,
) -> RunOutcome:
    testsets.verify(testset)  # published, untampered sets only
    if testset.plugin != plugin.name:
        raise ValueError(f"test set {testset.name} is for plugin {testset.plugin!r}")
    seed = default_seed() if seed is None else seed
    seed_everything(seed)
    llm.start_run(seed)
    run_id = run_id or uuid.uuid4().hex[:12]
    meta = {"plugin": plugin.name, "plugin_version": plugin.version, "seed": seed}
    rec = Run(
        id=run_id,
        plugin=plugin.name,
        plugin_version=plugin.version,
        testset_name=testset.name,
        testset_version=testset.version or 0,
        testset_checksum=testset.checksum or "",
        target_url=target.url,
        target_version=target.version,
        config_hash=decide.config_hash(thresholds, meta),
        seed=seed,
        started_at=datetime.now(UTC),
    )

    def ctx_for(name: str) -> CheckContext:
        return CheckContext(run_id, name, thresholds.get(name), seed)

    observed: dict[str, Observation] = {}
    results: list[Result] = []
    for case in testset.cases:
        obs = _invoke(plugin, case, target)
        observed[case.id] = obs
        if obs.error:
            v = Verdict.error(
                f"connector {plugin.connector.name!r} failed: {obs.error}",
                f"run/{run_id}/case/{case.id}",
            )
            results.append(_result(run_id, decide.CONNECTOR_CHECK, "case", case.id, v, obs))

    ok_cases = [c for c in testset.cases if not observed[c.id].error]
    ok_obs = [observed[c.id] for c in ok_cases]
    for chk in plugin.checks:
        ctx = ctx_for(chk.name)
        if chk.level == "case":
            for case in testset.cases:
                obs, ev = observed[case.id], ctx.ref(case)
                if obs.error:
                    v = Verdict.error("not evaluated: connector failed for this case", ev)
                else:
                    v = _evaluate(chk, case, obs, ctx, ev)
                results.append(_result(run_id, chk.name, "case", case.id, v, obs))
        else:
            v = _evaluate(chk, ok_cases, ok_obs, ctx, ctx.ref_run())
            results.append(_result(run_id, chk.name, "run", None, v))

    gated = [m for m in BUILTIN_METRICS if m in thresholds]
    for name in gated:
        ctx = ctx_for(name)
        v = _evaluate(_Builtin(name), ok_cases, ok_obs, ctx, ctx.ref_run())
        results.append(_result(run_id, name, "run", None, v))

    levels = {c.name: c.level for c in plugin.checks} | {m: "run" for m in gated}
    decision = decide.decide(results, thresholds, levels, seed=seed)
    metrics = run_metrics(ok_obs)
    rec.certified = decision.certified
    rec.decision_json = decision.model_dump_json()
    rec.metrics_json = json.dumps(metrics)
    rec.llm_model = ",".join(llm.used_models()) or None
    rec.finished_at = datetime.now(UTC)
    return RunOutcome(rec, results, decision, metrics, testset)


class _Builtin(Check):
    level = "run"

    def __init__(self, name: str):
        self.name = name

    def evaluate(self, subject, observed, ctx):
        return _builtin_verdict(self.name, observed, ctx)


def save(engine: Engine, outcome: RunOutcome) -> None:
    """Persist the test set (once), the run and every result in one transaction."""
    with Session(engine, expire_on_commit=False) as s:
        db.add_testset(s, outcome.testset)
        s.add(outcome.run)
        s.flush()
        s.add_all(outcome.results)
        s.commit()


class ConfigError(Exception):
    """The run could not start: unknown plugin, unpublished/tampered set, bad thresholds."""


def execute(
    engine: Engine,
    *,
    plugin: str,
    set_ref: str,
    target: TargetConfig,
    thresholds_path: str | None = None,
    seed: int | None = None,
) -> RunOutcome:
    """Resolve plugin + published set + thresholds, run, persist. Used by the CLI and API."""
    try:
        plug = registry.get_plugin(plugin)
        name, version = testsets.parse_ref(set_ref)
        ts = testsets.load_published(name, version)
        th = decide.load_thresholds(thresholds_path or decide.default_path(plugin))
        if ts.plugin != plug.name:
            raise ValueError(f"test set {ts.name} is for plugin {ts.plugin!r}, not {plugin!r}")
        db.check_testset(engine, ts)  # second witness: the DB copy must agree before we run
    except (
        registry.PluginNotFound,
        testsets.TestSetError,
        decide.ThresholdError,
        db.ChecksumConflict,
        ValueError,
    ) as e:
        raise ConfigError(str(e)) from e
    key = os.environ.get("EVAL_TARGET_SERVICE_KEY") or os.environ.get("SERVICE_KEY")
    if key and outbound.internal_host(target.url):  # our own services only, never third parties
        target = target.model_copy(update={"headers": {**target.headers, "X-Service-Key": key}})
    outcome = run(ts, plug, target, th, seed=seed)
    save(engine, outcome)
    return outcome
