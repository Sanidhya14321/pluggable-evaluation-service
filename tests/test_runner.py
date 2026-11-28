import pytest
from sqlmodel import Session, select

from evalcore import db, decide, runner
from evalcore.models import Case, TargetConfig
from tests import fakes

TARGET = TargetConfig(url="http://fake", version="t1")
TH = {"x_positive": {"min_pass_rate": 1.0}}


def _set(publish_set, xs, **extra):
    cases = [Case(id=f"c{i}", input={"x": x, **extra}) for i, x in enumerate(xs)]
    return publish_set("s", "fake", cases)


def _summary(out, name):
    return next(c for c in out.decision.checks if c.name == name)


def test_all_pass_certifies_and_records_provenance(publish_set):
    ts = _set(publish_set, [1, 2, 3])
    out = runner.run(ts, fakes.make(), TARGET, TH, seed=42)
    assert out.decision.certified and out.run.certified
    assert out.run.testset_checksum == ts.checksum
    assert out.run.seed == 42 and len(out.run.config_hash) == 64
    assert out.run.target_url == "http://fake" and out.run.target_version == "t1"


def test_na_excluded_from_pass_rate(publish_set):
    # 2 pass + 1 NA → rate = 2/2 = 100% (not 2/3)
    out = runner.run(_set(publish_set, [1, 2, None]), fakes.make(), TARGET, TH, seed=42)
    na = [r for r in out.results if r.status == "na"]
    assert len(na) == 1 and na[0].value is None
    s = _summary(out, "x_positive")
    assert s.value == pytest.approx(1.0) and s.n == 2 and s.counts["na"] == 1
    assert out.decision.certified


def test_pass_rate_with_na_hand_computed(publish_set):
    # 3 pass, 1 fail, 2 NA → 3/4 = 0.75; min_pass_rate 0.75 → boundary passes
    th = {"x_positive": {"min_pass_rate": 0.75}}
    out = runner.run(_set(publish_set, [1, 2, 3, -1, None, None]), fakes.make(), TARGET, th)
    s = _summary(out, "x_positive")
    assert s.value == pytest.approx(0.75) and s.status == "pass"


def test_all_na_is_na_and_does_not_certify(publish_set):
    out = runner.run(_set(publish_set, [None, None]), fakes.make(), TARGET, TH, seed=42)
    s = _summary(out, "x_positive")
    assert s.status == "na" and s.value is None
    assert not out.decision.certified


def test_crashing_check_is_error_and_not_certified(publish_set):
    th = {**TH, "boom": {"min_pass_rate": 0.0}}  # even a 0% bar cannot hide an error
    plug = fakes.make(fakes.x_positive, fakes.boom)
    out = runner.run(_set(publish_set, [1, 2]), plug, TARGET, th, seed=42)
    errs = [r for r in out.results if r.check_name == "boom"]
    assert len(errs) == 2 and all(r.status == "error" for r in errs)
    assert "RuntimeError: check exploded" in errs[0].reason
    assert _summary(out, "boom").status == "error"
    assert not out.decision.certified


def test_raising_connector_is_error_and_not_certified(publish_set):
    out = runner.run(_set(publish_set, [1, 2]), fakes.make(fail_ids={"c1"}), TARGET, TH)
    conn = [r for r in out.results if r.check_name == decide.CONNECTOR_CHECK]
    assert len(conn) == 1 and "target down" in conn[0].reason
    assert [r.status for r in out.results if r.check_name == "x_positive"] == ["pass", "error"]
    assert not out.decision.certified


def test_run_level_check_without_threshold_is_error(publish_set):
    out = runner.run(_set(publish_set, [1]), fakes.make(fakes.x_positive, fakes.x_sum), TARGET, TH)
    r = next(r for r in out.results if r.check_name == "x_sum")
    assert r.status == "error" and "no min/max threshold" in r.reason
    assert not out.decision.certified


def test_latency_p50_p95_always_computed(publish_set):
    cases = [
        Case(id=f"c{i}", input={"x": 1, "ms": ms}) for i, ms in enumerate([10, 20, 30, 40, 1000])
    ]
    ts = publish_set("s", "fake", cases)
    out = runner.run(ts, fakes.make(), TARGET, TH)
    lat = out.metrics["latency_ms"]
    assert (lat["p50"], lat["p95"], lat["n"]) == (30.0, pytest.approx(808.0), 5)
    assert out.metrics["ttft_ms"] is None  # no ttft reported → None, not 0
    assert "mean" not in str(out.metrics)


def test_latency_gate_from_thresholds(publish_set):
    cases = [
        Case(id=f"c{i}", input={"x": 1, "ms": ms}) for i, ms in enumerate([10, 20, 30, 40, 1000])
    ]
    ts = publish_set("s", "fake", cases)
    th = {**TH, "latency_p95_ms": {"max": 500}, "ttft_p95_ms": {"max": 100}}
    out = runner.run(ts, fakes.make(), TARGET, th)
    lat = _summary(out, "latency_p95_ms")
    assert lat.status == "fail" and lat.value == pytest.approx(808.0) and lat.low_confidence
    assert _summary(out, "ttft_p95_ms").status == "na"  # target reports no TTFT
    assert not out.decision.certified


def test_ttft_metrics_when_present(publish_set):
    cases = [Case(id=f"c{i}", input={"x": 1, "ttft": t}) for i, t in enumerate([5, 15])]
    out = runner.run(publish_set("s", "fake", cases), fakes.make(), TARGET, TH)
    # n=2: p50 rank 0.5 → 10.0; p95 rank 0.95 → 5 + 0.95*10 = 14.5
    assert out.metrics["ttft_ms"] == {"p50": 10.0, "p95": pytest.approx(14.5), "n": 2}


def test_configured_but_missing_check_fails(publish_set):
    th = {**TH, "ghost": {"min": 1}}
    out = runner.run(_set(publish_set, [1]), fakes.make(), TARGET, th)
    assert _summary(out, "ghost").status == "fail" and not out.decision.certified


def test_runner_refuses_draft_and_wrong_plugin(publish_set):
    ts = _set(publish_set, [1])
    with pytest.raises(Exception, match="not published"):
        runner.run(ts.model_copy(update={"status": "draft"}), fakes.make(), TARGET, TH)
    with pytest.raises(ValueError, match="plugin"):
        runner.run(ts.model_copy(update={"plugin": "other"}), fakes.make(), TARGET, TH)


def test_rerun_is_deterministic(publish_set):
    ts = _set(publish_set, [1, -1, None, 3])

    def key(o):
        return [(r.check_name, r.case_id, r.status, r.value, r.reason) for r in o.results]

    a = runner.run(ts, fakes.make(), TARGET, TH, seed=42)
    b = runner.run(ts, fakes.make(), TARGET, TH, seed=42)
    assert key(a) == key(b)
    assert a.decision == b.decision and a.run.config_hash == b.run.config_hash


def test_persist_all_results_with_raw(publish_set, tmp_path):
    engine = db.get_engine(f"sqlite:///{tmp_path / 'r.db'}")
    out = runner.run(_set(publish_set, [1, -2]), fakes.make(), TARGET, TH, run_id="r1")
    runner.save(engine, out)
    with Session(engine) as s:
        rows = s.exec(select(db.Result).where(db.Result.run_id == "r1")).all()
        run = s.get(db.Run, "r1")
    assert len(rows) == 2 and all('"x"' in r.raw_json for r in rows)
    assert run.certified is False and run.decision_json and run.metrics_json
    assert db.load_testset(engine, "s", 1).checksum == out.testset.checksum


class _NanConnector(fakes.FakeConnector):
    def invoke(self, case, target):
        obs = super().invoke(case, target)
        return obs.model_copy(update={"latency_ms": float("nan")}) if case.id == "c1" else obs


def test_nan_latency_is_connector_error_not_crash(publish_set):
    plug = fakes.Plugin("fake", "0", _NanConnector(), (fakes.x_positive,))
    out = runner.run(_set(publish_set, [1, 2]), plug, TARGET, TH)
    conn = [r for r in out.results if r.check_name == decide.CONNECTOR_CHECK]
    assert [r.case_id for r in conn] == ["c1"] and "invalid latency_ms" in conn[0].reason
    assert out.metrics["latency_ms"]["n"] == 1  # only the valid sample
    assert not out.decision.certified


def test_na_verdict_smuggling_a_value_becomes_error(publish_set):
    @fakes.check(name="sneaky", level="case")
    def sneaky(case, obs, ctx):
        return fakes.Verdict.na("n/a", ctx.ref(case)).model_copy(update={"value": 0.0})

    th = {**TH, "sneaky": {}}
    out = runner.run(_set(publish_set, [1]), fakes.make(fakes.x_positive, sneaky), TARGET, th)
    r = next(r for r in out.results if r.check_name == "sneaky")
    assert r.status == "error" and r.value is None and "invalid Verdict" in r.reason


def test_execute_refuses_set_that_disagrees_with_db(stub_plugin_env, publish_set, tmp_path):
    import json as _json

    engine = db.get_engine(f"sqlite:///{tmp_path / 'x.db'}")
    ts = publish_set("s", "fake", [Case(id="a", input={"x": 1})])
    db.save_testset(engine, ts)
    # rewrite v1 consistently (cases + checksum): the file alone can no longer tell
    path = stub_plugin_env / "s" / "v1.json"
    path.chmod(0o644)
    data = _json.loads(path.read_text())
    data["cases"][0]["input"]["x"] = -1
    data["checksum"] = runner.testsets.checksum(
        [runner.testsets.Case.model_validate(c) for c in data["cases"]]
    )
    path.write_text(_json.dumps(data))
    with pytest.raises(runner.ConfigError, match="immutable"):
        runner.execute(engine, plugin="fake", set_ref="s@1", target=TARGET)
    with Session(engine) as s:
        assert s.exec(select(db.Run)).all() == []  # refused before running


class _UnserialisableConnector(fakes.FakeConnector):
    def invoke(self, case, target):
        obs = super().invoke(case, target)
        return obs.model_copy(update={"raw": {"handle": object()}})


def test_unserialisable_raw_is_connector_error_not_crash(publish_set):
    plug = fakes.Plugin("fake", "0", _UnserialisableConnector(), (fakes.x_positive,))
    out = runner.run(_set(publish_set, [1]), plug, TARGET, TH)
    (conn,) = [r for r in out.results if r.check_name == decide.CONNECTOR_CHECK]
    assert conn.status == "error" and not out.decision.certified


def test_db_copy_with_different_plugin_is_refused(stub_plugin_env, publish_set, tmp_path):
    engine = db.get_engine(f"sqlite:///{tmp_path / 'p.db'}")
    ts = publish_set("s", "fake", [Case(id="a", input={"x": 1})])
    db.save_testset(engine, ts.model_copy(update={"plugin": "other"}))
    with pytest.raises(db.ChecksumConflict, match="plugin"):
        db.check_testset(engine, ts)


def test_llm_run_seed_is_cleared_after_a_run(publish_set):
    from evalcore import llm

    runner.run(_set(publish_set, [1]), fakes.make(), TARGET, TH, seed=7)
    assert llm._RUN_SEED is None
