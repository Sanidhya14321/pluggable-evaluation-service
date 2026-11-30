"""testset: published sets in the repo satisfy counts and review rules.

name: exact, or a glob ("*", "rag/*"); version: latest (default) | all | N.
Conditions: checksum_valid, min_cases, min_where {"<dotted> == <literal>": N}, min_tagged
{tag: N}, all_reviewed, reviewer_not (regex), sources [..], field_present [dotted, ..]."""

from __future__ import annotations

import fnmatch
import json
import re
from typing import Any

from conformance.model import CheckResult
from evalcore import testsets

T = "testset"
MISSING = object()


def dotted(obj: Any, path: str) -> Any:
    for part in path.split("."):
        obj = obj.get(part, MISSING) if isinstance(obj, dict) else MISSING
        if obj is MISSING:
            return MISSING
    return obj


def _where(case: dict, expr: str) -> bool:
    m = re.match(r"^\s*([\w.]+)\s*(==|!=)\s*(.+?)\s*$", expr)
    if not m:
        raise ValueError(f"bad min_where expression {expr!r}")
    got, want = dotted(case, m.group(1)), json.loads(m.group(3))
    return (got == want) if m.group(2) == "==" else (got != want)


def _sets(spec, root) -> list:
    names = [n for n in testsets.names(root) if fnmatch.fnmatch(n, spec["name"])]
    if not names:
        raise LookupError(f"no test set matches '{spec['name']}'")
    out, version = [], spec.get("version", "latest")
    for n in names:
        vs = testsets.published_versions(n, root)
        if not vs:
            continue
        for v in vs if version == "all" else [vs[-1] if version == "latest" else int(version)]:
            out.append(testsets.load_published(n, v, root))  # verifies the checksum
    if not out:
        raise LookupError(f"'{spec['name']}' has no published versions")
    return out


def problems(ts, spec) -> list[str]:
    cases = [c.model_dump(mode="json") for c in ts.cases]
    ref, out = f"{ts.name}@v{ts.version}", []
    if (n := spec.get("min_cases")) and len(cases) < n:
        out.append(f"{ref} has {len(cases)} cases, needs ≥ {n}")
    for expr, n in (spec.get("min_where") or {}).items():
        k = sum(_where(c, expr) for c in cases)
        if k < n:
            out.append(f"{ref} has {k} cases where {expr}, needs ≥ {n}")
    for tag, n in (spec.get("min_tagged") or {}).items():
        k = sum(tag in (c.get("tags") or []) for c in cases)
        if k < n:
            out.append(f"{ref} has {k} cases tagged '{tag}', needs ≥ {n}")
    if spec.get("all_reviewed") and (
        bad := [c.id for c in ts.cases if not testsets.is_reviewed(c)]
    ):
        out.append(f"{ref}: {len(bad)} unreviewed cases, first {bad[0]}")
    if pat := spec.get("reviewer_not"):
        bad = [c["id"] for c in cases if re.search(pat, c.get("reviewed_by") or "")]
        if bad:
            out.append(f"{ref}: {len(bad)} cases reviewed by /{pat}/ ({', '.join(bad[:6])})")
    if allowed := spec.get("sources"):
        bad = [c["id"] for c in cases if c.get("source") not in allowed]
        if bad:
            out.append(f"{ref}: {len(bad)} cases with source not in {allowed}, first {bad[0]}")
    for field in spec.get("field_present") or []:
        bad = [c["id"] for c in cases if dotted(c, field) in (MISSING, None, "")]
        if bad:
            out.append(f"{ref}: {len(bad)} cases lack {field}, first {bad[0]}")
    return out


def run(spec, ctx) -> CheckResult:
    root, name = ctx.root / "testsets", spec["name"]
    exact = not any(ch in name for ch in "*?[")
    if exact and name in testsets.names(root) and not testsets.published_versions(name, root):
        # a known set that was never published is a failing requirement, not a crash
        blocker = testsets.publish_blocker(name, root) if testsets.has_draft(name, root) else None
        return CheckResult.bad(
            T,
            f"{name} has no published version" + (f" ({blocker[:200]})" if blocker else ""),
            blocker or "",
        )
    sets = _sets(spec, root)
    found = [p for ts in sets for p in problems(ts, spec)]
    refs = ", ".join(f"{ts.name}@v{ts.version}" for ts in sets)
    if found:
        return CheckResult.bad(T, found[0], "\n".join(found))
    return CheckResult.ok(T, f"{len(sets)} set(s) satisfy the conditions: {refs}")
