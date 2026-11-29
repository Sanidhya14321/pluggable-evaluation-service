"""Adversarial tests for the echo plugin: wrong status codes, unicode / large bodies, missing
path, target unreachable with the latency gate on, and determinism of the echo verdicts."""

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.echo_target.main import app as target_app
from evalcore import decide, runner
from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import CheckContext
from plugins.echo.checks import body_contains, status_ok
from plugins.echo.connector import HttpGetConnector
from plugins.echo.plugin import plugin

CTX = CheckContext(run_id="t", check_name="x", threshold_cfg=None, seed=42)
TARGET = TargetConfig(url="http://echo")


def _echo_th():
    return decide.load_thresholds(decide.default_path("echo"))


def _rows(out, name):
    return [r for r in out.results if r.check_name == name]


def _summary(out, name):
    return next(c for c in out.decision.checks if c.name == name)


@pytest.fixture
def in_process_target(monkeypatch):
    client = TestClient(target_app, base_url="http://echo")
    monkeypatch.setenv("SLOW_MS", "5")
    monkeypatch.delenv("ECHO_FAULT", raising=False)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: client.get(url))
    return TARGET


@pytest.fixture
def canned(monkeypatch):
    """Make httpx.get return a fixed response; records requested URLs."""
    seen: list[str] = []

    def install(status=200, text="", content_type="text/plain; charset=utf-8"):
        def fake_get(url, **kw):
            seen.append(url)
            return httpx.Response(
                status,
                content=text.encode("utf-8"),
                headers={"content-type": content_type},
                request=httpx.Request("GET", url),
            )

        monkeypatch.setattr(httpx, "get", fake_get)
        return seen

    return install


# =========================================================================== 500 vs 200
def test_real_target_500_when_200_expected_fails_with_named_reason(publish_set, in_process_target):
    cases = [
        Case(id="fail-200", input={"path": "/fail"}, expected={"status": 200}),
        Case(id="ok", input={"path": "/ok"}, expected={"status": 200, "contains": "ok"}),
    ]
    out = runner.run(publish_set("echo", "echo", cases), plugin, in_process_target, _echo_th())
    r = next(r for r in out.results if (r.check_name, r.case_id) == ("status_ok", "fail-200"))
    assert r.status == "fail" and r.value is None
    assert r.reason == "GET /fail returned 500, expected 200"
    assert r.evidence.endswith("/case/fail-200")
    # status_ok: 1 pass / 2 applicable = 0.5 < 1.0 → fail
    s = _summary(out, "status_ok")
    assert s.status == "fail" and s.value == 0.5
    assert not out.decision.certified and "status_ok (fail)" in out.decision.reason


def test_500_is_a_fail_not_an_error(canned, publish_set):
    # an HTTP 500 is a valid observation of a broken target: the check fails, it does not crash
    canned(500, "Internal Server Error")
    ts = publish_set("echo", "echo", [Case(id="a", input={"path": "/x"}, expected={"status": 200})])
    out = runner.run(ts, plugin, TARGET, _echo_th())
    assert not _rows(out, decide.CONNECTOR_CHECK)
    (r,) = _rows(out, "status_ok")
    assert r.status == "fail" and "returned 500, expected 200" in r.reason


def test_expected_500_on_fail_endpoint_passes(publish_set, in_process_target):
    case = Case(id="f", input={"path": "/fail"}, expected={"status": 500, "contains": "fail"})
    out = runner.run(publish_set("echo", "echo", [case]), plugin, in_process_target, _echo_th())
    assert {r.check_name: r.status for r in out.results if r.case_id == "f"} == {
        "status_ok": "pass",
        "body_contains": "pass",
    }
    assert out.decision.certified, out.decision.reason


# =========================================================================== unicode / large
@pytest.mark.parametrize(
    "body,needle",
    [
        ("héllo wörld", "wörld"),
        ("状态: 正常 ✓", "正常"),
        ("emoji 🚀 launch", "🚀"),
        ("Ελληνικά και русский", "русский"),
    ],
)
def test_body_contains_unicode_through_the_connector(canned, body, needle):
    canned(200, body)
    obs = HttpGetConnector().invoke(Case(id="u", input={"path": "/u"}), TARGET)
    assert obs.output["body"] == body
    v = body_contains.evaluate(
        Case(id="u", input={"path": "/u"}, expected={"contains": needle}), obs, CTX
    )
    assert v.status == "pass", v.reason


def test_body_contains_unicode_needle_absent_fails_with_repr():
    obs = Observation(output={"status_code": 200, "body": "café"}, raw={})
    v = body_contains.evaluate(Case(id="u", expected={"contains": "cafe"}), obs, CTX)
    # "café" != "cafe": NFC é is a different code point → fail
    assert v.status == "fail" and "lacks 'cafe'" in v.reason


def test_body_contains_large_body_needle_near_start_passes_and_reason_is_truncated():
    body = "needle" + "x" * 1_000_000
    obs = Observation(output={"status_code": 200, "body": body}, raw={})
    assert (
        body_contains.evaluate(Case(id="b", expected={"contains": "needle"}), obs, CTX).status
        == "pass"
    )
    v = body_contains.evaluate(Case(id="b", expected={"contains": "absent"}), obs, CTX)
    # reason shows body[:80] only: repr of 80 chars + quotes ≈ 82, plus prefix/suffix < 200
    assert v.status == "fail" and len(v.reason) < 200


def test_connector_keeps_whole_large_body_so_needle_at_end_is_found(canned):
    # 5000 chars of padding then the needle at offset 5000. The target DID return it, so
    # body_contains must not fail with "body ... lacks 'END-MARKER'".
    body = "a" * 5000 + "END-MARKER"
    canned(200, body)
    case = Case(id="big", input={"path": "/big"}, expected={"contains": "END-MARKER"})
    obs = HttpGetConnector().invoke(case, TARGET)
    v = body_contains.evaluate(case, obs, CTX)
    assert v.status == "pass", f"false fail on a body that contained the needle: {v.reason}"


def test_connector_truncation_does_not_split_unicode(canned):
    # 3999 ASCII + "日本" = 4001 code points. Checks see the full body; only the stored raw
    # preview is cut, by code point, so [:4000] keeps "日" whole.
    canned(200, "a" * 3999 + "日本")
    obs = HttpGetConnector().invoke(Case(id="t", input={"path": "/t"}), TARGET)
    assert len(obs.output["body"]) == 4001 and obs.output["body"].endswith("日本")
    assert len(obs.raw["body"]) == 4000 and obs.raw["body"].endswith("a日")
    assert obs.raw["body_length"] == 4001 and obs.raw["body_truncated"] is True
    obs.model_dump_json()  # must serialise cleanly into raw_json


# =========================================================================== default path
def test_missing_path_defaults_to_root_in_connector_and_reason(canned):
    seen = canned(404, "not found")
    case = Case(id="np", input={}, expected={"status": 200})
    obs = HttpGetConnector().invoke(case, TargetConfig(url="http://echo/"))
    # "http://echo/".rstrip("/") + "/" = "http://echo/"
    assert seen == ["http://echo/"] and obs.raw["url"] == "http://echo/"
    v = status_ok.evaluate(case, obs, CTX)
    assert v.status == "fail" and v.reason == "GET / returned 404, expected 200"


def test_missing_path_body_contains_reason_names_root():
    obs = Observation(output={"status_code": 200, "body": "hello"}, raw={})
    v = body_contains.evaluate(Case(id="np", expected={"contains": "bye"}), obs, CTX)
    assert v.status == "fail" and v.reason.startswith("GET / body ")


def test_missing_path_against_real_target_root_is_404(publish_set, in_process_target):
    # echo_target has no "/" route → 404; expecting 200 → fail
    case = Case(id="root", input={}, expected={"status": 200})
    out = runner.run(publish_set("echo", "echo", [case]), plugin, in_process_target, _echo_th())
    (r,) = _rows(out, "status_ok")
    assert r.status == "fail" and r.reason == "GET / returned 404, expected 200"


# =========================================================================== NA / error / latency
def test_case_with_no_expectations_is_na_on_both_checks_value_none(canned, publish_set):
    canned(200, "ok")
    ts = publish_set("echo", "echo", [Case(id="bare", input={"path": "/ok"})])
    out = runner.run(ts, plugin, TARGET, {"status_ok": {}, "body_contains": {}})
    assert {r.status for r in out.results} == {"na"}
    assert all(r.value is None for r in out.results)
    for name in ("status_ok", "body_contains"):
        s = _summary(out, name)
        assert s.status == "na" and s.value is None
    assert not out.decision.certified  # no required check passed


def test_target_unreachable_with_latency_gate_is_na_not_zero(monkeypatch, publish_set):
    def down(url, **kw):
        raise httpx.ConnectError("connection refused", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", down)
    cases = [Case(id=f"c{i}", input={"path": "/ok"}, expected={"status": 200}) for i in range(3)]
    th = _echo_th()
    assert "latency_p95_ms" in th  # echo.yaml gates it (max 1000)
    out = runner.run(publish_set("echo", "echo", cases), plugin, TARGET, th)
    (lat,) = _rows(out, "latency_p95_ms")
    assert lat.status == "na" and lat.value is None
    assert _summary(out, "latency_p95_ms").value is None
    assert out.metrics["latency_ms"] is None
    assert len(_rows(out, decide.CONNECTOR_CHECK)) == 3
    assert "ConnectError" in _rows(out, decide.CONNECTOR_CHECK)[0].reason
    assert not out.decision.certified


def test_non_text_body_still_evaluates(canned):
    # binary-ish content: httpx decodes with replacement chars; must not crash the check
    canned(200, "ok\x00\x01", content_type="application/octet-stream")
    case = Case(id="bin", input={"path": "/b"}, expected={"contains": "ok"})
    obs = HttpGetConnector().invoke(case, TARGET)
    assert body_contains.evaluate(case, obs, CTX).status == "pass"


# =========================================================================== determinism
def test_echo_two_runs_identical_verdicts(publish_set, in_process_target):
    cases = [
        Case(id="ok", input={"path": "/ok"}, expected={"status": 200, "contains": "ok"}),
        Case(id="fail", input={"path": "/fail"}, expected={"status": 200}),
        Case(id="na", input={"path": "/ok"}),
    ]
    ts = publish_set("echo", "echo", cases)
    th = {"status_ok": {"min_pass_rate": 0.5}, "body_contains": {}}  # no latency: wall-clock

    def key(o):
        return [(r.check_name, r.case_id, r.status, r.value, r.reason) for r in o.results]

    a = runner.run(ts, plugin, in_process_target, th, seed=42)
    b = runner.run(ts, plugin, in_process_target, th, seed=42)
    assert key(a) == key(b)
    assert a.decision == b.decision
    # status_ok: ok pass, fail fail, na NA → 1/2 = 0.5 >= 0.5 → pass (boundary)
    assert _summary(a, "status_ok").value == 0.5 and _summary(a, "status_ok").status == "pass"


def test_crash_switch_makes_body_contains_an_error_via_the_runner(monkeypatch):
    """ECHO_CRASH_CHECK=1: the check raises; the runner records `error` (R07)."""
    from evalcore.models import Case, Observation
    from evalcore.plugin_api import CheckContext
    from evalcore.runner import _evaluate
    from plugins.echo.checks import body_contains

    monkeypatch.setenv("ECHO_CRASH_CHECK", "1")
    case = Case(id="c", input={"path": "/ok"}, expected={"contains": "ok"})
    obs = Observation(output={"status_code": 200, "body": "ok"})
    v = _evaluate(
        body_contains, case, obs, CheckContext("r", "body_contains", None, 42), "run/r/case/c"
    )
    assert v.status == "error" and "deliberate crash" in v.reason
