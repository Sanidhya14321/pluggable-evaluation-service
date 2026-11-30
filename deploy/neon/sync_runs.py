"""Copy stored evaluation evidence (runs, their results, releases) from one evalcore database
to another — in practice from the local SQLite file where the end-to-end runs were made
(scripts/eval/*) into the deployed Postgres that the conformance workflow reads.

Insert-only and idempotent: a run, release or test-set mirror whose key already exists in the
destination is left exactly as it is; nothing is updated or deleted. Runs that lack the
reproducibility fields (CLAUDE.md rule 7) are not copied. Dry run unless --apply.

  python deploy/neon/sync_runs.py --source sqlite:///evalcore.db --dest "$DATABASE_URL"
  python deploy/neon/sync_runs.py --source sqlite:///evalcore.db --dest "$DATABASE_URL" --apply

The dry run also lists destination runs that already break rule 7, so they can be looked at
(this script never edits them)."""

from __future__ import annotations

import argparse

from sqlalchemy import Engine, create_engine
from sqlmodel import Session, select

from evalcore import db
from evalcore.db import Release, Result, Run, TestSetRecord


def source_engine(url: str) -> Engine:
    url = db.normalize_url(url)
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    return create_engine(url, **kwargs)


def dest_engine(url: str) -> Engine:
    """Postgres destinations go through the deployment path (TLS, evalcore schema)."""
    return db.get_engine(url, migrate=db.normalize_url(url).startswith("postgresql"))


def incomplete(r: Run) -> bool:
    return not (r.testset_checksum and r.config_hash and r.seed is not None and r.target_version)


def plan(src: Session, dst: Session) -> dict[str, list]:
    have_runs = set(dst.exec(select(Run.id)).all())
    have_rel = set(dst.exec(select(Release.id)).all())
    have_ts = {(n, v) for n, v in dst.exec(select(TestSetRecord.name, TestSetRecord.version))}
    runs = src.exec(select(Run).where(Run.finished_at.is_not(None))).all()
    new = [r for r in runs if r.id not in have_runs]
    sets = {(r.testset_name, r.testset_version) for r in new if not incomplete(r)} - have_ts
    return {
        "runs": [r for r in new if not incomplete(r)],
        "skipped": [r for r in new if incomplete(r)],
        "releases": [x for x in src.exec(select(Release)).all() if x.id not in have_rel],
        "testsets": [
            t for t in src.exec(select(TestSetRecord)).all() if (t.name, t.version) in sets
        ],
        "dest_incomplete": [r for r in dst.exec(select(Run)).all() if incomplete(r)],
    }


def copy(src: Session, dst: Session, p: dict[str, list]) -> int:
    for t in p["testsets"]:
        dst.add(TestSetRecord(**t.model_dump(exclude={"id"})))
    copied = 0
    for r in sorted(p["runs"], key=lambda r: r.started_at):
        dst.add(Run(**r.model_dump()))
        dst.flush()  # the run row exists before its results reference it
        for res in src.exec(select(Result).where(Result.run_id == r.id)).all():
            dst.add(Result(**res.model_dump(exclude={"id"})))
        dst.commit()  # one transaction per run: a failure leaves whole runs only
        copied += 1
    for rel in p["releases"]:
        dst.add(Release(**rel.model_dump()))
    dst.commit()
    return copied


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--source", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    a = ap.parse_args()
    with Session(source_engine(a.source)) as src, Session(dest_engine(a.dest)) as dst:
        p = plan(src, dst)
        for r in p["runs"]:
            print(f"copy run {r.id} {r.plugin} {r.testset_name} {r.target_version} {r.started_at}")
        for r in p["skipped"]:
            print(f"skip run {r.id} ({r.plugin}): missing reproducibility fields")
        for t in p["testsets"]:
            print(f"copy test-set mirror {t.name}@v{t.version}")
        for x in p["releases"]:
            print(f"copy release {x.id} {x.name}")
        for r in p["dest_incomplete"]:
            print(f"NOTE destination run {r.id} ({r.plugin}, {r.started_at}) lacks rule-7 fields")
        if not a.apply:
            n_runs, n_rel = len(p["runs"]), len(p["releases"])
            print(f"dry run: {n_runs} runs, {n_rel} releases. --apply to write")
            return 0
        n = copy(src, dst, p)
        print(f"copied {n} runs, {len(p['releases'])} releases, {len(p['testsets'])} test sets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
