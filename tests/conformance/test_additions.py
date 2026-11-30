"""Checker behaviour added after the first full run: every-reason matching, the read key for
the api base, and ${VAR:-default} expansion."""

import pytest

from conformance import engine
from conformance.checks import http
from conformance.checks import test as test_check
from conformance.context import expand
from tests.conformance.test_checks import ctx, run_db, status  # noqa: F401 - fixtures


def test_target_down_runs_are_not_treated_as_reruns(ctx, run_db):  # noqa: F811
    from sqlmodel import Session

    from evalcore import db

    run_db("a", True, [("auc", "pass", 0.9)])
    run_db("b", False, [("auc", "error", None)], minutes=5)
    with Session(db.get_engine(ctx.db_url)) as s:
        s.add(
            db.Result(
                run_id="b",
                check_name="__connector__",
                level="case",
                case_id="c1",
                status="error",
                reason="connection refused",
                evidence="run/b/case/c1",
            )
        )
        s.commit()
    spec = {"type": "run", "component": "ml", "expect": {"identical_reruns": True}}
    r = engine.run_check(spec, "RX", ctx)
    assert r.status == "fail" and "target-down errors excluded" in r.reason


def test_an_empty_junit_report_is_an_error_not_a_pass(ctx, monkeypatch):  # noqa: F811
    class P:
        returncode, stdout, stderr = 1, "", "Error: port 3790 already in use"

    def fake_run(cmd, **kw):
        out = next(a.split("=", 1)[1] for a in cmd if str(a).startswith("--junitxml="))
        open(out, "w").write("<testsuite></testsuite>")
        return P()

    monkeypatch.setattr(test_check.subprocess, "run", fake_run)
    ctx.pending_tests["pytest"] = {"tests/x.py"}
    with pytest.raises(RuntimeError, match="ran no tests.*port 3790"):
        test_check.batch("pytest", ctx)


def test_run_reasons_match_all(ctx, run_db):  # noqa: F811
    run_db("a", False, [("mrr", "fail", None)])
    spec = {
        "type": "run",
        "component": "ml",
        "expect": {"reasons_match_all": {"checks": ["mrr"], "pattern": r"POL-\d{3}"}},
    }
    assert status(spec, ctx) == "fail"  # "mrr reason" names no document
    spec["expect"]["reasons_match_all"]["pattern"] = "mrr"
    assert status(spec, ctx) == "pass"
    spec["expect"]["reasons_match_all"]["checks"] = ["absent_check"]
    assert status(spec, ctx) == "fail"  # nothing to judge is not a pass


def test_http_sends_read_key_to_api_unless_anonymous(monkeypatch):
    monkeypatch.setenv("CONFORMANCE_API_KEY", "k1")
    assert http._headers({"base": "api"}) == {"Authorization": "Bearer k1"}
    assert http._headers({"base": "api", "anonymous": True}) == {}
    assert http._headers({"base": "web"}) == {}


def test_expand_defaults():
    assert expand("${X:-http://d}", {}) == "http://d"
    assert expand("${X:-http://d}", {"X": "http://e"}) == "http://e"
    assert expand("${X}", {}) == ""


def test_evidence_is_redacted_before_it_is_stored(ctx, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CONFORMANCE_API_KEY", "ek_abcdefghijklmnop")
    monkeypatch.setenv("NEON_DATABASE_URL", "postgresql://u:hunter2secret@db.example/x")
    cmd = (
        "echo key=ek_abcdefghijklmnop auth='Bearer tok.en-123' "
        "db=postgresql://u:hunter2secret@db.example/x"
    )
    res = engine.run_check({"type": "cli", "cmd": cmd, "stdout": "nomatch"}, "RX", ctx)
    blob = res.reason + res.evidence
    for secret in ("ek_abcdefghijklmnop", "tok.en-123", "hunter2secret"):
        assert secret not in blob, secret
    assert "redacted" in blob
