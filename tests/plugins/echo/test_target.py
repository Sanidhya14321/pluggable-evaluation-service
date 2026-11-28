"""The echo connector against the real echo_target app (in-process), healthy and faulty."""

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.echo_target.main import app as target_app
from evalcore import decide, runner
from evalcore.models import Case, TargetConfig
from plugins.echo.plugin import plugin

CASES = [
    Case(id="ok-status", input={"path": "/ok"}, expected={"status": 200}),
    Case(id="ok-body", input={"path": "/ok"}, expected={"status": 200, "contains": "ok"}),
    Case(id="slow", input={"path": "/slow"}, expected={"status": 200, "contains": "slow"}),
    Case(id="fail-is-500", input={"path": "/fail"}, expected={"status": 500, "contains": "fail"}),
    Case(id="ok-body-only", input={"path": "/ok"}, expected={"contains": "ok"}),
]


@pytest.fixture
def in_process_target(monkeypatch):
    client = TestClient(target_app, base_url="http://echo")
    monkeypatch.setenv("SLOW_MS", "5")
    monkeypatch.setattr(httpx, "get", lambda url, **kw: client.get(url))
    return TargetConfig(url="http://echo")


def _run(publish_set, target):
    ts = publish_set("echo", "echo", CASES)
    return runner.run(ts, plugin, target, decide.load_thresholds(decide.default_path("echo")))


def test_healthy_target_certifies(publish_set, in_process_target, monkeypatch):
    monkeypatch.delenv("ECHO_FAULT", raising=False)
    out = _run(publish_set, in_process_target)
    assert out.decision.certified, out.decision.reason
    statuses = {(r.check_name, r.case_id): r.status for r in out.results}
    assert statuses[("body_contains", "ok-status")] == "na"
    assert statuses[("status_ok", "ok-body-only")] == "na"
    assert out.metrics["latency_ms"]["n"] == 5


def test_faulty_target_not_certified_with_named_reasons(
    publish_set, in_process_target, monkeypatch
):
    monkeypatch.setenv("ECHO_FAULT", "1")
    out = _run(publish_set, in_process_target)
    assert not out.decision.certified
    failing = sorted(r.case_id for r in out.results if r.status == "fail")
    assert failing == ["ok-body", "ok-body", "ok-body-only", "ok-status"]
    reasons = {r.reason for r in out.results if r.status == "fail"}
    assert "GET /ok returned 503, expected 200" in reasons
