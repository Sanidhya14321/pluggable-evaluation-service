"""Evaluation history: per release component, the verdict and key metrics (with CIs) over time,
which inputs each run used, and drift between consecutive runs.

Drift is flagged when a verdict flips or a run-level metric moves outside the previous run's
95% CI (or, for a metric without a CI, its pass/fail status flips). Each flag names its cause:
the target version, the test set (version or checksum) or the evaluator config changed. If none
changed, the same inputs gave a different result: a reproducibility failure, raised as such.

Reads evalcore's own tables through its models (read-only), so Postgres schema mapping applies."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from evalcore import db

INPUTS = (
    ("target_version", "target version"),
    ("testset", "test set version"),
    ("testset_checksum", "test set checksum"),
    ("config_hash", "evaluator config (thresholds, plugin version, seed)"),
)


@dataclass
class Point:
    """One distinct run of one component, as the release recorded it."""

    run_id: str
    at: str
    release_id: str
    certified: bool | None
    target_version: str | None
    testset: str
    testset_checksum: str
    config_hash: str
    plugin_version: str
    metrics: dict[str, dict] = field(default_factory=dict)  # name → {value, ci, status}


def _metric_moved(name: str, prev: dict, cur: dict) -> str | None:
    lo, hi = (prev.get("ci") or [None, None])[:2]
    v = cur.get("value")
    if v is not None and lo is not None and hi is not None and not (lo <= v <= hi):
        return f"{name} {v:.4g} outside previous 95% CI [{lo:.4g}, {hi:.4g}]"
    if (lo is None or hi is None or v is None) and prev.get("status") != cur.get("status"):
        return f"{name} {prev.get('status')} → {cur.get('status')}"
    return None


def drift(points: list[Point]) -> list[dict[str, Any]]:
    """Flags between consecutive distinct runs (oldest first in, newest first out)."""
    flags = []
    for prev, cur in zip(points, points[1:], strict=False):
        moved = [
            m
            for n in sorted(set(prev.metrics) & set(cur.metrics))
            if (m := _metric_moved(n, prev.metrics[n], cur.metrics[n]))
        ]
        flipped = prev.certified != cur.certified
        if not (moved or flipped):
            continue
        causes = [label for key, label in INPUTS if getattr(prev, key) != getattr(cur, key)]
        flags.append(
            {
                "run_id": cur.run_id,
                "previous_run_id": prev.run_id,
                "at": cur.at,
                "verdict_flip": flipped,
                "verdict": f"{_cert(prev.certified)} → {_cert(cur.certified)}" if flipped else None,
                "moved": moved,
                "causes": causes,
                "reproducibility_failure": not causes,
                "reason": (
                    f"inputs changed: {', '.join(causes)}"
                    if causes
                    else "SAME INPUTS, DIFFERENT RESULT: target, test set and config are identical "
                    "— a reproducibility failure"
                ),
            }
        )
    return list(reversed(flags))


def _cert(c: bool | None) -> str:
    return "certified" if c else "not certified" if c is False else "unknown"


def _metrics(s: Session, run_id: str) -> dict[str, dict]:
    rows = s.exec(select(db.Result).where(db.Result.run_id == run_id, db.Result.level == "run"))
    return {
        r.check_name: {
            "value": r.value,
            "status": r.status,
            "ci": [r.ci_low, r.ci_high] if r.ci_low is not None else None,
            "low_confidence": r.low_confidence,
        }
        for r in rows
    }


def components(eng: Engine, limit_releases: int = 500) -> dict[str, list[Point]]:
    """component name → its distinct runs, oldest first (a reused run is counted once)."""
    out: dict[str, list[Point]] = {}
    with Session(eng) as s:
        rels = s.exec(
            select(db.Release).order_by(db.Release.created_at.desc()).limit(limit_releases)
        ).all()
        runs = {}
        for rel in reversed(rels):
            for c in json.loads(rel.components_json).get("components", []):
                rid = c.get("run_id")
                if not rid or any(p.run_id == rid for p in out.get(c["name"], [])):
                    continue
                run = runs.get(rid) or s.get(db.Run, rid)
                if run is None:
                    continue
                runs[rid] = run
                out.setdefault(c["name"], []).append(
                    Point(
                        run_id=rid,
                        at=run.started_at.isoformat(),
                        release_id=rel.id,
                        certified=c.get("certified", run.certified),
                        target_version=run.target_version,
                        testset=f"{run.testset_name}@v{run.testset_version}",
                        testset_checksum=run.testset_checksum,
                        config_hash=run.config_hash,
                        plugin_version=run.plugin_version,
                        metrics=_metrics(s, rid),
                    )
                )
    return out


def view(eng: Engine) -> dict[str, Any]:
    """The release_history view: per component, points newest first, plus its drift flags."""
    comps = components(eng)
    return {
        "components": [
            {
                "name": name,
                "runs": [vars(p) for p in reversed(pts)],
                "drift": drift(pts),
                "reproducibility_failures": sum(f["reproducibility_failure"] for f in drift(pts)),
            }
            for name, pts in sorted(comps.items())
        ]
    }
