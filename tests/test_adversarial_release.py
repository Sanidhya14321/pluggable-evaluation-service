"""Adversarial tests for evalcore/release.py: empty/malformed manifests, unregistered plugins,
reuse never crossing plugins, all-optional releases, ${VAR} in non-string fields, threshold
boundary, NA, a raising check, determinism.

Bugs these tests found were fixed in Part 5 step 6; their tests are now regressions."""

import json
from importlib.metadata import EntryPoint

import pytest
import yaml
from sqlmodel import Session, select

from evalcore import db, registry, release, testsets
from evalcore.db import Result, Run
from evalcore.models import Case
from evalcore.plugin_api import Plugin
from tests import fakes

# A second installed plugin, loaded through a real entry point like tests.fakes:plugin.
PLUGIN2 = Plugin("fake2", "0.0.1", fakes.FakeConnector(), (fakes.x_positive,))
BLOCK = "name: r\ncomponents:\n  - name: g\n    plugin: fake\n    set: good\n    target: t\n"
CASES = [Case(id="a", input={"x": 3}), Case(id="b", input={"x": 1})]


@pytest.fixture
def env(stub_plugin_env, publish_set, tmp_path):
    publish_set("good", "fake", CASES)
    publish_set("bad", "fake", [Case(id="a", input={"x": -1})])
    return tmp_path


@pytest.fixture
def two_plugins(env, publish_set, monkeypatch, tmp_path):
    eps = [
        EntryPoint("fake", "tests.fakes:plugin", "evalcore.plugins"),
        EntryPoint("fake2", "tests.test_adversarial_release:PLUGIN2", "evalcore.plugins"),
    ]
    monkeypatch.setattr(registry, "entry_points", lambda group: eps)
    (tmp_path / "configs" / "fake2.yaml").write_text(
        "checks:\n  x_positive:\n    min_pass_rate: 1.0\n"
    )
    publish_set("good2", "fake2", CASES)  # same cases as "good" → same checksum
    return env


def write(tmp_path, data, name="m.yaml") -> str:
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else yaml.safe_dump(data))
    return str(path)


def manifest(tmp_path, comps, name="rel") -> release.Manifest:
    return release.load_manifest(write(tmp_path, {"name": name, "components": comps}, name))


def comp(name, set_, plugin="fake", required=True, version="1.0", **extra):
    return {
        "name": name,
        "plugin": plugin,
        "set": set_,
        "target": "http://t",
        "target_version": version,
        "required": required,
        **extra,
    }


def body(rec):
    return release.release_dict(rec)


def run_count(eng) -> int:
    with Session(eng) as s:
        return len(list(s.exec(select(Run))))


# ------------------------------------------------------------------ empty / malformed manifests
@pytest.mark.parametrize(
    "text",
    [
        "name: r\ncomponents: []\n",  # zero components
        "name: r\ncomponents:\n",  # components: null
        "name: r\n",  # components missing
        "",  # empty file → {}
        "- name: r\n",  # top level is a list
        "name: ''\ncomponents: [{name: g, plugin: fake, set: good, target: t}]\n",  # empty name
    ],
    ids=["empty-list", "null", "missing", "empty-file", "list", "empty-name"],
)
def test_manifest_without_usable_components_is_rejected(env, text):
    with pytest.raises(release.ReleaseError, match="invalid release manifest"):
        release.load_manifest(write(env, text))


def test_invalid_yaml_is_a_release_error(env):
    with pytest.raises(release.ReleaseError, match="invalid YAML"):
        release.load_manifest(write(env, "name: [unclosed\n"))


@pytest.mark.parametrize("field", ["name", "plugin", "set", "target"])
def test_empty_component_field_is_rejected(env, field):
    with pytest.raises(release.ReleaseError, match=field):
        manifest(env, [{**comp("g", "good"), field: ""}])


# ------------------------------------------------------------------ unregistered plugin
def test_unregistered_plugin_is_an_error_row_and_blocks(env):
    eng = db.get_engine()
    before = run_count(eng)
    rec = body(
        release.run_release(eng, manifest(env, [comp("g", "good"), comp("x", "good", "nope")]))
    )
    g, x = rec["components"]
    assert g["certified"] and not rec["certified"]
    assert x["error"].startswith("cannot evaluate") and x["run_id"] is None
    assert x["certified"] is False and x["reused"] is False
    assert "required component(s) not certified: x" in rec["reason"]
    assert run_count(eng) == before + 1  # only g ran; nothing was recorded for x


def test_unregistered_plugin_with_explicit_thresholds_names_the_plugin(env):
    th = env / "th.yaml"
    th.write_text("checks:\n  x_positive:\n    min_pass_rate: 1.0\n")
    c = comp("x", "good", "ghost", thresholds=str(th))
    x = body(release.run_release(db.get_engine(), manifest(env, [c])))["components"][0]
    assert "ghost" in x["error"] and "not registered" in x["error"] and x["run_id"] is None


def test_missing_thresholds_file_is_an_error_row(env):
    c = comp("g", "good", thresholds=str(env / "nope.yaml"))
    rec = body(release.run_release(db.get_engine(), manifest(env, [c])))
    assert not rec["certified"] and rec["components"][0]["error"].startswith("cannot evaluate")


# ------------------------------------------------------------------ reuse never crosses plugins
def test_identical_sets_for_two_plugins_share_a_checksum(two_plugins):
    a, b = testsets.load_published("good"), testsets.load_published("good2")
    assert a.checksum == b.checksum and a.plugin != b.plugin  # the precondition for the next tests


def test_reuse_never_crosses_plugins(two_plugins):
    eng = db.get_engine()
    fake = body(release.run_release(eng, manifest(two_plugins, [comp("g", "good")])))
    other = body(release.run_release(eng, manifest(two_plugins, [comp("g", "good2", "fake2")])))
    f, o = fake["components"][0], other["components"][0]
    assert not o["reused"] and o["run_id"] != f["run_id"]
    with Session(eng) as s:
        assert s.get(Run, o["run_id"]).plugin == "fake2"
        assert s.get(Run, f["run_id"]).plugin == "fake"
    again = body(release.run_release(eng, manifest(two_plugins, [comp("g", "good")])))
    assert again["components"][0]["run_id"] == f["run_id"]  # fake reuses its own run only


def test_set_for_another_plugin_is_an_error_when_forced(two_plugins):
    rec = release.run_release(
        db.get_engine(), manifest(two_plugins, [comp("g", "good", "fake2")]), force=True
    )
    g = body(rec)["components"][0]
    assert not rec.certified and "is for plugin 'fake'" in g["error"]


def test_set_for_another_plugin_is_an_error_even_with_a_reusable_run(two_plugins):
    eng = db.get_engine()
    release.run_release(eng, manifest(two_plugins, [comp("g", "good2", "fake2")]))  # run R
    rec = release.run_release(eng, manifest(two_plugins, [comp("g", "good", "fake2")]))
    g = body(rec)["components"][0]
    assert not g["reused"] and "error" in g and not rec.certified


# ------------------------------------------------------------------ verdict
def test_verdict_all_optional_is_not_certified_even_when_all_pass():
    comps = [
        {"name": "a", "required": False, "certified": True},
        {"name": "b", "required": False, "certified": True},
    ]
    assert release.verdict(comps) == (False, "no required component")
    assert release.verdict([]) == (False, "no required component")


def test_verdict_required_error_row_blocks_and_optional_is_named():
    comps = [
        {"name": "r", "required": True, "certified": True},
        {"name": "e", "required": True, "certified": False, "error": "cannot evaluate: x"},
        {"name": "o", "required": False, "certified": False},
    ]
    assert release.verdict(comps) == (False, "required component(s) not certified: e")
    assert release.verdict([comps[0], comps[2]]) == (
        True,
        "all 1 required component(s) certified; optional not certified (not blocking): o",
    )


def test_all_optional_release_through_run_release(env):
    rec = release.run_release(
        db.get_engine(),
        manifest(env, [comp("g", "good", required=False), comp("b", "bad", required=False)]),
    )
    b = body(rec)
    assert not rec.certified and b["reason"] == "no required component"
    assert [c["certified"] for c in b["components"]] == [True, False]  # still evaluated, shown


# ------------------------------------------------------------------ ${VAR} in non-string fields
def test_var_in_a_bool_field_is_expanded_then_validated(env, monkeypatch):
    path = write(
        env,
        BLOCK + "    required: ${REQ}\n",  # block style: unquoted ${..} is a plain scalar
    )
    monkeypatch.setenv("REQ", "maybe")
    with pytest.raises(release.ReleaseError, match=r"invalid release manifest(.|\n)*required"):
        release.load_manifest(path)
    monkeypatch.delenv("REQ")
    with pytest.raises(release.ReleaseError, match="not set or empty: REQ"):
        release.load_manifest(path)
    monkeypatch.setenv("REQ", "false")
    assert release.load_manifest(path).components[0].required is False


@pytest.mark.parametrize(
    ("line", "field"),
    [
        ("target_version: 1.0", "target_version"),  # YAML float in a str field
        ("target_version: 2", "target_version"),  # YAML int
        ("required: 3", "required"),  # not a bool
        ("thresholds: [a, b]", "thresholds"),
    ],
)
def test_non_string_scalars_in_string_fields_are_rejected(env, line, field):
    path = write(
        env, f"name: r\ncomponents:\n  - {{name: g, plugin: fake, set: good, target: t, {line}}}\n"
    )
    with pytest.raises(release.ReleaseError, match=f"invalid release manifest(.|\n)*{field}"):
        release.load_manifest(path)


def test_numeric_name_is_rejected(env):
    with pytest.raises(release.ReleaseError, match="name"):
        release.load_manifest(
            write(env, "name: 2024\ncomponents: [{name: g, plugin: fake, set: good, target: t}]\n")
        )


def test_var_value_is_not_expanded_twice(env, monkeypatch):
    path = write(
        env,
        "name: r\ncomponents:\n  - {name: g, plugin: fake, set: good, target: t,"
        " target_version: '${V}'}\n",
    )
    monkeypatch.setenv("V", "${SECRET}")
    monkeypatch.setenv("SECRET", "leaked")
    assert release.load_manifest(path).components[0].target_version == "${SECRET}"


def test_var_in_a_key_is_not_expanded_and_is_an_unknown_key(env, monkeypatch):
    monkeypatch.setenv("K", "thresholds")
    path = write(env, BLOCK + "    ${K}: x\n")
    with pytest.raises(release.ReleaseError, match=r"invalid release manifest(.|\n)*\$\{K\}"):
        release.load_manifest(path)


def test_var_in_a_number_inside_a_string_is_kept_as_text(env, monkeypatch):
    monkeypatch.setenv("PORT", "8001")
    path = write(
        env,
        "name: r\ncomponents:\n  - {name: g, plugin: fake, set: good,"
        " target: 'http://h:${PORT}/v1', target_version: '${PORT}'}\n",
    )
    c = release.load_manifest(path).components[0]
    assert (c.target, c.target_version) == ("http://h:8001/v1", "8001")


# ------------------------------------------------------------------ boundary, NA, error
def test_pass_rate_exactly_at_threshold_certifies(env, publish_set):
    publish_set("half", "fake", [Case(id="a", input={"x": 1}), Case(id="b", input={"x": -1})])
    th = env / "half.yaml"
    th.write_text("checks:\n  x_positive:\n    min_pass_rate: 0.5\n")
    rec = release.run_release(
        db.get_engine(), manifest(env, [comp("h", "half", thresholds=str(th))])
    )
    # 1 pass / 2 applicable = 0.5 == min_pass_rate 0.5 → pass (boundary passes)
    assert rec.certified and body(rec)["components"][0]["certified"]
    run = json.loads(_run(body(rec)["components"][0]["run_id"]).decision_json)
    x = next(c for c in run["checks"] if c["name"] == "x_positive")
    assert x["value"] == 0.5 and x["status"] == "pass"


def _run(run_id) -> Run:
    with Session(db.get_engine()) as s:
        return s.get(Run, run_id)


def _results(run_id) -> list[Result]:
    with Session(db.get_engine()) as s:
        return list(s.exec(select(Result).where(Result.run_id == run_id)))


def test_all_na_component_is_not_certified_and_values_are_none(env, publish_set):
    publish_set("empty", "fake", [Case(id="a", input={}), Case(id="b", input={})])  # no x
    rec = release.run_release(db.get_engine(), manifest(env, [comp("n", "empty")]))
    c = body(rec)["components"][0]
    rows = _results(c["run_id"])
    assert {r.status for r in rows} == {"na"} and {r.value for r in rows} == {None}
    assert not rec.certified and "no required check passed" in c["decision_reason"]


def test_raising_check_is_error_blocks_and_is_never_reused(env, monkeypatch):
    plug = fakes.make(fakes.x_positive, fakes.boom)
    monkeypatch.setattr(release.registry, "get_plugin", lambda name: plug)
    monkeypatch.setattr(release.runner.registry, "get_plugin", lambda name: plug)
    eng = db.get_engine()
    first = body(release.run_release(eng, manifest(env, [comp("g", "good")])))
    c = first["components"][0]
    boom = [r for r in _results(c["run_id"]) if r.check_name == "boom"]
    assert [r.status for r in boom] == ["error", "error"] and "check exploded" in boom[0].reason
    assert not first["certified"] and "boom (error)" in c["decision_reason"]
    again = body(release.run_release(eng, manifest(env, [comp("g", "good")])))["components"][0]
    assert not again["reused"] and again["run_id"] != c["run_id"]


def test_raising_connector_is_error_and_blocks(env, monkeypatch):
    plug = fakes.make(fail_ids={"b"})
    monkeypatch.setattr(release.registry, "get_plugin", lambda name: plug)
    monkeypatch.setattr(release.runner.registry, "get_plugin", lambda name: plug)
    rec = body(release.run_release(db.get_engine(), manifest(env, [comp("g", "good")])))
    c = rec["components"][0]
    conn = [r for r in _results(c["run_id"]) if r.check_name == "__connector__"]
    assert [(r.case_id, r.status) for r in conn] == [("b", "error")]
    assert not rec["certified"] and "target down" in conn[0].reason


def test_failure_while_looking_for_reuse_is_an_error_row_and_others_still_run(env, monkeypatch):
    calls = []

    def flaky(engine, c, checksum, cfg):
        calls.append(c.name)
        if c.name == "x":
            raise RuntimeError("db locked")
        return None

    monkeypatch.setattr(release, "find_reusable", flaky)
    rec = body(
        release.run_release(db.get_engine(), manifest(env, [comp("x", "good"), comp("g", "good")]))
    )
    x, g = rec["components"]
    assert calls == ["x", "g"] and "RuntimeError: db locked" in x["error"]
    assert g["certified"] and g["run_id"] and not rec["certified"]


# ------------------------------------------------------------------ determinism
def test_two_forced_releases_give_identical_verdicts(env):
    eng = db.get_engine()
    m = manifest(env, [comp("g", "good"), comp("b", "bad", required=False)])

    def verdicts():
        rec = body(release.run_release(eng, m, force=True))
        comps = [
            (c["name"], c["certified"], c["decision_reason"], c["set"]) for c in rec["components"]
        ]
        rows = [
            sorted((r.check_name, r.case_id, r.status, r.value) for r in _results(c["run_id"]))
            for c in rec["components"]
        ]
        return rec["certified"], rec["reason"], comps, rows, rec["manifest_hash"]

    first, second = verdicts(), verdicts()
    assert first == second


def test_manifest_hash_ignores_yaml_key_order(env):
    a = write(
        env, "name: r\ncomponents: [{name: g, plugin: fake, set: good, target: t}]\n", "a.yaml"
    )
    b = write(
        env, "components: [{target: t, set: good, plugin: fake, name: g}]\nname: r\n", "b.yaml"
    )
    ha = release.manifest_hash(release.load_manifest(a))
    assert ha == release.manifest_hash(release.load_manifest(b))
