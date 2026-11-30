"""absent: a regex must match nowhere in the given paths. `path#Heading` limits the search to
one markdown section. `exclude_default: mock_exclude` adds the rulebook's default excludes."""

import re

from conformance.checks.paths import files_under, section
from conformance.model import CheckResult

T = "absent"
MAX_LISTED = 20


def _excludes(spec, ctx) -> list[str]:
    ex = list(spec.get("exclude", []))
    if key := spec.get("exclude_default"):
        ex += ctx.defaults.get(key, [])
    return ex


def _scan(text: str, rx, rel: str) -> list[str]:
    return [
        f"{rel}:{i}: {line.strip()[:160]}"
        for i, line in enumerate(text.splitlines(), 1)
        if rx.search(line)
    ]


def run(spec, ctx) -> CheckResult:
    rx = re.compile(spec["pattern"])
    hits, scanned = [], 0
    for pattern in spec["paths"]:
        path, _, heading = pattern.partition("#")
        for f in files_under(ctx.root, path, _excludes(spec, ctx)):
            try:
                data = f.read_bytes()
            except OSError:
                continue
            if b"\x00" in data:
                continue  # binary files cannot carry a source-level marker
            # non-UTF-8 text (e.g. Latin-1) is still text: scan it, never skip it silently
            text = data.decode("utf-8", errors="replace")
            if heading:
                text = section(text, heading)
                if text is None:
                    raise ValueError(f"{path} has no heading '{heading}' to scan")
            scanned += 1
            hits += _scan(text, rx, f.relative_to(ctx.root).as_posix())
    if scanned == 0:
        raise ValueError(f"no files matched {spec['paths']}: an empty scan proves nothing")
    if hits:
        more = f" (+{len(hits) - MAX_LISTED} more)" if len(hits) > MAX_LISTED else ""
        return CheckResult.bad(
            T,
            f"/{spec['pattern']}/ found {len(hits)}×, first: {hits[0]}",
            "\n".join(hits[:MAX_LISTED]) + more,
        )
    return CheckResult.ok(T, f"/{spec['pattern']}/ absent from {scanned} file(s)")
