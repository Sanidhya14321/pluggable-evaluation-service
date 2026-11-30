"""Seed a throwaway evalcore stack for the end-to-end tests (no LLM, no network).

    python scripts/e2e/seed.py --db .cache/e2e/e2e.db --testsets .cache/e2e/testsets

1. copies testsets/ (published sets stay read-only in the copy's history; the copy is writable);
2. starts two real echo targets (healthy, and ECHO_FAULT=1) on free local ports;
3. records a real release over both: the faulty component fails `status_ok` on real cases, so
   the release is NOT certified and the two-click path has something to click;
4. forks the echo set into a draft and adds one unreviewed, LLM-sourced case for the queue.
Everything lives under the given paths; nothing in the repository is modified."""

import argparse
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_echo(port: int, faulty: bool) -> subprocess.Popen:
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "ECHO_FAULT": "1" if faulty else "",
        "SERVICE_KEY": "",
    }
    env["ECHO_VERSION"] = "1.0.0-faulty" if faulty else "1.0.0"
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "main:app",
        "--app-dir",
        str(ROOT / "apps" / "echo_target"),
        "--port",
        str(port),
        "--log-level",
        "warning",
    ]
    proc = subprocess.Popen(cmd, env=env)
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5).status_code == 200:
                return proc
        except httpx.HTTPError:
            time.sleep(0.1)
    proc.kill()
    raise SystemExit(f"echo target on :{port} did not start")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--testsets", required=True, type=Path)
    a = ap.parse_args()
    a.db.parent.mkdir(parents=True, exist_ok=True)
    a.db.unlink(missing_ok=True)
    if a.testsets.exists():
        for p in a.testsets.rglob("*"):
            p.chmod(p.stat().st_mode | stat.S_IWUSR)
        shutil.rmtree(a.testsets)
    shutil.copytree(ROOT / "testsets", a.testsets)
    for p in a.testsets.rglob("*"):
        p.chmod(p.stat().st_mode | stat.S_IWUSR)
    os.environ["EVAL_TESTSETS_DIR"] = str(a.testsets)
    os.environ["EVAL_CONFIGS_DIR"] = str(ROOT / "configs" / "thresholds")
    os.environ.pop("SERVICE_KEY", None)
    os.environ.pop("EVAL_TARGET_SERVICE_KEY", None)

    from evalcore import db, release, testsets
    from evalcore.api import sync_testsets
    from evalcore.models import Case

    engine = db.get_engine(f"sqlite:///{a.db}")
    sync_testsets(engine)
    good, bad = free_port(), free_port()
    procs = [start_echo(good, False), start_echo(bad, True)]
    try:
        manifest = release.Manifest(
            name="e2e-echo",
            components=[
                release.Component(
                    name="echo",
                    plugin="echo",
                    set="echo",
                    target=f"http://127.0.0.1:{good}",
                    target_version="1.0.0",
                ),
                release.Component(
                    name="echo-faulty",
                    plugin="echo",
                    set="echo",
                    target=f"http://127.0.0.1:{bad}",
                    target_version="1.0.0-faulty",
                ),
            ],
        )
        rec = release.run_release(engine, manifest, seed=42)
    finally:
        for p in procs:
            p.terminate()
    draft = testsets.fork("echo", a.testsets)
    new = Case(
        id="e2e-unreviewed",
        source="llm",
        input={"path": "/ok"},
        expected={"status": 200},
        tags=["e2e"],
    )
    testsets.save_draft(draft.model_copy(update={"cases": [*draft.cases, new]}), a.testsets)
    conf = seed_conformance(a.db)
    print(
        f"release {rec.id} certified={rec.certified}; draft echo has 1 unreviewed case; "
        f"conformance {conf}"
    )


def seed_conformance(db_path: Path) -> str:
    """A real (not sample) conformance check of a few doc and manual rules, stored for the
    Conformance page: no network, no test runs, so the seed stays fast."""
    import time

    from conformance import engine as ce
    from conformance import store

    book = ce.load_rulebook(ROOT / "conformance" / "rulebook.yaml")
    ctx = ce.make_context(
        book, api=None, web=None, local=True, db_url=None, root=ROOT, confirmations={}
    )
    rules = ce.select_rules(book, rule=["R00", "R33", "R34", "R39", "R46"])
    report = ce.build_report(ce.evaluate(rules, ctx), ctx, time.monotonic())
    store.save(store.engine(f"sqlite:///{db_path}"), report)
    return f"{report['summary']['PASS']}/{report['summary']['total']} pass"


if __name__ == "__main__":
    main()
