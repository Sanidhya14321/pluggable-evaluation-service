"""arch: the architecture test passes, and/or `git diff` of named paths between two refs is
empty (a plugin was added without touching the core)."""

import subprocess

from conformance.checks import test as test_check
from conformance.model import CheckResult

T = "arch"


def register(spec, ctx) -> None:
    if spec.get("test"):
        test_check.register({"target": spec["test"]}, ctx)


def run(spec, ctx) -> CheckResult:
    notes = []
    if spec.get("test"):
        res = test_check.run({"target": spec["test"], "type": T}, ctx)
        if res.status != "pass":
            return res
        notes.append(res.reason)
    if spec.get("paths"):
        a, b = spec["from_ref"], spec.get("to_ref", "HEAD")
        proc = subprocess.run(
            ["git", "diff", "--stat", a, b, "--", *spec["paths"]],
            cwd=ctx.root,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"git diff {a} {b} failed: {proc.stderr.strip()[:300]}")
        if proc.stdout.strip():
            return CheckResult.bad(
                T, f"{', '.join(spec['paths'])} changed between {a} and {b}", proc.stdout
            )
        notes.append(f"{', '.join(spec['paths'])} unchanged {a}..{b}")
    if not notes:
        raise ValueError("arch check needs `test` and/or `paths`")
    return CheckResult.ok(T, "; ".join(notes))
