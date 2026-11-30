"""Evaluation history (drift, causes, reproducibility) and test-suite history (idempotent ingest,
retries, flaky tests, pass rate)."""

import json
from datetime import UTC, datetime, timedelta

from sqlmodel import Session

from conformance import history, quality
from conformance.history import Point
from evalcore import db


def P(run_id, certified, *, tv="t1", ts="s@v1", cs="c1", cfg="h1", auc=(0.90, 0.88, 0.92)):
    v, lo, hi = auc
    return Point(
        run_id=run_id,
        at=run_id,
        release_id="r",
        certified=certified,
        target_version=tv,
        testset=ts,
        testset_checksum=cs,
        config_hash=cfg,
        plugin_version="1",
        metrics={"auc": {"value": v, "ci": [lo, hi], "status": "pass" if certified else "fail"}},
    )


def test_no_flag_when_inside_previous_ci():
    assert history.drift([P("a", True), P("b", True, auc=(0.91, 0.89, 0.93))]) == []


def test_verdict_flip_on_identical_inputs_is_a_reproducibility_failure():
    flags = history.drift([P("a", True), P("b", False, auc=(0.80, 0.78, 0.82))])
    assert len(flags) == 1
    f = flags[0]
    assert f["verdict_flip"] and f["reproducibility_failure"] and f["causes"] == []
    assert "SAME INPUTS, DIFFERENT RESULT" in f["reason"]
    assert any("outside previous 95% CI [0.88, 0.92]" in m for m in f["moved"])


def test_flip_with_changed_inputs_names_the_cause():
    f = history.drift([P("a", True), P("b", False, tv="t2", auc=(0.8, 0.78, 0.82))])[0]
    assert not f["reproducibility_failure"] and f["causes"] == ["target version"]
    f = history.drift([P("a", True), P("b", True, ts="s@v2", cs="c2", auc=(0.95, 0.94, 0.96))])[0]
    assert f["causes"] == ["test set version", "test set checksum"] and not f["verdict_flip"]


def test_components_from_stored_releases(tmp_path):
    eng = db.get_engine(f"sqlite:///{tmp_path}/e.db")
    t0 = datetime(2026, 11, 29, tzinfo=UTC)
    with Session(eng) as s:
        for i, (rid, cert, auc) in enumerate([("ra", True, 0.9), ("rb", False, 0.7)]):
            s.add(
                db.Run(
                    id=rid,
                    plugin="ml",
                    plugin_version="1",
                    testset_name="ml/s",
                    testset_version=1,
                    testset_checksum="c",
                    target_url="u",
                    target_version="same",
                    config_hash="h",
                    seed=42,
                    started_at=t0 + timedelta(hours=i),
                    finished_at=t0,
                    certified=cert,
                )
            )
            s.add(
                db.Result(
                    run_id=rid,
                    check_name="auc",
                    level="run",
                    status="pass" if cert else "fail",
                    reason="r",
                    evidence="e",
                    value=auc,
                    ci_low=auc - 0.01,
                    ci_high=auc + 0.01,
                )
            )
            comps = [{"name": "ml", "run_id": rid, "certified": cert}]
            s.add(
                db.Release(
                    id=f"rel{i}",
                    name="n",
                    manifest_hash="m",
                    created_at=t0 + timedelta(hours=i),
                    certified=cert,
                    components_json=json.dumps({"components": comps}),
                )
            )
        # a later release that reuses run rb is not a new point
        s.add(
            db.Release(
                id="rel2",
                name="n",
                manifest_hash="m",
                created_at=t0 + timedelta(3),
                certified=False,
                components_json=json.dumps(
                    {"components": [{"name": "ml", "run_id": "rb", "certified": False}]}
                ),
            )
        )
        s.commit()
    view = history.view(eng)["components"][0]
    assert [r["run_id"] for r in view["runs"]] == ["rb", "ra"]
    assert view["reproducibility_failures"] == 1 and view["drift"][0]["run_id"] == "rb"


JUNIT = """<testsuite>
<testcase classname="tests.test_a" name="test_ok[1]" time="0.5"/>
<testcase classname="tests.test_a" name="test_ok[2]" time="0.1"><failure/></testcase>
<testcase classname="tests.test_a" name="test_skip" time="0"><skipped/></testcase>
</testsuite>"""


def _ingest(eng, xml, run, sha="abc", suite="pytest", root=None):
    return quality.ingest(
        eng,
        xml,
        suite=suite,
        git_sha=sha,
        ci_run_id=run,
        ci_url=f"https://ci/{run}",
        run_at="2026-11-30T00:00:00+00:00",
        root=root,
    )


def test_ingest_is_idempotent_and_keeps_parameters(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text("")
    eng = quality.engine(f"sqlite:///{tmp_path}/q.db")
    assert _ingest(eng, JUNIT, "1", root=tmp_path)["inserted"] == 3
    again = _ingest(eng, JUNIT, "1", root=tmp_path)
    assert again == {"testcases": 3, "inserted": 0, "already_stored": 3}
    s = quality.summary(eng)[0]
    assert (s["passed"], s["failed"], s["skipped"]) == (1, 1, 1) and s["pass_rate"] == 0.5
    # test_ok[1] passed and test_ok[2] failed: different tests, so nothing is flaky
    assert quality.flaky(eng) == []


def test_flaky_same_sha_across_runs_and_retries(tmp_path):
    eng = quality.engine(f"sqlite:///{tmp_path}/q.db")
    ok = '<testsuite><testcase classname="x.spec.ts" name="two clicks"/></testsuite>'
    bad = (
        '<testsuite><testcase classname="x.spec.ts" name="two clicks"><failure/></testcase>'
        "</testsuite>"
    )
    retry = (
        '<testsuite><testcase classname="x.spec.ts" name="r"><failure/></testcase>'
        '<testcase classname="x.spec.ts" name="r"/></testsuite>'
    )
    _ingest(eng, ok, "1", suite="playwright", root=tmp_path)
    _ingest(eng, bad, "2", suite="playwright", root=tmp_path)
    _ingest(eng, bad, "3", sha="other", suite="playwright", root=tmp_path)
    _ingest(eng, retry, "4", suite="playwright", root=tmp_path)
    found = {(f["name"], f["git_sha"]): f for f in quality.flaky(eng)}
    assert set(found) == {("two clicks", "abc"), ("r", "abc")}
    assert (
        found[("two clicks", "abc")]["passed"] == 1 and found[("two clicks", "abc")]["failed"] == 1
    )
    assert _ingest(eng, retry, "4", suite="playwright", root=tmp_path)["inserted"] == 0


def test_nothing_judged_is_not_a_100_percent_pass_rate(tmp_path):
    eng = quality.engine(f"sqlite:///{tmp_path}/q.db")
    skip = '<testsuite><testcase classname="tests.t" name="s"><skipped/></testcase></testsuite>'
    _ingest(eng, skip, "1", root=tmp_path)
    assert quality.summary(eng)[0]["pass_rate"] is None
