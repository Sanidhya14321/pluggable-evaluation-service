"""Release certification (Part 5 step 5): one verdict over component runs, run reuse keyed on
plugin + test-set checksum + target_version + config hash, CLI exit codes, UI links."""

import json

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from evalcore import db, release, report, testsets
from evalcore.cli import app as cli
from evalcore.models import Case


@pytest.fixture
def env(stub_plugin_env, publish_set, tmp_path):
    publish_set("good", "fake", [Case(id="a", input={"x": 3}), Case(id="b", input={"x": 1})])
    publish_set("bad", "fake", [Case(id="a", input={"x": -1})])
    return tmp_path


def manifest(tmp_path, comps, name="rel") -> release.Manifest:
    path = tmp_path / f"{name}.yaml"
    path.write_text(yaml.safe_dump({"name": name, "components": comps}))
    return release.load_manifest(path)


def comp(name, set_, required=True, version="1.0"):
    return {
        "name": name,
        "plugin": "fake",
        "set": set_,
        "target": "http://t",
        "target_version": version,
        "required": required,
    }


def body(rec):
    return release.release_dict(rec)


def test_required_failure_blocks_and_optional_failure_does_not(env):
    eng = db.get_engine()
    blocked = release.run_release(eng, manifest(env, [comp("g", "good"), comp("b", "bad")]))
    assert (
        not blocked.certified
        and "required component(s) not certified: b" in body(blocked)["reason"]
    )
    ok = release.run_release(
        eng, manifest(env, [comp("g", "good"), comp("b", "bad", required=False)])
    )
    assert ok.certified and "optional not certified (not blocking): b" in body(ok)["reason"]


def test_no_required_component_is_not_certified(env):
    rec = release.run_release(db.get_engine(), manifest(env, [comp("g", "good", required=False)]))
    assert not rec.certified and body(rec)["reason"] == "no required component"


def test_reuse_hits_on_same_checksum_version_and_config(env):
    eng = db.get_engine()
    m = manifest(env, [comp("g", "good")])
    first, again = body(release.run_release(eng, m)), body(release.run_release(eng, m))
    assert not first["components"][0]["reused"] and again["components"][0]["reused"]
    assert again["components"][0]["run_id"] == first["components"][0]["run_id"]
    forced = body(release.run_release(eng, m, force=True))["components"][0]
    assert not forced["reused"] and forced["run_id"] != first["components"][0]["run_id"]


def test_reuse_misses_on_version_config_and_checksum_changes(env, publish_set, stub_plugin_env):
    eng = db.get_engine()
    base = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    other_version = body(
        release.run_release(eng, manifest(env, [comp("g", "good", version="2.0")]))
    )
    assert not other_version["components"][0]["reused"]
    assert not body(release.run_release(eng, manifest(env, [comp("g", "good", version=None)])))[
        "components"
    ][0]["reused"]
    assert not body(release.run_release(eng, manifest(env, [comp("g", "good")]), seed=7))[
        "components"
    ][0]["reused"]
    th = env / "strict.yaml"
    th.write_text("checks:\n  x_positive:\n    min_pass_rate: 0.5\n")
    strict = {**comp("g", "good"), "thresholds": str(th)}
    assert not body(release.run_release(eng, manifest(env, [strict])))["components"][0]["reused"]
    testsets.save_draft(
        testsets.load_published("good").model_copy(
            update={
                "status": "draft",
                "version": None,
                "checksum": None,
                "cases": [Case(id="c", input={"x": 5})],
            }
        )
    )
    testsets.review("good", all_cases=True, by="fixture")
    testsets.publish("good")
    v2 = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    assert v2["set"] == "good@v2" and not v2["reused"] and v2["run_id"] != base["run_id"]


def test_a_component_that_cannot_run_is_an_error_and_blocks(env):
    rec = body(
        release.run_release(
            db.get_engine(), manifest(env, [comp("g", "good"), comp("x", "missing")])
        )
    )
    x = rec["components"][1]
    assert not rec["certified"] and x["error"].startswith("cannot evaluate") and x["run_id"] is None


def test_bad_manifest_is_a_config_error(env):
    with pytest.raises(release.ReleaseError):
        release.load_manifest(env / "nope.yaml")
    dup = env / "dup.yaml"
    dup.write_text(
        yaml.safe_dump({"name": "r", "components": [comp("g", "good"), comp("g", "bad")]})
    )
    with pytest.raises(release.ReleaseError, match="unique"):
        release.load_manifest(dup)


def test_cli_exit_codes_and_json(env):
    run = CliRunner()
    good = env / "ok.yaml"
    good.write_text(yaml.safe_dump({"name": "ok", "components": [comp("g", "good")]}))
    bad = env / "no.yaml"
    bad.write_text(yaml.safe_dump({"name": "no", "components": [comp("b", "bad")]}))
    out = env / "rel.json"
    r1 = run.invoke(cli, ["release", "--manifest", str(good), "--out", str(out)])
    assert (
        r1.exit_code == 0 and "CERTIFIED" in r1.output and json.loads(out.read_text())["certified"]
    )
    assert run.invoke(cli, ["release", "--manifest", str(bad)]).exit_code == 1
    assert run.invoke(cli, ["release", "--manifest", str(env / "missing.yaml")]).exit_code == 2


def test_release_page_links_each_component_to_its_run(env):
    from evalcore.api import create_app

    eng = db.get_engine()
    rec = release.run_release(
        eng, manifest(env, [comp("g", "good"), comp("b", "bad", required=False)])
    )
    c = TestClient(create_app(eng))
    html = c.get(f"/ui/releases/{rec.id}").text
    for comp_ in body(rec)["components"]:
        assert f'href="/ui/runs/{comp_["run_id"]}"' in html
    assert "CERTIFIED" in html and "optional" in html
    assert c.get(f"/releases/{rec.id}").json()["certified"] is True
    assert rec.id in c.get("/ui/releases").text
    assert c.get("/ui/releases/nope").status_code == 404


def test_release_json_links_failing_checks_and_run_facts(env):
    """The release view names each component's failing checks (click 1 → check, click 2 →
    case) and carries the run's test-set checksum and times, read from the stored run."""
    from evalcore.api import create_app

    eng = db.get_engine()
    rec = release.run_release(
        eng, manifest(env, [comp("g", "good"), comp("b", "bad", required=False)])
    )
    c = TestClient(create_app(eng))
    comps = {x["name"]: x for x in c.get(f"/releases/{rec.id}").json()["components"]}
    assert comps["g"]["failing_checks"] == []
    assert comps["b"]["failing_checks"] == [
        {"name": "x_positive", "status": "fail", "required": True}
    ]
    run = report.load(eng, comps["b"]["run_id"])[0]
    assert comps["b"]["run"]["testset_checksum"] == run.testset_checksum
    assert comps["b"]["run"]["started_at"] == run.started_at.isoformat()
    assert c.get("/releases").json()[0]["components"][0]["run"] is not None
    assert c.get("/releases/nope").status_code == 404


def test_manifest_expands_env_vars_and_refuses_unset_ones(env, monkeypatch):
    path = env / "vars.yaml"
    path.write_text(
        "name: r\ncomponents:\n  - {name: g, plugin: fake, set: good, target: '${T_URL}',"
        " target_version: '${T_VER}'}\n"
    )
    monkeypatch.delenv("T_URL", raising=False)
    with pytest.raises(release.ReleaseError, match="T_URL"):
        release.load_manifest(path)
    monkeypatch.setenv("T_URL", "http://t")
    monkeypatch.setenv("T_VER", "abc123")
    c = release.load_manifest(path).components[0]
    assert (c.target, c.target_version) == ("http://t", "abc123")


def test_reuse_requires_the_same_target_url(env):
    eng = db.get_engine()
    first = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    other = {**comp("g", "good"), "target": "http://t?profile=naive"}
    again = body(release.run_release(eng, manifest(env, [other])))["components"][0]
    assert not again["reused"] and again["run_id"] != first["run_id"]


def test_env_value_cannot_inject_yaml_or_flip_required(env, monkeypatch):
    path = env / "inject.yaml"
    path.write_text(
        "name: r\ncomponents:\n  - {name: g, plugin: fake, set: good, target: http://t,"
        " required: true, target_version: '${V}'}\n"
    )
    monkeypatch.setenv("V", '1", required: false, z: "')
    c = release.load_manifest(path).components[0]
    assert c.required is True and c.target_version == '1", required: false, z: "'


def test_unbraced_dollar_stays_literal_and_empty_var_is_refused(env, monkeypatch):
    path = env / "d.yaml"
    path.write_text(
        "name: r\ncomponents:\n  - {name: g, plugin: fake, set: good, target: '$HOME/t',"
        " target_version: '${EMPTY}'}\n# ${ONLY_IN_A_COMMENT}\n"
    )
    monkeypatch.setenv("EMPTY", "")
    with pytest.raises(release.ReleaseError, match="EMPTY"):
        release.load_manifest(path)
    monkeypatch.setenv("EMPTY", "v1")
    assert release.load_manifest(path).components[0].target == "$HOME/t"


def test_unknown_manifest_key_is_an_error(env):
    path = env / "typo.yaml"
    path.write_text(
        yaml.safe_dump({"name": "r", "components": [{**comp("g", "good"), "threshold": "x.yaml"}]})
    )
    with pytest.raises(release.ReleaseError, match="threshold"):
        release.load_manifest(path)


def test_any_component_crash_is_recorded_not_raised(env, monkeypatch):
    def explode(*a, **k):
        raise OSError("disk gone")

    monkeypatch.setattr(release.runner, "execute", explode)
    rec = body(
        release.run_release(db.get_engine(), manifest(env, [comp("g", "good", version=None)]))
    )
    assert not rec["certified"] and "OSError: disk gone" in rec["components"][0]["error"]


def test_a_run_with_error_results_is_never_reused(env, monkeypatch):
    from tests import fakes

    eng = db.get_engine()
    plug = fakes.make(fail_ids={"a"})
    monkeypatch.setattr(release.registry, "get_plugin", lambda name: plug)
    monkeypatch.setattr(release.runner.registry, "get_plugin", lambda name: plug)
    broken = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    assert not broken["certified"]
    again = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    assert not again["reused"]  # the outage run is not frozen into later releases


def test_reuse_never_falls_back_to_an_older_run_when_the_latest_errored(env, monkeypatch):
    """Regression (Part 6 release run): the latest run errored, and reuse fell back to an OLDER
    clean run made under other settings. Only the latest matching run may be reused."""
    from tests import fakes

    eng = db.get_engine()
    real_get = release.registry.get_plugin
    old = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    assert old["certified"] and old["run_id"]
    broken_plugin = fakes.make(fail_ids={"a"})
    monkeypatch.setattr(release.registry, "get_plugin", lambda name: broken_plugin)
    monkeypatch.setattr(release.runner.registry, "get_plugin", lambda name: broken_plugin)
    broken = body(release.run_release(eng, manifest(env, [comp("g", "good")]), force=True))
    assert not broken["components"][0]["certified"] and broken["components"][0]["run_id"]
    monkeypatch.setattr(release.registry, "get_plugin", real_get)  # restore ONLY these two
    monkeypatch.setattr(release.runner.registry, "get_plugin", real_get)
    again = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    assert again["run_id"] is not None and again["certified"]  # a real new run, not an error row
    assert not again["reused"]
    assert again["run_id"] not in (old["run_id"], broken["components"][0]["run_id"])
