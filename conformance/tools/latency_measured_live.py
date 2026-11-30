"""Exit 1 if the latest certified run of an LLM-backed RAG component passed its latency gate on
cached answers.

The LLM response cache makes reruns reproducible (CLAUDE.md rule 7), but a latency gate
measured on cache hits measures the cache, not the bot. A case counts as cached when the
target reports generate time < 5 ms (an LLM call cannot return that fast). Fails when more than
half of a certified run's answered cases were cached."""

from __future__ import annotations

import json
import os
import sys

from conformance.checks import db

CACHED_MS = 5.0
RUN = (
    "SELECT id, testset_name, started_at FROM run WHERE plugin = 'rag' AND certified = :t "
    "ORDER BY started_at DESC LIMIT 1"
)
RAW = "SELECT raw_json FROM result WHERE run_id = :r AND level = 'case' AND raw_json IS NOT NULL"


def cached_share(url: str, run_id: str) -> tuple[int, int]:
    seen, cached, total = set(), 0, 0
    for row in db.query(url, RAW, {"r": run_id}):
        obs = json.loads(row["raw_json"])
        out = obs.get("output") or {}
        key = json.dumps(out.get("answer"))  # one observation per case, many results each
        gen = (out.get("timings_ms") or {}).get("generate")
        if gen is None or out.get("refused") or key in seen:
            continue
        seen.add(key)
        total += 1
        cached += gen < CACHED_MS
    return cached, total


def main() -> int:
    url = os.environ.get("CONFORMANCE_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        print("no database configured")
        return 1
    rows = db.query(url, RUN, {"t": True})
    if not rows:
        print("no certified rag run stored")
        return 1
    run = rows[0]
    cached, total = cached_share(url, run["id"])
    verdict = "cached → latency gate not measured live" if total and cached * 2 > total else "live"
    print(
        f"run {run['id']} ({run['testset_name']}, {run['started_at']}): {cached}/{total} "
        f"answered cases generated in < {CACHED_MS:g} ms → {verdict}"
    )
    return 1 if total == 0 or cached * 2 > total else 0


if __name__ == "__main__":
    sys.exit(main())
