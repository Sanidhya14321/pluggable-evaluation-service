"""cli: a shell command exits with the expected code; stdout (stripped) matches a regex.

`python` at the start of a command is the checker's interpreter, and VENV points make at the
same environment, so rules never hard-code a virtualenv path."""

import os
import re
import subprocess
from pathlib import Path

from conformance.model import CheckResult

T = "cli"


def _env(spec, ctx) -> dict:
    env = {**os.environ, **{k: str(v) for k, v in spec.get("env", {}).items()}}
    py = Path(ctx.python())
    env["PATH"] = f"{py.parent}{os.pathsep}{env.get('PATH', '')}"
    # tools read the same database as the db/run checks (local SQLite unless configured)
    env.setdefault("CONFORMANCE_DATABASE_URL", ctx.database_url())
    if (py.parent.parent / "pyvenv.cfg").exists():
        env.setdefault("VENV", str(py.parent.parent))
    return env


def run(spec, ctx) -> CheckResult:
    cmd = spec["cmd"]
    if cmd.startswith("python "):
        cmd = f"{ctx.python()} {cmd[7:]}"
    proc = subprocess.run(
        cmd,
        shell=True,
        cwd=ctx.root,
        env=_env(spec, ctx),  # noqa: S602
        capture_output=True,
        text=True,
        timeout=spec.get("timeout", ctx.timeout_s),
    )
    out = proc.stdout.strip()
    tail = (proc.stdout + proc.stderr)[-4000:]
    want = spec.get("exit", 0)
    if proc.returncode != want:
        return CheckResult.bad(
            T, f"`{spec['cmd']}` exited {proc.returncode}, expected {want}", tail
        )
    if (pat := spec.get("stdout")) is not None and not re.search(pat, out):
        first = out.splitlines()[0][:120] if out else "<empty>"
        return CheckResult.bad(
            T, f"`{spec['cmd']}` output does not match /{pat}/ (got {first!r})", tail
        )
    return CheckResult.ok(T, f"`{spec['cmd']}` exited {want}", tail)
