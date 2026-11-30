"""file: a path (glob) exists; optionally it contains a regex, a heading, a minimum size, a
section with at least N items, or does NOT contain a regex (`absent_in_file`)."""

import re

from conformance.checks.paths import braces, glob, section
from conformance.model import CheckResult

T = "file"


def _items(body: str) -> int:
    return len(re.findall(r"^\s*(?:[-*]|\d+\.)\s+\S|^#{2,6}\s+\S", body, re.MULTILINE))


def _one(path, spec, ctx) -> str | None:
    """None when this file satisfies every condition, else the reason it does not."""
    text = path.read_text(errors="replace")
    rel = path.relative_to(ctx.root).as_posix()
    if (n := spec.get("min_bytes")) and len(text.encode()) < n:
        return f"{rel} is {len(text.encode())} bytes, needs ≥ {n}"
    if (pat := spec.get("contains")) and not re.search(pat, text, re.MULTILINE):
        return f"{rel} does not contain /{pat}/"
    if (pat := spec.get("absent_in_file")) and (m := re.search(pat, text, re.MULTILINE)):
        return f"{rel} still contains {m.group(0)!r}"
    if heading := spec.get("heading"):
        body = section(text, heading)
        if body is None:
            return f"{rel} has no heading containing '{heading}'"
        if (k := spec.get("section_min_items")) and _items(body) < k:
            return f"{rel} § '{heading}' has {_items(body)} items, needs ≥ {k}"
    return None


def run(spec, ctx) -> CheckResult:
    found = []
    for alt in braces(spec["path"]):  # every {a,b} alternative must exist
        hits = glob(ctx.root, alt)
        if not hits:
            return CheckResult.bad(T, f"{alt} does not exist")
        found += hits
    problems = [p for p in (_one(f, spec, ctx) for f in found if f.is_file()) if p]
    if problems:  # conditions hold for every matched file
        return CheckResult.bad(T, problems[0], "\n".join(problems))
    names = ", ".join(f.relative_to(ctx.root).as_posix() for f in found[:5])
    return CheckResult.ok(T, f"{len(found)} file(s) match: {names}")
