"""Glob helpers shared by file/absent: brace expansion, `**`, excludes, `file#Heading` scopes."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".next", ".cache"}


def braces(pattern: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", pattern)
    if not m:
        return [pattern]
    head, tail = pattern[: m.start()], pattern[m.end() :]
    return [p for alt in m.group(1).split(",") for p in braces(head + alt + tail)]


def excluded(rel: str, excludes: list[str]) -> bool:
    return any(
        fnmatch.fnmatch(rel, e) or rel.startswith(e.rstrip("*").rstrip("/") + "/")
        for e in excludes
        if e
    )


def glob(root: Path, pattern: str, excludes: list[str] | None = None) -> list[Path]:
    out: list[Path] = []
    for pat in braces(pattern):
        if not any(ch in pat for ch in "*?["):
            p = root / pat
            out += [p] if p.exists() else []
            continue
        if pat.endswith("**"):  # Python 3.11: a trailing ** matches directories only
            pat += "/*"
        out += [
            p
            for p in root.glob(pat)
            if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_DIRS)
        ]
    return [
        p for p in sorted(set(out)) if not excluded(p.relative_to(root).as_posix(), excludes or [])
    ]


def files_under(root: Path, pattern: str, excludes: list[str]) -> list[Path]:
    """Files matching `pattern`; a directory pattern means every file under it."""
    found = []
    for p in glob(root, pattern, excludes):
        if p.is_dir():
            found += [
                q
                for q in p.rglob("*")
                if q.is_file()
                and not (set(q.relative_to(root).parts) & SKIP_DIRS)
                and not excluded(q.relative_to(root).as_posix(), excludes)
            ]
        else:
            found.append(p)
    return found


def section(text: str, heading: str) -> str | None:
    """The body under the first markdown heading containing `heading` (case-insensitive),
    up to the next heading of the same or higher level."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m and heading.lower() in m.group(2).lower():
            level, body = len(m.group(1)), []
            for nxt in lines[i + 1 :]:
                n = re.match(r"^(#{1,6})\s", nxt)
                if n and len(n.group(1)) <= level:
                    break
                body.append(nxt)
            return "\n".join(body)
    return None
