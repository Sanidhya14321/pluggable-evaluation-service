"""Adversarial tests for the evaluation core: hostile plugins, NA-vs-0, error propagation,
determinism, exact-threshold boundaries, latency with no samples, tampered test sets.

Every numeric expectation is computed by hand in a comment next to the assertion."""

import json
import os
import stat

import numpy as np
import pytest
from sqlmodel import Session, select

from evalcore import db, decide, report, runner, testsets
from evalcore.models import Case, Observation, TargetConfig, Verdict
from evalcore.plugin_api import Plugin, check
from tests import fakes

TARGET = TargetConfig(url="http://fake", version="t1")
TH = {"x_positive": {"min_pass_rate": 1.0}}


# --------------------------------------------------------------------------- helpers
def _set(publish_set, xs, name="adv", **extra):
    cases = [Case(id=f"c{i}", input={"x": x, **extra}) for i, x in enumerate(xs)]
    return publish_set(name, "fake", cases)


def _cases(publish_set, inputs, name="adv"):
    return publish_set(name, "fake", [Case(id=f"c{i}", input=d) for i, d in enumerate(inputs)])


def _summary(out, name):
    return next(c for c in out.decision.checks if c.name == name)


def _rows(out, name):
    return [r for r in out.results if r.check_name == name]


def _key(out):
    return [(r.check_name, r.case_id, r.status, r.value, r.reason) for r in out.results]


class _ObjConnector:
    """Connector returning an arbitrary object instead of an Observation."""

    name = "bad"

    def __init__(self, ret):
        self.ret = ret

    def invoke(self, case, target):
        return self.ret


class _NaNLatencyConnector:
    name = "nan_latency"

    def invoke(self, case, target):
        return Observation(output=case.input.get("x"), raw={}, latency_ms=float("nan"))


# Run-level checks with hostile behaviour --------------------------------------------
_seen: dict = {}


@check(name="record_run", level="run")
def record_run(cases, observations, ctx) -> Verdict:
    _seen["cases"], _seen["obs"] = list(cases), list(observations)
    if not observations:
        return Verdict.na("no observations", ctx.ref_run())
    return Verdict.passed("had observations", ctx.ref_run())


@check(name="max_of_empty", level="run")
def max_of_empty(cases, observations, ctx) -> Verdict:
    best = max(o.output for o in observations)  # ValueError on an empty sequence
    return ctx.threshold(float(best), "max x", ctx.ref_run())


@check(name="returns_dict", level="run")
def returns_dict(cases, observations, ctx):
    return {"status": "pass", "reason": "looks like a verdict", "evidence": "x"}


@check(name="returns_none", level="run")
def returns_none(cases, observations, ctx):
    return None


@check(name="returns_float_case", level="case")
def returns_float_case(case, obs, ctx):
    return 0.0


@check(name="nan_run", level="run")
def nan_run(cases, observations, ctx) -> Verdict:
    return ctx.threshold(float("nan"), "nan metric", ctx.ref_run())


@check(name="nan_case", level="case")
def nan_case(case, obs, ctx) -> Verdict:
    return ctx.threshold(float("nan"), "nan metric", ctx.ref(case))


@check(name="inf_run", level="run")
def inf_run(cases, observations, ctx) -> Verdict:
    return ctx.threshold(float("inf"), "inf metric", ctx.ref_run())


@check(name="na_case", level="case")
def na_case(case, obs, ctx) -> Verdict:
    return Verdict.na("never applies", ctx.ref(case))


# =========================================================================== run-level, empty obs
def test_run_level_check_receives_empty_lists_when_every_connector_call_fails(publish_set):
    ts = _set(publish_set, [1, 2])
    plug = Plugin("fake", "0", fakes.FakeConnector({"c0", "c1"}), (record_run,))
    out = runner.run(ts, plug, TARGET, {"record_run": {}}, seed=42)
    assert _seen["cases"] == [] and _seen["obs"] == []
    (r,) = _rows(out, "record_run")
    assert r.status == "na" and r.value is None
    s = _summary(out, "record_run")
    assert s.status == "na" and s.value is None and s.n == 0
    # two connector errors (c0, c1) → __connector__ summary is error → not certified
    conn = _summary(out, decide.CONNECTOR_CHECK)
    assert conn.status == "error" and conn.n == 2
    assert not out.decision.certified


def test_run_level_check_that_crashes_on_empty_input_is_error(publish_set):
    ts = _set(publish_set, [1])
    plug = Plugin("fake", "0", fakes.FakeConnector({"c0"}), (max_of_empty,))
    out = runner.run(ts, plug, TARGET, {"max_of_empty": {"min": 0}}, seed=42)
    (r,) = _rows(out, "max_of_empty")
    assert r.status == "error" and r.value is None and "ValueError" in r.reason
    assert _summary(out, "max_of_empty").value is None
    assert not out.decision.certified


def test_run_level_x_sum_with_all_x_missing_is_na_not_zero(publish_set):
    # all cases have x=None → x_sum has nothing to add → NA, never sum([]) == 0
    ts = _set(publish_set, [None, None, None])
    plug = fakes.make(fakes.x_sum)
    out = runner.run(ts, plug, TARGET, {"x_sum": {"min": 0}}, seed=42)
    (r,) = _rows(out, "x_sum")
    assert r.status == "na" and r.value is None and r.value != 0
    s = _summary(out, "x_sum")
    assert s.status == "na" and s.value is None and s.ci is None
    assert not out.decision.certified  # nothing required passed


# =========================================================================== non-Verdict returns
@pytest.mark.parametrize("chk", [returns_dict, returns_none])
def test_run_level_check_returning_non_verdict_is_error(publish_set, chk):
    ts = _set(publish_set, [1, 2])
    th = {**TH, chk.name: {"required": True}}
    out = runner.run(ts, fakes.make(fakes.x_positive, chk), TARGET, th, seed=42)
    (r,) = _rows(out, chk.name)
    assert r.status == "error" and r.value is None
    assert "not Verdict" in r.reason
    assert _summary(out, chk.name).status == "error"
    assert not out.decision.certified


def test_case_level_check_returning_float_zero_is_error_not_a_score(publish_set):
    ts = _set(publish_set, [1, 2])
    out = runner.run(ts, fakes.make(returns_float_case), TARGET, {}, seed=42)
    rows = _rows(out, "returns_float_case")
    assert [r.status for r in rows] == ["error", "error"]
    assert all(r.value is None for r in rows)
    assert not out.decision.certified


@pytest.mark.parametrize("ret", [None, {"output": 1}, "ok", 0])
def test_connector_returning_non_observation_is_error(publish_set, ret):
    ts = _set(publish_set, [1, 2])
    plug = Plugin("fake", "0", _ObjConnector(ret), (fakes.x_positive,))
    out = runner.run(ts, plug, TARGET, TH, seed=42)
    conn = _rows(out, decide.CONNECTOR_CHECK)
    assert len(conn) == 2 and all(r.status == "error" for r in conn)
    assert all("not Observation" in r.reason for r in conn)
    # the check is not evaluated on a broken observation: error, value None
    xs = _rows(out, "x_positive")
    assert [r.status for r in xs] == ["error", "error"] and all(r.value is None for r in xs)
    assert not out.decision.certified


# =========================================================================== NaN through threshold
def test_run_level_nan_through_ctx_threshold_is_error_with_value_none(publish_set):
    ts = _set(publish_set, [1, 2])
    th = {**TH, "nan_run": {"min": 0.5}}
    out = runner.run(ts, fakes.make(fakes.x_positive, nan_run), TARGET, th, seed=42)
    (r,) = _rows(out, "nan_run")
    assert r.status == "error" and r.value is None and r.ci_low is None
    assert "NaN" in r.reason
    s = _summary(out, "nan_run")
    assert s.status == "error" and s.value is None
    assert not out.decision.certified


def test_case_level_nan_through_ctx_threshold_is_error_per_case(publish_set):
    ts = _set(publish_set, [1, 2, 3])
    th = {"nan_case": {"max": 1.0, "min_pass_rate": 0.0}}
    out = runner.run(ts, fakes.make(nan_case), TARGET, th, seed=42)
    rows = _rows(out, "nan_case")
    assert [r.status for r in rows] == ["error"] * 3 and all(r.value is None for r in rows)
    s = _summary(out, "nan_case")
    # 0 pass / 3 applicable → rate 0.0 >= 0.0 would "pass", but errors must win
    assert s.status == "error" and s.counts["error"] == 3
    assert not out.decision.certified


def test_infinite_metric_does_not_pass_a_min_threshold(publish_set):
    # inf is as much a broken measurement as NaN; it must not certify, and it must survive
    # the decision_json round trip (pydantic serialises inf as null by default).
    ts = _set(publish_set, [1])
    th = {**TH, "inf_run": {"min": 0.5}}
    out = runner.run(ts, fakes.make(fakes.x_positive, inf_run), TARGET, th, seed=42)
    (r,) = _rows(out, "inf_run")
    assert r.status == "error", f"inf metric got {r.status!r} with value {r.value!r}"
    assert not out.decision.certified


# =========================================================================== NA is never 0
def test_na_value_none_at_result_summary_and_report_level(publish_set, tmp_path):
    ts = _set(publish_set, [1, 2])
    th = {**TH, "na_case": {"min_pass_rate": 1.0}}
    out = runner.run(ts, fakes.make(fakes.x_positive, na_case), TARGET, th, seed=42, run_id="na")
    rows = _rows(out, "na_case")
    assert [r.status for r in rows] == ["na", "na"]
    assert all(r.value is None and r.ci_low is None and r.ci_high is None for r in rows)
    s = _summary(out, "na_case")
    assert s.status == "na" and s.value is None and s.ci is None and s.n == 0
    assert s.counts == {"pass": 0, "fail": 0, "na": 2, "error": 0}
    # x_positive: 2/2 pass → certified; the all-NA check is excluded, not counted as 0%
    assert out.decision.certified and "1 NA, excluded" in out.decision.reason

    engine = db.get_engine(f"sqlite:///{tmp_path / 'na.db'}")
    runner.save(engine, out)
    rep = report.build(*report.load(engine, "na"))
    chk = report.check_detail(rep, "na_case")
    assert chk["status"] == "na" and chk["value"] is None and chk["ci"] is None
    assert len(chk["na"]) == 2 and all(d["value"] is None for d in chk["na"])


def test_verdict_model_refuses_na_or_error_with_zero_value():
    with pytest.raises(ValueError):
        Verdict(status="na", reason="r", evidence="e", value=0.0)
    with pytest.raises(ValueError):
        Verdict(status="error", reason="r", evidence="e", value=0.0)


# =========================================================================== errors block
def test_raising_check_blocks_even_with_zero_bar_and_others_not_required(publish_set):
    # boom errors on every case; min_pass_rate 0 must not hide it. x_positive passes but is
    # required:false, so it cannot rescue the run either.
    ts = _set(publish_set, [1, 2, 3])
    th = {"x_positive": {"min_pass_rate": 1.0, "required": False}, "boom": {"min_pass_rate": 0}}
    out = runner.run(ts, fakes.make(fakes.x_positive, fakes.boom), TARGET, th, seed=42)
    s = _summary(out, "boom")
    assert s.status == "error" and s.counts["error"] == 3
    assert _summary(out, "x_positive").status == "pass"
    assert not out.decision.certified and "boom (error)" in out.decision.reason


def test_raising_connector_blocks_even_when_every_check_is_not_required(publish_set):
    ts = _set(publish_set, [1, 2, 3])
    th = {"x_positive": {"min_pass_rate": 0.0, "required": False}}
    out = runner.run(ts, fakes.make(fail_ids={"c2"}), TARGET, th, seed=42)
    conn = _summary(out, decide.CONNECTOR_CHECK)
    assert conn.required and conn.status == "error" and conn.n == 1
    # x_positive: c0, c1 pass; c2 is "not evaluated" error
    assert [r.status for r in _rows(out, "x_positive")] == ["pass", "pass", "error"]
    assert not out.decision.certified and decide.CONNECTOR_CHECK in out.decision.reason


def test_raising_connector_blocks_with_zero_pass_rate_on_required_check(publish_set):
    ts = _set(publish_set, [1, 2])
    th = {"x_positive": {"min_pass_rate": 0.0, "required": True}}
    out = runner.run(ts, fakes.make(fail_ids={"c0"}), TARGET, th, seed=42)
    s = _summary(out, "x_positive")
    # applicable = 2 (pass, error) → rate 1/2 = 0.5 >= 0.0, but error → status error.
    # An error summary carries no value (it is not a measurement); the counts say why.
    assert s.status == "error" and s.value is None and s.ci is None
    assert s.counts["pass"] == 1 and s.counts["error"] == 1 and "errored" in s.reason
    assert not out.decision.certified


def test_nan_latency_from_connector_does_not_crash_the_run(publish_set):
    # A connector reporting NaN latency is a broken measurement → error verdict. The run as a
    # whole must still finish and record results (crashes are error, never an aborted run).
    ts = _set(publish_set, [1, 2])
    plug = Plugin("fake", "0", _NaNLatencyConnector(), (fakes.x_positive,))
    th = {**TH, "latency_p95_ms": {"max": 1000}}
    out = runner.run(ts, plug, TARGET, th, seed=42)
    # The runner rejects the bad Observation at the connector boundary: each such case is a
    # __connector__ error, and the latency gate has no valid samples left (NA, never 0).
    conn = _rows(out, decide.CONNECTOR_CHECK)
    assert conn and all(r.status == "error" and "invalid latency_ms" in r.reason for r in conn)
    assert all(r.status == "error" for r in _rows(out, "x_positive"))
    (r,) = _rows(out, "latency_p95_ms")
    assert r.status in ("na", "error") and r.value is None
    assert not out.decision.certified


# =========================================================================== determinism
def test_two_runs_identical_verdicts_decisions_and_bootstrap_cis(publish_set):
    ts = _cases(
        publish_set,
        [
            {"x": 1, "ms": 12},
            {"x": -1, "ms": 30},
            {"x": None, "ms": 7},
            {"x": 3, "ms": 55},
            {"x": 2, "ms": 41},
        ],
    )
    th = {
        "x_positive": {"min_pass_rate": 0.5},
        "rng_run": {"min": 0.0},
        "latency_p95_ms": {"max": 1000},
        "latency_p50_ms": {"max": 1000},
    }

    def go():
        np.random.seed(os.getpid() % 1000)  # perturb global state; the runner must reseed
        return runner.run(ts, fakes.make(fakes.x_positive, _rng_nonnull), TARGET, th, seed=7)

    a, b = go(), go()
    assert _key(a) == _key(b)
    ci = [(r.check_name, r.ci_low, r.ci_high, r.low_confidence) for r in a.results]
    assert ci == [(r.check_name, r.ci_low, r.ci_high, r.low_confidence) for r in b.results]
    assert a.decision == b.decision and a.decision.certified == b.decision.certified
    assert [c.ci for c in a.decision.checks] == [c.ci for c in b.decision.checks]
    # sanity: the CIs really were computed (not trivially None == None)
    assert _summary(a, "x_positive").ci is not None
    assert _summary(a, "latency_p95_ms").ci is not None
    assert a.run.config_hash == b.run.config_hash
    assert a.metrics == b.metrics


@check(name="rng_run", level="run")
def _rng_nonnull(cases, observations, ctx) -> Verdict:
    xs = [float(o.output) for o in observations if o.output is not None]
    jitter = float(ctx.rng.random())
    point, ci = ctx.bootstrap(lambda a: a.mean(), xs)
    return ctx.threshold(point, f"mean x, rng draw {jitter:.12f}", ctx.ref_run(), ci=ci)


def test_different_seed_changes_bootstrap_ci_but_not_verdict_statuses(publish_set):
    ts = _set(publish_set, [1, -1, 1, 1, -1, 1, 1, 1])
    th = {"x_positive": {"min_pass_rate": 0.5}}
    a = runner.run(ts, fakes.make(), TARGET, th, seed=1)
    b = runner.run(ts, fakes.make(), TARGET, th, seed=2)
    assert [r.status for r in a.results] == [r.status for r in b.results]
    # 6/8 = 0.75 in both
    assert _summary(a, "x_positive").value == _summary(b, "x_positive").value == 0.75


# =========================================================================== boundaries
@pytest.mark.parametrize(
    "cfg,expect",
    [
        ({"min": 6}, "pass"),  # sum 1+2+3 = 6 == min → pass
        ({"max": 6}, "pass"),  # 6 == max → pass
        ({"min": 6, "max": 6}, "pass"),  # degenerate band [6, 6]
        ({"min": 6.000001}, "fail"),  # 6 < 6.000001
        ({"max": 5.999999}, "fail"),  # 6 > 5.999999
    ],
)
def test_run_metric_exactly_on_threshold(publish_set, cfg, expect):
    ts = _set(publish_set, [1, 2, 3])
    out = runner.run(ts, fakes.make(fakes.x_sum), TARGET, {"x_sum": cfg}, seed=42)
    (r,) = _rows(out, "x_sum")
    assert r.status == expect and r.value == 6.0
    assert _summary(out, "x_sum").status == expect


@pytest.mark.parametrize(
    "xs,need,rate",
    [
        ([1, 1, 1, -1, -1, -1, -1, -1, -1, -1], 0.3, 0.3),  # 3/10 = 0.3
        ([1, 1, 1, 1, 1, 1, 1, -1, -1, -1], 0.7, 0.7),  # 7/10 = 0.7
        ([1, -1, -1, -1, -1], 0.2, 0.2),  # 1/5 = 0.2
        ([1, -1], 0.5, 0.5),  # 1/2 = 0.5
        ([1, 1, 1, -1, None, None], 0.75, 0.75),  # 3/4 (NA excluded) = 0.75
    ],
)
def test_pass_rate_exactly_equal_to_min_pass_rate_passes(publish_set, xs, need, rate):
    ts = _set(publish_set, xs)
    out = runner.run(ts, fakes.make(), TARGET, {"x_positive": {"min_pass_rate": need}}, seed=42)
    s = _summary(out, "x_positive")
    assert s.value == rate and s.status == "pass", s.reason
    assert out.decision.certified


def test_pass_rate_one_case_short_of_min_pass_rate_fails(publish_set):
    # 2/10 = 0.2 < 0.3
    ts = _set(publish_set, [1, 1] + [-1] * 8)
    out = runner.run(ts, fakes.make(), TARGET, {"x_positive": {"min_pass_rate": 0.3}}, seed=42)
    s = _summary(out, "x_positive")
    assert s.value == pytest.approx(0.2) and s.status == "fail"
    assert not out.decision.certified


def test_latency_p95_exactly_equal_to_max_passes(publish_set):
    # all latencies 250 ms → p50 = p95 = 250; bootstrap CI collapses to (250, 250)
    ts = _cases(publish_set, [{"x": 1, "ms": 250}] * 5)
    th = {**TH, "latency_p95_ms": {"max": 250}, "latency_p50_ms": {"min": 250}}
    out = runner.run(ts, fakes.make(), TARGET, th, seed=42)
    for name in ("latency_p95_ms", "latency_p50_ms"):
        s = _summary(out, name)
        assert s.status == "pass" and s.value == 250.0 and s.ci == (250.0, 250.0)
        assert s.low_confidence  # n = 5 < 30
    assert out.decision.certified


def test_latency_p95_hand_computed_just_over_max_fails(publish_set):
    # ms = [100, 200, 300, 400, 500]; p95 rank = 0.95 * 4 = 3.8 → 400 + 0.8*100 = 480
    ts = _cases(publish_set, [{"x": 1, "ms": m} for m in (100, 200, 300, 400, 500)])
    out_eq = runner.run(ts, fakes.make(), TARGET, {**TH, "latency_p95_ms": {"max": 480}})
    assert _summary(out_eq, "latency_p95_ms").status == "pass"
    assert _summary(out_eq, "latency_p95_ms").value == pytest.approx(480.0)
    out_lt = runner.run(ts, fakes.make(), TARGET, {**TH, "latency_p95_ms": {"max": 479.99}})
    assert _summary(out_lt, "latency_p95_ms").status == "fail"


# =========================================================================== latency, no samples
def test_latency_gate_all_connector_calls_failing_is_na_not_zero(publish_set, tmp_path):
    ts = _set(publish_set, [1, 2, 3])
    th = {**TH, "latency_p95_ms": {"max": 500}, "latency_p50_ms": {"max": 100}}
    plug = fakes.make(fail_ids={"c0", "c1", "c2"})
    out = runner.run(ts, plug, TARGET, th, seed=42, run_id="lat")
    for name in ("latency_p95_ms", "latency_p50_ms"):
        (r,) = _rows(out, name)
        assert r.status == "na" and r.value is None and r.ci_low is None
        s = _summary(out, name)
        assert s.status == "na" and s.value is None and s.n == 0
    # metrics: no samples → None, never {"p50": 0, ...}
    assert out.metrics == {"latency_ms": None, "ttft_ms": None}
    assert json.loads(out.run.metrics_json) == {"latency_ms": None, "ttft_ms": None}
    assert not out.decision.certified  # connector errors block

    engine = db.get_engine(f"sqlite:///{tmp_path / 'lat.db'}")
    runner.save(engine, out)
    rep = report.build(*report.load(engine, "lat"))
    assert rep["metrics"] == {"latency_ms": None, "ttft_ms": None}
    assert report.check_detail(rep, "latency_p95_ms")["value"] is None


def test_latency_metrics_exclude_failed_calls(publish_set):
    # c0 fails; remaining ms = [10, 30] → p50 = 20; p95 = 10 + 0.95*20 = 29
    ts = _cases(publish_set, [{"x": 1, "ms": 999}, {"x": 1, "ms": 10}, {"x": 1, "ms": 30}])
    out = runner.run(ts, fakes.make(fail_ids={"c0"}), TARGET, TH, seed=42)
    assert out.metrics["latency_ms"] == {"p50": 20.0, "p95": pytest.approx(29.0), "n": 2}


# =========================================================================== tampering
def _tamper(path, mutate):
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    data = json.loads(path.read_text())
    mutate(data)
    path.write_text(json.dumps(data))
    path.chmod(stat.S_IRUSR)


def test_published_file_is_read_only_on_disk(publish_set, ts_root):
    _set(publish_set, [1], name="s")
    mode = (ts_root / "s" / "v1.json").stat().st_mode
    assert not mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["cases"][0]["input"].update(x=-1),
        lambda d: d["cases"][0]["expected"].update(y=1),
        lambda d: d["cases"].append({**d["cases"][0], "id": "extra"}),
        lambda d: d["cases"].pop(),
        lambda d: d["cases"].reverse(),
        lambda d: d.update(status="draft"),
        lambda d: d.update(checksum="0" * 64),
    ],
    ids=["edit-input", "edit-expected", "add-case", "drop-case", "reorder", "unpublish", "csum"],
)
def test_tampered_published_file_refused_by_execute(stub_plugin_env, publish_set, mutate):
    publish_set("s", "fake", [Case(id="a", input={"x": 1}), Case(id="b", input={"x": 2})])
    _tamper(stub_plugin_env / "s" / "v1.json", mutate)
    engine = db.get_engine(os.environ["DATABASE_URL"])
    with pytest.raises(runner.ConfigError):
        runner.execute(engine, plugin="fake", set_ref="s@1", target=TARGET)
    with Session(engine) as s:  # nothing was run or stored
        assert s.exec(select(db.Run)).all() == []


def test_tampered_testset_object_refused_by_runner(publish_set):
    ts = _set(publish_set, [1, 2])
    bad = ts.cases[0].model_copy(update={"input": {"x": -5}})
    forged = ts.model_copy(update={"cases": [bad, ts.cases[1]]})
    with pytest.raises(testsets.TamperedTestSetError):
        runner.run(forged, fakes.make(), TARGET, TH, seed=42)


def test_fork_and_edit_does_not_change_v1(publish_set, ts_root):
    v1 = _set(publish_set, [1, 2], name="s")
    before = (ts_root / "s" / "v1.json").read_text()
    draft = testsets.fork("s", ts_root)
    draft.cases[0].input["x"] = 99  # in-place mutation of the forked copy
    testsets.save_draft(draft, ts_root)
    with pytest.raises(testsets.UnreviewedCasesError, match="edited after review"):
        testsets.publish("s", ts_root)  # an edited case needs a fresh human review
    testsets.review("s", [draft.cases[0].id], by="tester", root=ts_root)
    v2 = testsets.publish("s", ts_root)

    assert (ts_root / "s" / "v1.json").read_text() == before
    again = testsets.load_published("s", 1, ts_root)
    assert again.checksum == v1.checksum and again.cases[0].input["x"] == 1
    assert v2.version == 2 and v2.parent_version == 1 and v2.checksum != v1.checksum
    assert testsets.load_published("s", "latest", ts_root).cases[0].input["x"] == 99


def test_execute_runs_the_untampered_version_after_fork(stub_plugin_env, publish_set):
    publish_set("s", "fake", [Case(id="a", input={"x": 1})])
    draft = testsets.fork("s", stub_plugin_env)
    draft.cases[0].input["x"] = -1
    testsets.save_draft(draft, stub_plugin_env)
    testsets.review("s", ["a"], by="tester", root=stub_plugin_env)  # edited → re-review
    testsets.publish("s", stub_plugin_env)
    engine = db.get_engine(os.environ["DATABASE_URL"])
    v1 = runner.execute(engine, plugin="fake", set_ref="s@1", target=TARGET)
    v2 = runner.execute(engine, plugin="fake", set_ref="s@latest", target=TARGET)
    assert v1.decision.certified and v1.run.testset_version == 1  # x=1 > 0
    assert not v2.decision.certified and v2.run.testset_version == 2  # x=-1
