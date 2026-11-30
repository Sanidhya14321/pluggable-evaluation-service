"""Enforces CLAUDE.md rule 1: the core is app-agnostic."""

import ast
import re
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "evalcore"
FORBIDDEN_PACKAGES = ("plugins", "apps", "conformance")  # conformance is an extension
FORBIDDEN_WORDS = re.compile(r"chunk|conversation|refusal|\bauc\b", re.IGNORECASE)


def _core_files():
    files = sorted(CORE.rglob("*.py"))
    assert files, "evalcore/ has no python files?"
    return files


def _imports(path: Path) -> list[str]:
    mods = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            mods += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
    return mods


def test_core_never_imports_plugins_or_apps():
    bad = [
        (p.name, m)
        for p in _core_files()
        for m in _imports(p)
        if m.split(".")[0] in FORBIDDEN_PACKAGES
    ]
    assert not bad, f"evalcore imports app/plugin code: {bad}"


def test_core_has_no_app_specific_vocabulary():
    hits = []
    for p in _core_files():
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if m := FORBIDDEN_WORDS.search(line):
                hits.append(f"{p.name}:{i}: {m.group(0)!r}")
    assert not hits, "app vocabulary in core:\n" + "\n".join(hits)


def test_core_never_averages_latency():
    for p in _core_files():
        for i, line in enumerate(p.read_text().splitlines(), 1):
            low = line.lower()
            if "mean" in low and ("latency" in low or "ttft" in low):
                raise AssertionError(f"{p.name}:{i} looks like a mean latency: {line.strip()}")


def test_common_imports_nothing_from_core_plugins_or_apps():
    """common/ is shared infrastructure imported by evalcore AND by every app: it must not
    depend on any of them (else the core would reach apps through it)."""
    common = Path(__file__).resolve().parents[1] / "common"
    bad = [
        f"{p.name}: {m}"
        for p in sorted(common.rglob("*.py"))
        for m in _imports(p)
        if m.split(".")[0] in ("evalcore", "plugins", "apps")
    ]
    assert bad == [], bad
