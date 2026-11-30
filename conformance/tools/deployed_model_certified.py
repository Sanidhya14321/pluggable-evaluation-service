"""Exit 1 unless the ML model being served is the one that certified.

Reads the served artefact from ml_target's GET /health ({models: {gbm: sha256}, git_sha}) and
the latest certified run of plugin ml on ml/adult_test from the database. The run's
target_version must name that build: either the deployed git sha (live release runs) or
"gbm@<first 12 of the served sha256>" (local runs)."""

from __future__ import annotations

import os
import sys

import httpx

from conformance.checks import db

SQL = (
    "SELECT id, target_version, started_at FROM run WHERE plugin = 'ml' AND certified = :t "
    "AND testset_name = 'ml/adult_test' AND target_url LIKE '%model=gbm%' "
    "ORDER BY started_at DESC LIMIT 1"
)


def main() -> int:
    ml = os.environ.get("ML_URL", "https://ml.13.237.66.170.sslip.io").rstrip("/")
    health = httpx.get(f"{ml}/health", timeout=60).json()
    served, git_sha = health["models"]["gbm"], health.get("git_sha") or ""
    url = os.environ.get("CONFORMANCE_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        print("no database configured (CONFORMANCE_DATABASE_URL / DATABASE_URL)")
        return 1
    rows = db.query(url, SQL, {"t": True})
    if not rows:
        print("no certified gbm run stored")
        return 1
    tv = rows[0]["target_version"] or ""
    ok = (git_sha and git_sha in tv) or tv.startswith(f"gbm@{served[:12]}")
    print(
        f"served gbm {served[:12]} (git {git_sha[:12] or '?'}); latest certified run "
        f"{rows[0]['id']} has target_version {tv!r} → {'same build' if ok else 'DIFFERENT build'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
