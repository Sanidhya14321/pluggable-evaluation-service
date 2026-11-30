"""Test-suite history: per test, its status and duration in every CI run, keyed to the git sha
and the CI run URL. Ingest is idempotent: re-uploading the same CI run adds nothing.

A test is flaky when it both passed and failed on the same git sha (across CI runs or
retries). Retention: everything is kept for the review period; see docs/HISTORY.md to prune."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import (
    Column,
    Engine,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    select,
)

from conformance.checks.test import parse_junit
from conformance.store import engine as _engine

META = MetaData()
TESTS = Table(
    "test_results",
    META,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ci_run_id", String(64), nullable=False, index=True),
    Column("suite", String(32), nullable=False),  # pytest | vitest | playwright
    Column("file", String(300), nullable=False),
    Column("name", String(500), nullable=False),
    Column("status", String(16), nullable=False),  # passed | failed | skipped
    Column("duration_s", Float),
    Column("git_sha", String(40), nullable=False, index=True),
    Column("ci_url", Text),
    Column("run_at", String(40), nullable=False),
    Column("attempt", Integer, nullable=False, default=1),  # Playwright retries: 1, 2, …
    UniqueConstraint("ci_run_id", "suite", "file", "name", "attempt", name="uq_test_result"),
)


def engine(url: str) -> Engine:
    eng = _engine(url)
    META.create_all(eng)
    return eng


def _raw(xml: str) -> list[tuple[str, float | None]]:
    """(full name, seconds) per testcase in report order; pytest parameters are kept."""
    import xml.etree.ElementTree as ET

    return [
        (tc.get("name", ""), float(tc.get("time")) if tc.get("time") else None)
        for tc in ET.fromstring(xml).iter("testcase")
    ]


def rows_from(
    xml: str, *, suite: str, git_sha: str, ci_run_id: str, ci_url: str | None, run_at: str, root
) -> list[dict]:
    cases, raw, seen = parse_junit(xml, suite, root), _raw(xml), defaultdict(int)
    rows = []
    for c, (raw_name, secs) in zip(cases, raw, strict=True):
        # pytest: keep the class (TestA::test_x[p]) and the parameters; others as reported
        name = c.name.rsplit("::", 1)[0] + "::" + raw_name if "::" in c.name else raw_name
        seen[(c.file, name)] += 1  # a repeated testcase in one report is a retry
        rows.append(
            {
                "ci_run_id": ci_run_id,
                "suite": suite,
                "file": c.file,
                "name": name,
                "status": c.status,
                "duration_s": secs,
                "git_sha": git_sha,
                "ci_url": ci_url,
                "run_at": run_at,
                "attempt": seen[(c.file, name)],
            }
        )
    return rows


def ingest(
    eng: Engine,
    xml: str,
    *,
    suite: str,
    git_sha: str,
    ci_run_id: str,
    ci_url: str | None,
    run_at: str,
    root,
) -> dict[str, int]:
    """Store every testcase of one JUnit report. Rows this CI run already stored are kept as
    they are, so re-uploading the same report (or the same CI run) inserts nothing."""
    rows = rows_from(
        xml,
        suite=suite,
        git_sha=git_sha,
        ci_run_id=ci_run_id,
        ci_url=ci_url,
        run_at=run_at,
        root=root,
    )
    with eng.begin() as conn:
        have = {
            (r.file, r.name, r.attempt)
            for r in conn.execute(
                select(TESTS.c.file, TESTS.c.name, TESTS.c.attempt).where(
                    TESTS.c.ci_run_id == ci_run_id, TESTS.c.suite == suite
                )
            )
        }
        new = [r for r in rows if (r["file"], r["name"], r["attempt"]) not in have]
        if new:
            conn.execute(TESTS.insert(), new)
    return {"testcases": len(rows), "inserted": len(new), "already_stored": len(rows) - len(new)}


def summary(eng: Engine, limit: int = 60) -> list[dict[str, Any]]:
    """Per CI run and suite: counts and pass rate (passed / (passed + failed)), newest first."""
    with eng.connect() as conn:
        rows = conn.execute(
            select(
                TESTS.c.ci_run_id,
                TESTS.c.suite,
                TESTS.c.status,
                TESTS.c.git_sha,
                TESTS.c.ci_url,
                TESTS.c.run_at,
            )
        ).all()
    agg: dict[tuple, dict] = {}
    for r in rows:
        a = agg.setdefault(
            (r.ci_run_id, r.suite),
            {
                "ci_run_id": r.ci_run_id,
                "suite": r.suite,
                "git_sha": r.git_sha,
                "ci_url": r.ci_url,
                "run_at": r.run_at,
                "passed": 0,
                "failed": 0,
                "skipped": 0,
            },
        )
        a[r.status] = a.get(r.status, 0) + 1
    out = sorted(agg.values(), key=lambda a: (a["run_at"], a["suite"]), reverse=True)
    for a in out:
        judged = a["passed"] + a["failed"]
        a["pass_rate"] = a["passed"] / judged if judged else None  # nothing judged is not 100%
    return out[:limit]


def flaky(eng: Engine) -> list[dict[str, Any]]:
    """Tests that both passed and failed on the same git sha."""
    with eng.connect() as conn:
        rows = conn.execute(
            select(
                TESTS.c.suite,
                TESTS.c.file,
                TESTS.c.name,
                TESTS.c.git_sha,
                TESTS.c.status,
                TESTS.c.ci_run_id,
                TESTS.c.ci_url,
            )
        ).all()
    by = defaultdict(list)
    for r in rows:
        by[(r.suite, r.file, r.name, r.git_sha)].append(r)
    out = []
    for (suite, file, name, sha), rs in by.items():
        states = {r.status for r in rs}
        if {"passed", "failed"} <= states:
            out.append(
                {
                    "suite": suite,
                    "file": file,
                    "name": name,
                    "git_sha": sha,
                    "passed": sum(r.status == "passed" for r in rs),
                    "failed": sum(r.status == "failed" for r in rs),
                    "ci_runs": sorted({(r.ci_run_id, r.ci_url or "") for r in rs}),
                }
            )
    return sorted(out, key=lambda f: (-f["failed"], f["file"], f["name"]))
