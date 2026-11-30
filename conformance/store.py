"""History in the database: conformance_runs + conformance_results (+ confirmations).

Own MetaData, so evalcore's create_all never sees these tables and this package never creates
evalcore's. On Postgres the tables live in the `evalcore` schema, like the core's."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import (
    Column,
    Engine,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    func,
    select,
)

META = MetaData()

RUNS = Table(
    "conformance_runs",
    META,
    Column("id", String(32), primary_key=True),  # the report timestamp, e.g. 20261130T101500Z
    Column("at", String(40), nullable=False),
    Column("git_sha", String(40)),
    Column("ci_url", Text),
    Column("api_url", Text),
    Column("web_url", Text),
    Column("local", Integer, nullable=False, default=0),
    Column("total", Integer, nullable=False),
    Column("passed", Integer, nullable=False),
    Column("failed", Integer, nullable=False),
    Column("errors", Integer, nullable=False),
    Column("pending", Integer, nullable=False),
    Column("must_total", Integer, nullable=False),
    Column("must_passed", Integer, nullable=False),
    Column("exit_code", Integer, nullable=False),
    Column("report_json", Text, nullable=False),
)
RESULTS = Table(
    "conformance_results",
    META,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(32), nullable=False, index=True),
    Column("rule_id", String(16), nullable=False, index=True),
    Column("area", String(64), nullable=False),
    Column("severity", String(8), nullable=False),
    Column("status", String(16), nullable=False),
    Column("requirement", Text, nullable=False),
    Column("reason", Text, nullable=False),
)
CONFIRMATIONS = Table(
    "conformance_confirmations",
    META,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("rule_id", String(16), nullable=False, index=True),
    Column("by", String(120), nullable=False),
    Column("at", String(40), nullable=False),
    Column("note", Text, nullable=False, default=""),
)


def engine(url: str) -> Engine:
    if url.startswith(("postgres://", "postgresql://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    if url.startswith("sqlite"):
        eng = create_engine(url, connect_args={"check_same_thread": False})
    else:
        eng = create_engine(url).execution_options(schema_translate_map={None: "evalcore"})
    META.create_all(eng)
    return eng


def save(eng: Engine, report: dict[str, Any]) -> None:
    s = report["summary"]
    with eng.begin() as conn:
        conn.execute(
            RUNS.insert().values(
                id=report["id"],
                at=report["at"],
                git_sha=report.get("git_sha"),
                ci_url=report.get("ci_url"),
                api_url=report["bases"].get("api"),
                web_url=report["bases"].get("web"),
                local=int(report["local"]),
                total=s["total"],
                passed=s["PASS"],
                failed=s["FAIL"],
                errors=s["ERROR"],
                pending=s["MANUAL-PENDING"],
                must_total=s["must_total"],
                must_passed=s["must_passed"],
                exit_code=report["exit_code"],
                report_json=json.dumps(report),
            )
        )
        conn.execute(
            RESULTS.insert(),
            [
                {
                    "run_id": report["id"],
                    "rule_id": r["id"],
                    "area": r["area"],
                    "severity": r["severity"],
                    "status": r["status"],
                    "requirement": r["requirement"],
                    "reason": r["reason"][:4000],
                }
                for r in report["rules"]
            ],
        )


def confirm(eng: Engine, rule_id: str, by: str, at: str, note: str) -> None:
    with eng.begin() as conn:
        conn.execute(CONFIRMATIONS.insert().values(rule_id=rule_id, by=by, at=at, note=note))


def confirmations(eng: Engine) -> dict[str, dict]:
    """Latest confirmation per rule."""
    with eng.connect() as conn:
        rows = conn.execute(select(CONFIRMATIONS).order_by(CONFIRMATIONS.c.at)).mappings().all()
    return {r["rule_id"]: {"by": r["by"], "at": r["at"], "note": r["note"]} for r in rows}


def history(eng: Engine, limit: int = 100) -> list[dict]:
    cols = [c for c in RUNS.c if c.name != "report_json"]
    with eng.connect() as conn:
        q = select(*cols).order_by(RUNS.c.at.desc()).limit(limit)
        return [dict(r) for r in conn.execute(q).mappings()]


def latest(eng: Engine) -> dict | None:
    with eng.connect() as conn:
        row = conn.execute(select(RUNS.c.report_json).order_by(RUNS.c.at.desc()).limit(1)).first()
    return json.loads(row[0]) if row else None


def rule_history(eng: Engine, rule_id: str, limit: int = 60) -> list[dict]:
    with eng.connect() as conn:
        q = (
            select(RESULTS.c.run_id, RESULTS.c.status, RESULTS.c.reason, RUNS.c.at)
            .join(RUNS, RUNS.c.id == RESULTS.c.run_id)
            .where(RESULTS.c.rule_id == rule_id)
            .order_by(RUNS.c.at.desc())
            .limit(limit)
        )
        return [dict(r) for r in conn.execute(q).mappings()]


def count(eng: Engine) -> int:
    with eng.connect() as conn:
        return conn.execute(select(func.count()).select_from(RUNS)).scalar_one()
