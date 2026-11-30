"""Explain the latest release: for each component run, why it did not certify.

  python -m conformance.tools.explain_runs          # reads CONFORMANCE_DATABASE_URL

Read-only (conformance.checks.db: one SELECT per query, READ ONLY transaction). Prints, per
component of the newest release: verdict, p50/p95 latency, and the failing / erroring checks
with their first reason, plus every distinct connector error. Then the runs that lack the
reproducibility fields (R83). Always exits 0: it explains, the rules decide."""

from __future__ import annotations

import json
import os
import sys

from conformance.checks import db

FAILS = (
    "SELECT check_name, status, count(*) AS n, min(reason) AS reason FROM result "
    "WHERE run_id = :r AND status IN ('error', 'fail') GROUP BY check_name, status ORDER BY n DESC"
)
CONNECTOR = (
    "SELECT DISTINCT substr(reason, 1, 300) AS reason FROM result "
    "WHERE run_id = :r AND check_name = '__connector__' LIMIT 5"
)
MISSING = (
    "SELECT id, plugin, started_at, target_version, llm_model FROM run "
    "WHERE testset_checksum IS NULL OR config_hash IS NULL OR seed IS NULL "
    "OR (target_version IS NULL AND started_at > '2026-11-29') "
    "OR (plugin IN ('chat', 'assistant') AND llm_model IS NULL AND started_at > '2026-11-29 15:00')"
)


def latency(metrics_json: str | None) -> str:
    lat = (json.loads(metrics_json or "{}") or {}).get("latency_ms") or {}
    return f"p50={lat.get('p50')} p95={lat.get('p95')} n={lat.get('n')}" if lat else "no latency"


def explain_run(url: str, run_id: str) -> list[str]:
    rows = db.query(
        url,
        "SELECT plugin, testset_name, target_url, target_version, certified, metrics_json "
        "FROM run WHERE id = :r",
        {"r": run_id},
    )
    if not rows:
        return [f"  run {run_id}: not stored"]
    r = rows[0]
    out = [
        f"  run {run_id} {r['plugin']} {r['testset_name']} {r['target_version']} "
        f"certified={r['certified']} {latency(r['metrics_json'])}"
    ]
    out += [
        f"    {x['status']:5} {x['check_name']:28} n={x['n']:<4} {(x['reason'] or '')[:240]}"
        for x in db.query(url, FAILS, {"r": run_id})[:10]
    ]
    out += [f"    connector: {x['reason']}" for x in db.query(url, CONNECTOR, {"r": run_id})]
    return out


def main() -> int:
    url = os.environ.get("CONFORMANCE_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        print("no database configured")
        return 0
    rel = db.query(
        url,
        "SELECT id, name, certified, created_at, components_json FROM release "
        "ORDER BY created_at DESC LIMIT 1",
    )
    if rel:
        r = rel[0]
        body = json.loads(r["components_json"])  # {"reason": ..., "components": [...]}
        print(f"latest release {r['id']} {r['name']} certified={r['certified']} {r['created_at']}")
        print(f"  {body.get('reason', '')}")
        for c in body.get("components", []):
            print(f"- {c.get('name')} required={c.get('required')}")
            if c.get("run_id"):
                print("\n".join(explain_run(url, c["run_id"])))
            elif c.get("error"):
                print(f"  error: {str(c['error'])[:300]}")
    else:
        print("no release stored")
    missing = db.query(url, MISSING)
    print(f"\nruns lacking reproducibility fields (R83): {len(missing)}")
    for m in missing:
        print(f"  {m}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
