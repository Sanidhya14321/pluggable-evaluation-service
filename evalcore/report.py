"""Stored run → report JSON (consumed by web/ and `evalcore run --out`).

Supports the two-click path: run → failing check → failing case (reason + raw evidence)."""

import json
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from evalcore import db
from evalcore.db import Result, Run
from evalcore.decide import Decision

# failures first, then passes, NA last
STATUS_ORDER = {"error": 0, "fail": 1, "pass": 2, "na": 3}


def result_dict(r: Result, *, with_raw: bool = False) -> dict[str, Any]:
    out = {
        "check": r.check_name,
        "level": r.level,
        "case_id": r.case_id,
        "status": r.status,
        "reason": r.reason,
        "evidence": r.evidence,
        "value": r.value,
        "ci": [r.ci_low, r.ci_high] if r.ci_low is not None else None,
        "low_confidence": r.low_confidence,
        "data": json.loads(r.data_json) if r.data_json else None,
    }
    if with_raw:
        out["observation"] = json.loads(r.raw_json) if r.raw_json else None
    return out


def build(run: Run, results: list[Result]) -> dict[str, Any]:
    decision = Decision.model_validate_json(run.decision_json or "{}")
    checks = []
    for s in sorted(decision.checks, key=lambda s: (STATUS_ORDER.get(s.status, 9), s.name)):
        rows = [r for r in results if r.check_name == s.name]
        run_row = rows[-1] if s.level == "run" and rows else None
        checks.append(
            {
                **s.model_dump(mode="json"),
                "data": json.loads(run_row.data_json) if run_row and run_row.data_json else None,
                "failing": [result_dict(r) for r in rows if r.status in ("fail", "error")],
                "na": [result_dict(r) for r in rows if r.status == "na"],
            }
        )
    return {
        "run": run.model_dump(mode="json", exclude={"decision_json", "metrics_json"}),
        "certified": decision.certified,
        "decision_reason": decision.reason,
        "metrics": json.loads(run.metrics_json or "{}"),
        "llm_model": run.llm_model,
        "checks": checks,
        "results": [result_dict(r) for r in results],
    }


def load(engine: Engine, run_id: str) -> tuple[Run, list[Result]] | None:
    with Session(engine) as s:
        run = s.get(Run, run_id)
        if run is None:
            return None
        stmt = select(Result).where(Result.run_id == run_id).order_by(Result.id)
        results = list(s.exec(stmt))
        s.expunge_all()
        return run, results


def list_runs(engine: Engine, limit: int = 100) -> list[Run]:
    with Session(engine) as s:
        stmt = select(Run).order_by(Run.started_at.desc()).limit(limit)
        return list(s.exec(stmt))


def check_detail(rep: dict[str, Any], name: str) -> dict[str, Any] | None:
    return next((c for c in rep["checks"] if c["name"] == name), None)


CONTEXT_MAX_CASES = 50  # failing cases shown with their input/expected/output on a check page
CONTEXT_MAX_BYTES = 32_000  # per case output; bigger outputs are left to the case page


def _output(raw_json: str | None) -> tuple[Any, str | None]:
    if not raw_json:
        return None, "no observation stored"
    if len(raw_json) > CONTEXT_MAX_BYTES:
        return None, f"output is {len(raw_json):,} bytes: open the case to see it"
    return json.loads(raw_json).get("output"), None


def check_view(engine: Engine, run: Run, results: list[Result], name: str) -> dict | None:
    """check_detail plus, for up to CONTEXT_MAX_CASES failing/erroring cases, the case input,
    expected and the target output, so a check page can show evidence next to the reason."""
    chk = check_detail(build(run, results), name)
    if chk is None:
        return None
    ts = db.load_testset(engine, run.testset_name, run.testset_version)
    cases = {c.id: c for c in ts.cases} if ts else {}
    raw = {r.case_id: r.raw_json for r in results if r.check_name == name and r.case_id}
    context = []
    for row in chk["failing"][:CONTEXT_MAX_CASES]:
        if row["case_id"] is None:
            continue
        case = cases.get(row["case_id"])
        output, note = _output(raw.get(row["case_id"]))
        context.append(
            {
                "case_id": row["case_id"],
                "input": case.input if case else None,
                "expected": case.expected if case else None,
                "source": case.source if case else None,
                "output": output,
                "output_note": note,
            }
        )
    return {**chk, "plugin": run.plugin, "run_id": run.id, "context": context}


def case_detail(engine: Engine, run: Run, results: list[Result], case_id: str) -> dict | None:
    rows = [r for r in results if r.case_id == case_id]
    if not rows:
        return None
    ts = db.load_testset(engine, run.testset_name, run.testset_version)
    case = next((c for c in ts.cases if c.id == case_id), None) if ts else None
    raw = next((r.raw_json for r in rows if r.raw_json), None)
    return {
        "run_id": run.id,
        "plugin": run.plugin,
        "case_id": case_id,
        "input": case.input if case else None,
        "expected": case.expected if case else None,
        "source": case.source if case else None,
        "verdicts": sorted(
            (result_dict(r) for r in rows), key=lambda d: (STATUS_ORDER[d["status"]], d["check"])
        ),
        "observation": json.loads(raw) if raw else None,
    }
