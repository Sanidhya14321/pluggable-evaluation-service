"""Run the echo plugin end to end and exit with evalcore's own exit code (0 certified, 1 not),
without touching committed files (the Makefile target writes docs/examples/).

  python -m conformance.tools.echo_run              # healthy target → expect 0
  python -m conformance.tools.echo_run --fault      # target returns 503 → expect 1
  python -m conformance.tools.echo_run --crash      # a check raises → error → expect 1"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fault", action="store_true")
    ap.add_argument("--crash", action="store_true")
    a = ap.parse_args()
    port, bin_dir = free_port(), Path(sys.executable).parent
    env = {**os.environ, "ECHO_FAULT": "1" if a.fault else "0"}
    target = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(ROOT / "apps/echo_target"),
            "main:app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
    )
    try:
        for _ in range(40):
            try:
                httpx.get(f"http://127.0.0.1:{port}/health", timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.25)
        with tempfile.TemporaryDirectory() as tmp:
            run_env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp}/echo.db"}
            if a.crash:
                run_env["ECHO_CRASH_CHECK"] = "1"
            proc = subprocess.run(
                [
                    str(bin_dir / "evalcore"),
                    "run",
                    "--plugin",
                    "echo",
                    "--set",
                    "echo@latest",
                    "--target",
                    f"http://127.0.0.1:{port}",
                    "--target-version",
                    "conformance",
                    "--out",
                    f"{tmp}/out.json",
                ],
                cwd=ROOT,
                env=run_env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        print(proc.stdout[-2000:])
        print(f"exit code: {proc.returncode}")
        return proc.returncode
    finally:
        target.terminate()


if __name__ == "__main__":
    sys.exit(main())
