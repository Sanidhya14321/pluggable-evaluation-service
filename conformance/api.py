"""Read-only API over the stored conformance history, mounted by evalcore through the
"evalcore.extensions" entry point. It never creates tables (production schema changes go
through the migration); before the first stored check it returns an empty state."""

from __future__ import annotations

import copy
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError, ProgrammingError

from conformance import store

MISSING_TABLE = (OperationalError, ProgrammingError)


def _strip_evidence(report: dict) -> dict:
    out = copy.deepcopy(report)
    for r in out["rules"]:
        for c in r["checks"]:
            c.pop("evidence", None)
    return out


def router(eng: Engine) -> APIRouter:
    r = APIRouter(prefix="/conformance", tags=["conformance"])

    def _latest() -> dict | None:
        try:
            return store.latest(eng)
        except MISSING_TABLE:
            return None

    @r.get("/latest")
    def latest() -> dict[str, Any]:
        """The newest stored report (rules, statuses and reasons; evidence per rule below)."""
        rep = _latest()
        return {"report": _strip_evidence(rep) if rep else None}

    @r.get("/history")
    def history(limit: int = 100) -> dict[str, Any]:
        """Stored checks over time, newest first."""
        try:
            return {"runs": store.history(eng, min(max(limit, 1), 500))}
        except MISSING_TABLE:
            return {"runs": []}

    @r.get("/rules/{rule_id}")
    def rule(rule_id: str) -> dict[str, Any]:
        """One rule from the latest report, with its raw evidence and its status over time."""
        rep = _latest()
        found = next((x for x in (rep or {}).get("rules", []) if x["id"] == rule_id), None)
        if found is None:
            raise HTTPException(404, f"rule {rule_id} not in the latest conformance report")
        return {
            "report_id": rep["id"],
            "at": rep["at"],
            "git_sha": rep["git_sha"],
            "rule": found,
            "history": store.rule_history(eng, rule_id),
        }

    return r


def history_router(eng: Engine) -> APIRouter:
    """Evaluation history (release components over time, drift) and test-suite history."""
    from conformance import history, quality

    r = APIRouter(tags=["history"])

    @r.get("/history/releases")
    def release_history() -> dict[str, Any]:
        """Per release component: verdict and run metrics (with CIs) over time, the inputs each
        run used, and drift flags (verdict flips, metrics outside the previous CI, causes)."""
        return history.view(eng)

    @r.get("/quality/summary")
    def quality_summary(limit: int = 60) -> dict[str, Any]:
        """Per CI run and suite: passed / failed / skipped and the pass rate."""
        try:
            return {"runs": quality.summary(eng, min(max(limit, 1), 500))}
        except MISSING_TABLE:
            return {"runs": []}

    @r.get("/quality/flaky")
    def quality_flaky() -> dict[str, Any]:
        """Tests that both passed and failed on the same git sha."""
        try:
            return {"tests": quality.flaky(eng)}
        except MISSING_TABLE:
            return {"tests": []}

    return r


def meta_router(eng: Engine) -> APIRouter:
    """How accurate the evaluator is: the committed fault-injection report (conformance/meta),
    rebuilt byte-identically by `python -m conformance.meta.report --check` in CI."""
    import json

    from conformance.meta.report import OUT

    r = APIRouter(prefix="/meta", tags=["meta"])

    @r.get("/evaluator")
    def evaluator() -> dict[str, Any]:
        """Per plugin: decision accuracy, and per check sensitivity / specificity / N/A
        correctness with 95% CIs; plus what the benchmark does not measure."""
        try:
            return {"report": json.loads(OUT.read_text())}
        except FileNotFoundError:
            return {"report": None}

    return r
