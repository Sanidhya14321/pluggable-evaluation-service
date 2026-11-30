"""test / e2e: a pytest node id, a vitest file or a Playwright spec passes.

Every target in the rulebook is registered before the first check runs (`register`), and each
runner executes ONCE over the union of its targets, writing JUnit XML. Each rule then reads the
testcases its target selects. Zero selected testcases is an ERROR: nothing was proven."""

from __future__ import annotations

import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from conformance.model import CheckResult


@dataclass
class Case:
    file: str  # repo-relative path of the test file
    name: str  # test name without parameters (pytest) or full title (vitest/playwright)
    status: str  # passed | failed | skipped


def runner_for(target: str) -> str:
    if target.startswith("web/e2e/"):
        return "playwright"
    if target.startswith("web/"):
        return "vitest"
    return "pytest"


def _target(spec) -> str:
    return spec.get("target") or spec.get("spec") or spec["test"]


def register(spec, ctx) -> None:
    t = _target(spec)
    ctx.pending_tests.setdefault(runner_for(t), set()).add(t.split("::")[0])


def _status(tc: ET.Element) -> str:
    if tc.find("failure") is not None or tc.find("error") is not None:
        return "failed"
    return "skipped" if tc.find("skipped") is not None else "passed"


def _py_node(classname: str, root: Path) -> tuple[str, str]:
    """tests.plugins.rag.test_checks.TestX → ("tests/plugins/rag/test_checks.py", "TestX::")"""
    parts = classname.split(".")
    for k in range(len(parts), 0, -1):
        cand = "/".join(parts[:k]) + ".py"
        if (root / cand).exists():
            return cand, "".join(f"{c}::" for c in parts[k:])
    return "/".join(parts) + ".py", ""


def _py_file(classname: str, root: Path) -> str:
    return _py_node(classname, root)[0]


def parse_junit(xml: str, runner: str, root: Path) -> list[Case]:
    cases = []
    for tc in ET.fromstring(xml).iter("testcase"):
        cls, name = tc.get("classname", ""), tc.get("name", "")
        if runner == "pytest":
            file, klass = _py_node(cls, root)  # keep the class: TestA::x is not TestB::x
            cases.append(Case(file, klass + name.split("[")[0], _status(tc)))
        else:
            prefix = "web/" if runner == "vitest" else "web/e2e/"
            f = tc.get("file") or cls
            f = f if f.startswith("web/") else prefix + f.removeprefix("e2e/")
            cases.append(Case(f, name, _status(tc)))
    return cases


def _command(runner: str, targets: list[str], out: str, ctx) -> tuple[list[str], Path, dict]:
    env = dict(os.environ)
    if runner == "pytest":
        cmd = [
            ctx.python(),
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junitxml={out}",
            "-o",
            "junit_family=xunit1",
            *targets,
        ]
        return cmd, ctx.root, env
    rel = [t.removeprefix("web/") for t in targets]
    if runner == "vitest":
        return (
            ["npx", "vitest", "run", "--reporter=junit", f"--outputFile={out}", *rel],
            ctx.root / "web",
            env,
        )
    env["PLAYWRIGHT_JUNIT_OUTPUT_NAME"] = out
    return ["npx", "playwright", "test", "--reporter=junit", *rel], ctx.root / "web", env


def batch(runner: str, ctx) -> list[Case]:
    if runner in ctx.batches:
        return ctx.batches[runner]
    targets = sorted(ctx.pending_tests.get(runner, set()))
    with tempfile.TemporaryDirectory() as tmp:
        out = str(Path(tmp) / "junit.xml")
        cmd, cwd, env = _command(runner, targets, out, ctx)
        proc = subprocess.run(
            cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=ctx.timeout_s * 3
        )
        if not Path(out).exists():
            raise RuntimeError(
                f"{runner} wrote no JUnit report (exit {proc.returncode}): "
                f"{(proc.stdout + proc.stderr)[-600:]}"
            )
        cases = parse_junit(Path(out).read_text(), runner, ctx.root)
        if not cases:  # e.g. Playwright's web server never started (port in use)
            raise RuntimeError(
                f"{runner} ran no tests (exit {proc.returncode}): "
                f"{(proc.stdout + proc.stderr)[-600:]}"
            )
        ctx.batches[runner] = cases
    return ctx.batches[runner]


def select(cases: list[Case], target: str, grep: str | None) -> list[Case]:
    path, _, node = target.partition("::")
    path = path.rstrip("/")
    picked = [c for c in cases if c.file == path or c.file.startswith(path + "/")]
    if node:
        # "file::TestA::test_x" or the bare "file::test_x" (any class)
        picked = [c for c in picked if c.name == node or c.name.endswith("::" + node)]
    if grep:
        picked = [c for c in picked if grep.lower() in c.name.lower()]
    return picked


def run(spec, ctx) -> CheckResult:
    t, kind = _target(spec), spec.get("type", "test")
    register(spec, ctx)
    picked = select(batch(runner_for(t), ctx), t, spec.get("grep"))
    label = t + (f" ~ '{spec['grep']}'" if spec.get("grep") else "")
    if not picked:
        raise LookupError(f"{label}: no testcases selected (renamed or not collected?)")
    failed = [c.name for c in picked if c.status == "failed"]
    passed = sum(c.status == "passed" for c in picked)
    listing = "\n".join(f"{c.status:7} {c.file}::{c.name}" for c in picked)
    if failed:
        return CheckResult.bad(kind, f"{label}: {len(failed)} failed, first {failed[0]}", listing)
    if passed == 0:
        return CheckResult.bad(kind, f"{label}: every selected test was skipped", listing)
    skipped = len(picked) - passed
    note = f", {skipped} skipped" if skipped else ""
    where = " (seeded local stack, not the deployment)" if runner_for(t) == "playwright" else ""
    return CheckResult.ok(kind, f"{label}: {passed} passed{note}{where}", listing)
