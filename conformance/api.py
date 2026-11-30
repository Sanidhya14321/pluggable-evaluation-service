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
