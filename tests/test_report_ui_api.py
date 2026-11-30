"""What the new frontend needs from the core (Part 6 step 2): structured verdict data, the
threshold in force, the test-set catalog and the read-only review queue."""

import math

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from pydantic import ValidationError

from evalcore import db, decide, testsets
from evalcore.api import create_app
from evalcore.models import DATA_MAX_BYTES, Case, TestSet, Verdict
from tests.conftest import auth_headers


# --------------------------------------------------------------------------- Verdict.data
def test_data_rides_on_pass_and_fail():
    v = Verdict.passed("ok", "run/1", value=0.5, data={"bins": [{"p": 0.1, "n": 3}]})
    assert v.data == {"bins": [{"p": 0.1, "n": 3}]}
    assert Verdict.failed("no", "run/1").data is None


@pytest.mark.parametrize("ctor", [Verdict.na, Verdict.error])
def test_na_and_error_cannot_carry_data(ctor):
    v = ctor("nothing measured", "run/1")
    with pytest.raises(ValidationError, match="cannot carry data"):
        Verdict.model_validate({**v.model_dump(), "data": {"x": 1}})


@pytest.mark.parametrize("bad", [{"x": math.nan}, {"x": math.inf}, {"x": object()}])
def test_data_must_be_finite_json(bad):
    with pytest.raises(ValidationError, match="JSON-serialisable"):
        Verdict.passed("ok", "run/1", data=bad)


def test_data_size_is_capped():
    with pytest.raises(ValidationError, match="max"):
        Verdict.passed("ok", "run/1", data={"s": "x" * DATA_MAX_BYTES})


# --------------------------------------------------------------------------- thresholds
class _Row:
    def __init__(self, status, value=None):
        self.check_name, self.status, self.value = "c", status, value
        self.ci_low = self.ci_high = None
        self.low_confidence, self.reason = False, "r"


def test_case_level_summary_records_default_pass_rate():
    d = decide.decide([_Row("pass")], {"c": {}}, {"c": "case"}, seed=42)
    assert d.checks[0].threshold == {"min_pass_rate": 1.0}


def test_run_level_summary_records_min_and_max():
    d = decide.decide([_Row("pass", 3.0)], {"c": {"min": 1, "max": 5}}, {"c": "run"}, seed=42)
    assert d.checks[0].threshold == {"min": 1.0, "max": 5.0}


def test_pass_fail_gate_records_an_empty_threshold_not_none():
    """{} = recorded, no numeric bound; None is reserved for decisions made before Part 6."""
    d = decide.decide([_Row("pass", 3.0)], {"c": {"required": True}}, {"c": "run"}, seed=42)
    assert d.checks[0].threshold == {}


def test_old_decisions_without_threshold_still_load():
    old = '{"certified":true,"reason":"r","checks":[{"name":"c","level":"run","required":true,'
    old += '"status":"pass","reason":"r"}]}'
    assert decide.Decision.model_validate_json(old).checks[0].threshold is None


# --------------------------------------------------------------------------- migration
def test_add_missing_columns_upgrades_an_old_result_table(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    db.get_engine(url)
    with sa.create_engine(url).begin() as c:  # the result table as it was before data_json
        c.execute(sa.text("ALTER TABLE result DROP COLUMN data_json"))
    upgraded = db.get_engine(url)
    cols = {c["name"] for c in sa.inspect(upgraded).get_columns("result")}
    assert "data_json" in cols
    assert db.add_missing_columns(upgraded) == []  # idempotent


# --------------------------------------------------------------------------- test sets
def test_names_finds_nested_sets(ts_root):
    for name in ("top", "rag/policies", "chat/banking"):
        testsets.save_draft(TestSet(name=name, plugin="p", cases=[Case(id="a")]), ts_root)
    (ts_root / "rag" / "notes").mkdir()  # a directory with no set file is not a set
    assert testsets.names(ts_root) == ["chat/banking", "rag/policies", "top"]


def test_draft_view_counts_and_blocker(ts_root):
    cases = [Case(id="a", source="llm"), Case(id="b")]
    testsets.save_draft(TestSet(name="s", plugin="p", cases=cases), ts_root)
    testsets.review("s", ["b"], by="alice", root=ts_root)
    view = testsets.draft_view("s", ts_root)
    assert view["counts"] == {"cases": 2, "reviewed": 1, "unreviewed": 1}
    assert [c["is_reviewed"] for c in view["cases"]] == [False, True]
    assert "1 unreviewed case(s): ['a']" in view["publish_blocker"]
    testsets.review("s", ["a"], by="alice", root=ts_root)
    assert testsets.publish_blocker("s", ts_root) is None


def test_edit_after_review_is_flagged(ts_root):
    testsets.save_draft(TestSet(name="s", plugin="p", cases=[Case(id="a")]), ts_root)
    ts = testsets.review("s", all_cases=True, by="alice", root=ts_root)
    edited = ts.cases[0].model_copy(update={"input": {"q": "changed"}})
    testsets.save_draft(ts.model_copy(update={"cases": [edited]}), ts_root)
    case = testsets.draft_view("s", ts_root)["cases"][0]
    assert case["edited_after_review"] and not case["is_reviewed"]


def test_publish_still_refuses_with_the_same_reason(ts_root):
    testsets.save_draft(TestSet(name="s", plugin="p", cases=[Case(id="a")]), ts_root)
    blocker = testsets.publish_blocker("s", ts_root)
    with pytest.raises(testsets.UnreviewedCasesError) as exc:
        testsets.publish("s", ts_root)
    assert str(exc.value) == blocker


# --------------------------------------------------------------------------- API
@pytest.fixture
def client(stub_plugin_env, publish_set, ts_root, tmp_path, allow_stub_targets):
    publish_set("grp/s", "fake", [Case(id="ok", input={"x": 1}), Case(id="bad", input={"x": -5})])
    testsets.fork("grp/s", ts_root)
    engine = db.get_engine(f"sqlite:///{tmp_path / 'api.db'}")
    return TestClient(create_app(engine), headers=auth_headers(engine, "runner"))


def test_nested_sets_are_mirrored_at_startup(client):
    assert [r["name"] for r in client.get("/testsets").json()] == ["grp/s"]


def test_catalog_lists_versions_and_draft(client):
    (entry,) = client.get("/testsets/catalog").json()
    assert entry["name"] == "grp/s"
    assert [v["version"] for v in entry["versions"]] == [1]
    assert len(entry["versions"][0]["checksum"]) == 64 and entry["versions"][0]["cases"] == 2
    # a fork copies reviewed cases unchanged: still reviewed, but identical to v1
    assert "identical to v1" in entry["draft"]["publish_blocker"]


def test_draft_endpoint_and_404(client):
    view = client.get("/testsets/grp/s/draft").json()
    assert view["parent_version"] == 1 and view["counts"]["cases"] == 2
    assert client.get("/testsets/nope/draft").status_code == 404


def test_review_and_publish_need_the_reviewer_role(client):
    """The client holds a runner key: review and publish are refused server-side (403)."""
    ok = {"case_ids": ["ok"], "decision": "approve"}
    assert client.post("/testsets/grp/s/review", json=ok).status_code == 403
    assert client.post("/testsets/grp/s/publish").status_code == 403
    assert client.post("/testsets/grp/s/draft", json={}).status_code == 405  # no such write


def test_check_view_has_threshold_and_failing_context(client):
    run = client.post(
        "/runs",
        json={
            "plugin": "fake",
            "set": "grp/s@1",
            "target": "http://stub",
            "target_version": "stub@1",
        },
    )
    run_id = run.json()["run"]["id"]
    chk = client.get(f"/runs/{run_id}/checks/x_positive").json()
    assert chk["threshold"] == {"min_pass_rate": 1.0}
    assert chk["plugin"] == "fake" and chk["data"] is None  # case level: no run data
    (ctx,) = chk["context"]
    assert ctx["case_id"] == "bad" and ctx["input"] == {"x": -5} and ctx["output_note"] is None
    case = client.get(f"/runs/{run_id}/cases/bad").json()
    assert case["plugin"] == "fake"


def test_latency_check_carries_its_distribution(client, tmp_path):
    cfg = tmp_path / "configs" / "fake.yaml"
    cfg.write_text(cfg.read_text() + "  latency_p95_ms:\n    max: 1000000\n")
    run = client.post(
        "/runs",
        json={
            "plugin": "fake",
            "set": "grp/s@1",
            "target": "http://stub",
            "target_version": "stub@1",
        },
    )
    chk = client.get(f"/runs/{run.json()['run']['id']}/checks/latency_p95_ms").json()
    dist = chk["data"]["distribution"]
    assert dist["unit"] == "ms" and dist["samples"] == sorted(dist["samples"])
    assert len(dist["samples"]) == 2 and dist["p95"] == pytest.approx(chk["value"])
    assert chk["threshold"] == {"max": 1000000.0}
    assert "mean" not in dist  # latency is p50/p95 only (rule 5)


# --------------------------------------------------------------------------- review fixes
@pytest.mark.parametrize("bad", ["/tmp/x", "../x", "a/../../x", "a/./../..", "", "a//b"])
def test_set_names_cannot_leave_the_root(ts_root, bad):
    with pytest.raises(testsets.TestSetError, match="invalid test set name"):
        testsets.has_draft(bad, ts_root)


def test_nested_names_still_work(ts_root):
    testsets.save_draft(TestSet(name="rag/policies", plugin="p", cases=[Case(id="a")]), ts_root)
    assert testsets.has_draft("rag/policies", ts_root)


def test_draft_endpoint_refuses_path_traversal(client, tmp_path):
    outside = tmp_path / "outside"
    testsets.save_draft(TestSet(name="x", plugin="p", cases=[Case(id="a")]), outside)
    target = str(outside / "x").lstrip("/")
    assert (outside / "x" / "draft.json").exists()
    for path in (
        f"/testsets/{target}/draft",
        "/testsets/%2F" + target.replace("/", "%2F") + "/draft",
        "/testsets/" + "..%2F" * 12 + target + "/draft",
        "/testsets/grp/..%2F..%2Fx/draft",
    ):
        res = client.get(path)
        assert res.status_code == 404 and res.json()["detail"] == "no such draft", path


def test_catalog_survives_a_tampered_version(client, ts_root):
    path = ts_root / "grp" / "s" / "v1.json"
    path.chmod(0o644)
    path.write_text(path.read_text().replace('"x": -5', '"x": -6'))
    (entry,) = client.get("/testsets/catalog").json()
    (v1,) = entry["versions"]
    assert v1["checksum"] is None and "immutable" in v1["error"]


def test_case_level_threshold_says_which_value_each_bound_applies_to():
    cfg = {"c": {"min": 0.6, "min_pass_rate": 0.9}}
    d = decide.decide([_Row("pass", 0.9)], cfg, {"c": "case"}, seed=42)
    assert d.checks[0].threshold == {"min_pass_rate": 0.9, "per_case": {"min": 0.6}}


def test_connector_failures_are_a_recorded_gate():
    row = _Row("error")
    row.check_name = decide.CONNECTOR_CHECK
    d = decide.decide([row], {}, {}, seed=42)
    assert d.checks[0].name == decide.CONNECTOR_CHECK and d.checks[0].threshold == {}


def test_many_latency_samples_never_turn_a_pass_into_error():
    """Display data must not change a status: 4,000 samples are downsampled, labelled."""
    from evalcore import runner
    from evalcore.models import Observation
    from evalcore.plugin_api import CheckContext

    obs = [Observation(output=None, latency_ms=float(i % 97) + 0.123456) for i in range(4000)]
    ctx = CheckContext("r", "latency_p95_ms", {"max": 1000}, 42)
    v = Verdict.model_validate(runner._builtin_verdict("latency_p95_ms", obs, ctx).model_dump())
    dist = v.data["distribution"]
    assert v.status == "pass"
    assert dist["n"] == 4000 and dist["downsampled"] and len(dist["samples"]) == 1000
    assert dist["samples"][0] == min(o.latency_ms for o in obs)
    assert dist["samples"][-1] == max(o.latency_ms for o in obs)
