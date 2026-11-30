"""The conformance router: empty state before any check, then latest / history / rule."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from conformance import api, store


def _report(rid, status):
    return {
        "id": rid,
        "at": f"2026-11-30T0{rid[-1]}:00:00+00:00",
        "git_sha": "abc",
        "ci_url": None,
        "bases": {"api": "a", "web": "w"},
        "local": True,
        "exit_code": 1,
        "summary": {
            "total": 1,
            "PASS": int(status == "PASS"),
            "FAIL": int(status == "FAIL"),
            "ERROR": 0,
            "MANUAL-PENDING": 0,
            "must_total": 1,
            "must_passed": int(status == "PASS"),
        },
        "rules": [
            {
                "id": "R11",
                "area": "core.report",
                "requirement": "two clicks",
                "severity": "must",
                "status": status,
                "reason": "why",
                "checks": [
                    {
                        "type": "e2e",
                        "status": status.lower(),
                        "reason": "why",
                        "evidence": "raw output",
                    }
                ],
            }
        ],
    }


def _client(eng):
    app = FastAPI()
    app.include_router(api.router(eng))
    return TestClient(app)


def test_empty_state_before_any_check(tmp_path):
    c = _client(create_engine(f"sqlite:///{tmp_path}/e.db"))
    assert c.get("/conformance/latest").json() == {"report": None}
    assert c.get("/conformance/history").json() == {"runs": []}
    assert c.get("/conformance/rules/R11").status_code == 404


def test_latest_history_and_rule_evidence(tmp_path):
    eng = store.engine(f"sqlite:///{tmp_path}/h.db")
    store.save(eng, _report("r1", "FAIL"))
    store.save(eng, _report("r2", "PASS"))
    c = _client(eng)
    latest = c.get("/conformance/latest").json()["report"]
    assert latest["id"] == "r2" and "evidence" not in latest["rules"][0]["checks"][0]
    assert [h["id"] for h in c.get("/conformance/history").json()["runs"]] == ["r2", "r1"]
    rule = c.get("/conformance/rules/R11").json()
    assert rule["rule"]["checks"][0]["evidence"] == "raw output"
    assert [h["status"] for h in rule["history"]] == ["PASS", "FAIL"]
