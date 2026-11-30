"""db: a read-only SQL query against DATABASE_URL (Neon in prod, local SQLite otherwise).

Only a single SELECT/WITH statement is accepted; SQLite is opened read-only and Postgres runs
in a READ ONLY transaction with search_path set to the evalcore schema.
expect: {rows: "== 1"} and/or {value: {col: N | ">= N"}} on the first row, or {empty: true}."""

from __future__ import annotations

import re

from sqlalchemy import create_engine, text

from conformance.model import CheckResult

T = "db"
OPS = {
    "==": lambda a, b: a == b,
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
    "!=": lambda a, b: a != b,
}


def _check_sql(sql: str) -> str:
    stmt = sql.strip().rstrip(";")
    if ";" in stmt or not re.match(r"(?is)^\s*(select|with)\b", stmt):
        raise ValueError("db checks accept one SELECT/WITH statement only")
    return stmt


def engine_for(url: str):
    if url.startswith(("postgres://", "postgresql://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    if url.startswith("sqlite:///"):
        # keep the URL's own parameters but never its mode: a second "?" would swallow mode=ro
        path, _, query = url[len("sqlite:///") :].partition("?")
        keep = [p for p in query.split("&") if p and not p.startswith(("mode=", "uri="))]
        params = "&".join([*keep, "mode=ro", "uri=true"])
        return create_engine(f"sqlite:///file:{path}?{params}"), "sqlite"
    return create_engine(url), "postgresql"


def query(url: str, sql: str, params: dict | None = None) -> list[dict]:
    eng, kind = engine_for(url)
    try:
        with eng.connect() as conn:
            if kind == "postgresql":
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("SET LOCAL search_path TO evalcore, public"))
            else:  # second guard behind mode=ro: `WITH x AS (...) DELETE` passes the prefix test
                conn.exec_driver_sql("PRAGMA query_only = ON")
            return [dict(r._mapping) for r in conn.execute(text(_check_sql(sql)), params or {})]
    finally:
        eng.dispose()


def _compare(got, want) -> bool:
    if isinstance(want, str):
        op, num = want.split()
        return OPS[op](got, float(num))
    return got == want


def run(spec, ctx) -> CheckResult:
    rows = query(ctx.database_url(), spec["sql"])
    expect, ev = spec.get("expect", {}), f"{len(rows)} row(s): {rows[:5]}"
    if expect.get("empty") and rows:
        return CheckResult.bad(T, f"expected no rows, got {len(rows)}: {rows[0]}", ev)
    if r := expect.get("rows"):
        op, n = r.split()
        if not OPS[op](len(rows), int(n)):
            return CheckResult.bad(T, f"{len(rows)} rows, expected {r}", ev)
    for col, want in (expect.get("value") or {}).items():
        got = rows[0].get(col) if rows else None
        if got is None or not _compare(got, want):
            return CheckResult.bad(T, f"{col} = {got}, expected {want}", ev)
    return CheckResult.ok(T, f"query as expected ({ev[:120]})", ev)
