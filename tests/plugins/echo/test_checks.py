"""Echo checks: normal, NA and error cases."""

import pytest

from evalcore import runner
from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import CheckContext
from plugins.echo.checks import body_contains, status_ok
from plugins.echo.plugin import plugin

CTX = CheckContext(run_id="t", check_name="x", threshold_cfg=None, seed=42)


def _obs(status=200, body="ok"):
    return Observation(output={"status_code": status, "body": body}, raw={}, latency_ms=1.0)


def test_status_ok_pass_fail_and_reason():
    case = Case(id="a", input={"path": "/ok"}, expected={"status": 200})
    assert status_ok.evaluate(case, _obs(200), CTX).status == "pass"
    v = status_ok.evaluate(case, _obs(503), CTX)
    assert v.status == "fail" and v.reason == "GET /ok returned 503, expected 200"
    assert v.evidence == "run/t/case/a"


def test_status_ok_na_without_expected_status():
    v = status_ok.evaluate(Case(id="a", expected={"contains": "ok"}), _obs(), CTX)
    assert v.status == "na" and v.value is None


def test_body_contains_pass_fail():
    case = Case(id="a", input={"path": "/ok"}, expected={"contains": "ok"})
    assert body_contains.evaluate(case, _obs(body="all ok"), CTX).status == "pass"
    v = body_contains.evaluate(case, _obs(body="degraded"), CTX)
    assert v.status == "fail" and "'degraded'" in v.reason and "lacks 'ok'" in v.reason


@pytest.mark.parametrize("expected", [{}, {"status": 200}, {"contains": ""}])
def test_body_contains_na_without_contains(expected):
    v = body_contains.evaluate(Case(id="a", expected=expected), _obs(), CTX)
    assert v.status == "na" and v.value is None


def test_malformed_observation_raises_so_runner_records_error():
    with pytest.raises(KeyError):
        body_contains.evaluate(
            Case(id="a", expected={"contains": "x"}), Observation(output={}), CTX
        )


def test_connector_down_is_error_and_not_certified(publish_set):
    ts = publish_set(
        "echo", "echo", [Case(id="a", input={"path": "/ok"}, expected={"status": 200})]
    )
    th = {"status_ok": {}, "body_contains": {}}
    out = runner.run(ts, plugin, TargetConfig(url="http://127.0.0.1:9", timeout_s=1), th)
    assert {r.status for r in out.results} == {"error"}
    assert not out.decision.certified
