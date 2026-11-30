"""Checker behaviour added after the first full run: every-reason matching, the read key for
the api base, and ${VAR:-default} expansion."""

from conformance.checks import http
from conformance.context import expand
from tests.conformance.test_checks import ctx, run_db, status  # noqa: F401 - fixtures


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
