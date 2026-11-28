"""Adversarial tests for changes after be0e112: connector MAX_BODY / preview / URL joining,
the review hash enforced through the CLI, and the repo's published echo set + thresholds."""

import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from evalcore import decide, runner, testsets
from evalcore.cli import app
from evalcore.models import Case, TargetConfig, TestSet
from evalcore.plugin_api import CheckContext
from plugins.echo.checks import body_contains
from plugins.echo.connector import MAX_BODY, RAW_PREVIEW, HttpGetConnector
from plugins.echo.plugin import plugin

REPO = Path(__file__).resolve().parents[3]
CTX = CheckContext(run_id="t", check_name="x", threshold_cfg=None, seed=42)
TARGET = TargetConfig(url="http://echo")
cli = CliRunner()


@pytest.fixture
def canned(monkeypatch):
    """httpx.get returns a fixed response; returns the list of requested URLs."""
    seen: list[str] = []

    def install(status=200, text=""):
        def fake_get(url, **kw):
            seen.append(url)
            return httpx.Response(
                status,
                content=text.encode("utf-8"),
                headers={"content-type": "text/plain; charset=utf-8"},
                request=httpx.Request("GET", url),
            )

        monkeypatch.setattr(httpx, "get", fake_get)
        return seen

    return install


def _rows(out, name):
    return [r for r in out.results if r.check_name == name]


# =========================================================================== constants
def test_limits_are_the_documented_values():
    assert MAX_BODY == 1_000_000 and RAW_PREVIEW == 4000


# =========================================================================== preview boundary
def test_body_exactly_raw_preview_is_not_truncated(canned):
    # len = 4000 = RAW_PREVIEW → 4000 > 4000 is False → not truncated, preview == body
    canned(200, "b" * 4000)
    obs = HttpGetConnector().invoke(Case(id="p", input={"path": "/p"}), TARGET)
    assert obs.raw["body_length"] == 4000
    assert obs.raw["body_truncated"] is False
    assert obs.raw["body"] == obs.output["body"] == "b" * 4000


def test_body_one_over_preview_is_truncated_but_checks_see_all(canned):
    # len = 4001 → preview 4000, truncated True; needle "Z" is char 4001, only in output
    canned(200, "b" * 4000 + "Z")
    case = Case(id="p", input={"path": "/p"}, expected={"contains": "Z"})
    obs = HttpGetConnector().invoke(case, TARGET)
    assert obs.raw["body_length"] == 4001 and obs.raw["body_truncated"] is True
    assert "Z" not in obs.raw["body"] and len(obs.raw["body"]) == 4000
    assert body_contains.evaluate(case, obs, CTX).status == "pass"


def test_raw_preview_is_bounded_for_large_body(canned):
    # 500_000 chars < MAX_BODY: allowed; raw keeps 4000, records full length 500_000
    canned(200, "c" * 500_000)
    obs = HttpGetConnector().invoke(Case(id="l", input={"path": "/l"}), TARGET)
    assert len(obs.raw["body"]) == 4000
    assert obs.raw["body_length"] == 500_000 and obs.raw["body_truncated"] is True
    assert len(obs.output["body"]) == 500_000
    assert len(json.dumps(obs.raw)) < 10_000  # stored evidence stays small


# =========================================================================== MAX_BODY boundary
def test_body_exactly_max_body_is_accepted(canned):
    # len = 1_000_000 = MAX_BODY → 1_000_000 > 1_000_000 is False → no raise
    canned(200, "d" * MAX_BODY)
    case = Case(id="m", input={"path": "/m"}, expected={"contains": "d"})
    obs = HttpGetConnector().invoke(case, TARGET)
    assert obs.raw["body_length"] == 1_000_000
    assert body_contains.evaluate(case, obs, CTX).status == "pass"


def test_body_one_over_max_body_raises_in_connector(canned):
    # len = 1_000_001 > 1_000_000 → ValueError naming both numbers
    canned(200, "d" * (MAX_BODY + 1))
    with pytest.raises(ValueError, match=r"1000001 chars, over MAX_BODY=1000000"):
        HttpGetConnector().invoke(Case(id="m", input={"path": "/m"}), TARGET)


def test_oversized_body_is_error_in_run_and_not_certified(canned, publish_set):
    # expected status 200 and contains "d" would both PASS on this body if cut silently;
    # instead the connector raises → connector error + both case checks error → not certified
    canned(200, "d" * (MAX_BODY + 1))
    ts = publish_set(
        "echo",
        "echo",
        [Case(id="huge", input={"path": "/huge"}, expected={"status": 200, "contains": "d"})],
    )
    th = {"status_ok": {"min_pass_rate": 1.0}, "body_contains": {"min_pass_rate": 1.0}}
    out = runner.run(ts, plugin, TARGET, th)
    (conn,) = _rows(out, decide.CONNECTOR_CHECK)
    assert conn.status == "error" and "MAX_BODY" in conn.reason
    for name in ("status_ok", "body_contains"):
        (r,) = _rows(out, name)
        assert r.status == "error", f"{name} silently {r.status} on an oversized body"
        assert r.value is None
    assert not out.decision.certified


def test_oversized_body_error_is_deterministic(canned, publish_set):
    canned(200, "d" * (MAX_BODY + 1))
    ts = publish_set(
        "echo", "echo", [Case(id="huge", input={"path": "/h"}, expected={"status": 200})]
    )
    th = {"status_ok": {"min_pass_rate": 1.0}}

    def key(o):
        return [(r.check_name, r.case_id, r.status, r.value, r.reason) for r in o.results]

    a, b = runner.run(ts, plugin, TARGET, th, seed=1), runner.run(ts, plugin, TARGET, th, seed=1)
    assert key(a) == key(b) and a.decision.certified is b.decision.certified is False


# =========================================================================== URL joining
@pytest.mark.parametrize(
    "base,path,expected",
    [
        ("http://echo", "ok", "http://echo/ok"),  # no leading slash → "/ok"
        ("http://echo", "/ok", "http://echo/ok"),
        ("http://echo/", "ok", "http://echo/ok"),
        ("http://echo/", "/ok", "http://echo/ok"),  # no "//ok"
        ("http://echo/api", "ok", "http://echo/api/ok"),  # base path preserved
        ("http://echo/api/", "/ok", "http://echo/api/ok"),
    ],
)
def test_url_join_normalises_slashes(canned, base, path, expected):
    seen = canned(200, "ok")
    obs = HttpGetConnector().invoke(Case(id="u", input={"path": path}), TargetConfig(url=base))
    assert seen == [expected] and obs.raw["url"] == expected


def test_path_without_leading_slash_passes_against_real_target(publish_set, monkeypatch):
    from fastapi.testclient import TestClient

    from apps.echo_target.main import app as target_app

    client = TestClient(target_app, base_url="http://echo")
    monkeypatch.delenv("ECHO_FAULT", raising=False)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: client.get(url))
    case = Case(id="noslash", input={"path": "ok"}, expected={"status": 200, "contains": "ok"})
    th = {"status_ok": {"min_pass_rate": 1.0}, "body_contains": {"min_pass_rate": 1.0}}
    out = runner.run(publish_set("echo", "echo", [case]), plugin, TARGET, th)
    assert [r.status for r in _rows(out, "status_ok")] == ["pass"]
    assert out.decision.certified


# =========================================================================== review hash via CLI
def _draft(ts_root):
    cases = [
        Case(id="a", input={"path": "/ok"}, expected={"status": 200}, source="llm"),
        Case(id="b", input={"path": "/fail"}, expected={"status": 500}, source="llm"),
    ]
    testsets.save_draft(TestSet(name="d", plugin="echo", cases=cases), ts_root)
    return ts_root / "d" / "draft.json"


def _edit(path: Path, case_id: str, **changes):
    data = json.loads(path.read_text())
    for c in data["cases"]:
        if c["id"] == case_id:
            c.update(changes)
    path.write_text(json.dumps(data, indent=2))


def test_cli_review_sets_reviewed_hash_matching_content(ts_root):
    path = _draft(ts_root)
    res = cli.invoke(app, ["testset", "review", "d", "--all-after-reading", "--by", "alice"])
    assert res.exit_code == 0 and "2/2 reviewed" in res.output
    ts = testsets.load_draft("d", ts_root)
    for c in ts.cases:
        assert c.reviewed and c.reviewed_by == "alice"
        assert c.reviewed_hash == testsets.case_hash(c) and len(c.reviewed_hash) == 64
    assert json.loads(path.read_text())["cases"][0]["reviewed_hash"]


def test_cli_publish_refuses_expected_edited_after_review(ts_root):
    path = _draft(ts_root)
    cli.invoke(app, ["testset", "review", "d", "--all-after-reading", "--by", "alice"])
    _edit(path, "b", expected={"status": 200})  # 500 → 200 by hand, after review
    res = cli.invoke(app, ["testset", "publish", "d"])
    assert res.exit_code == 2
    assert "edited after review" in res.output and "'b'" in res.output
    assert testsets.published_versions("d", ts_root) == []
    assert path.exists()  # draft is kept


def test_cli_publish_refuses_input_edited_after_review(ts_root):
    path = _draft(ts_root)
    cli.invoke(app, ["testset", "review", "d", "--all-after-reading", "--by", "alice"])
    _edit(path, "a", input={"path": "/slow"})
    res = cli.invoke(app, ["testset", "publish", "d"])
    assert res.exit_code == 2 and "edited after review" in res.output


def test_cli_publish_allows_reviewed_by_only_edit(ts_root):
    path = _draft(ts_root)
    cli.invoke(app, ["testset", "review", "d", "--all-after-reading", "--by", "alice"])
    _edit(path, "a", reviewed_by="bob")  # reviewer metadata is excluded from the hash
    res = cli.invoke(app, ["testset", "publish", "d"])
    assert res.exit_code == 0 and "published d@v1" in res.output
    v1 = testsets.load_published("d", 1, ts_root)
    assert [c.reviewed_by for c in v1.cases] == ["bob", "alice"]


def test_cli_rereview_after_edit_allows_publish(ts_root):
    path = _draft(ts_root)
    cli.invoke(app, ["testset", "review", "d", "--all-after-reading", "--by", "alice"])
    _edit(path, "b", expected={"status": 200})
    assert cli.invoke(app, ["testset", "publish", "d"]).exit_code == 2
    assert (
        cli.invoke(app, ["testset", "review", "d", "--case", "b", "--by", "alice"]).exit_code == 0
    )
    assert cli.invoke(app, ["testset", "publish", "d"]).exit_code == 0


def test_hand_set_reviewed_true_without_hash_is_refused(ts_root):
    path = _draft(ts_root)
    for cid in ("a", "b"):
        _edit(path, cid, reviewed=True, reviewed_by="mallory")  # no reviewed_hash
    res = cli.invoke(app, ["testset", "publish", "d"])
    assert res.exit_code == 2 and "unreviewed" in res.output


# =========================================================================== repo artefacts
def test_repo_echo_v1_loads_and_verifies():
    ts = testsets.load_published("echo", 1, REPO / "testsets")
    assert ts.checksum.startswith("50851b9c")
    assert ts.checksum == testsets.checksum(ts.cases)
    assert ts.status == "published" and ts.version == 1 and ts.plugin == "echo"
    assert len(ts.cases) == 5
    assert len({c.id for c in ts.cases}) == 5


def test_repo_echo_v1_every_case_reviewed_with_matching_hash():
    ts = testsets.load_published("echo", "latest", REPO / "testsets")
    for c in ts.cases:
        assert c.reviewed and c.reviewed_by, c.id
        assert c.reviewed_hash == testsets.case_hash(c), f"{c.id} edited after review"
        assert testsets.is_reviewed(c)


def test_repo_echo_yaml_loads_through_decide():
    th = decide.load_thresholds(REPO / "configs" / "thresholds" / "echo.yaml")
    assert set(th) == {"status_ok", "body_contains", "latency_p95_ms"}
    assert th["status_ok"]["min_pass_rate"] == 1.0
    assert th["body_contains"]["min_pass_rate"] == 1.0
    assert th["latency_p95_ms"]["max"] == 1000
    assert all(th[n].get("required") is True for n in th)


def test_large_body_without_contains_is_na_value_none(canned, publish_set):
    # 4001-char body (truncated preview) but no "contains" key → body_contains NA, not 0/fail
    canned(200, "e" * 4001)
    ts = publish_set("echo", "echo", [Case(id="n", input={"path": "/n"}, expected={"status": 200})])
    out = runner.run(ts, plugin, TARGET, {"status_ok": {"min_pass_rate": 1.0}, "body_contains": {}})
    (r,) = _rows(out, "body_contains")
    assert r.status == "na" and r.value is None
    s = next(c for c in out.decision.checks if c.name == "body_contains")
    assert s.status == "na" and s.value is None
