"""A deliberately tiny JSONPath subset: `$`, `.key`, `[N]`, `[*]` and `[?(@.k=='v')]`.
Conditions: exists, ==, !=, >=, <=, len>=, matches, in."""

from __future__ import annotations

import re
from typing import Any

TOKEN = re.compile(r"\.(\w+)|\[(\d+)\]|\[\*\]|\[\?\(@\.(\w+)\s*==\s*'([^']*)'\)\]")
MISSING = object()


def select(doc: Any, path: str) -> list[Any]:
    if not path.startswith("$"):
        raise ValueError(f"JSONPath must start with $: {path}")
    nodes, rest = [doc], path[1:]
    while rest:
        m = TOKEN.match(rest)
        if not m:
            raise ValueError(f"unsupported JSONPath segment: {rest!r}")
        key, idx, fkey, fval = m.groups()
        nxt = []
        for n in nodes:
            if key is not None:
                nxt += [n[key]] if isinstance(n, dict) and key in n else []
            elif idx is not None:
                nxt += [n[int(idx)]] if isinstance(n, list) and int(idx) < len(n) else []
            elif fkey is not None:
                nxt += (
                    [x for x in n if isinstance(x, dict) and str(x.get(fkey)) == fval]
                    if isinstance(n, list)
                    else []
                )
            else:  # [*]
                nxt += (
                    list(n)
                    if isinstance(n, list)
                    else list(n.values())
                    if isinstance(n, dict)
                    else []
                )
        nodes, rest = nxt, rest[m.end() :]
    return nodes


def _cmp(v: Any, op: str, want: Any) -> bool:
    if op == "==":  # JSON true is not 1: a bool only equals a bool
        return v == want and isinstance(v, bool) == isinstance(want, bool)
    if op == "!=":
        return not (v == want and isinstance(v, bool) == isinstance(want, bool))
    if op == ">=":
        return v is not None and v >= want
    if op == "<=":
        return v is not None and v <= want
    if op == "len>=":
        return hasattr(v, "__len__") and len(v) >= want
    if op == "matches":
        return v is not None and re.search(str(want), str(v)) is not None
    if op == "in":
        return v in want
    raise ValueError(f"unknown JSON condition op '{op}'")


def evaluate(doc: Any, cond: dict) -> tuple[bool, str]:
    path, op, want = cond["path"], cond.get("op", "exists"), cond.get("value")
    nodes = select(doc, path)
    if op == "exists":
        ok = bool(nodes) and all(n is not None for n in nodes)
        return ok, "" if ok else f"{path} is missing or null"
    if not nodes:
        return False, f"{path} selected nothing"
    bad = [n for n in nodes if not _cmp(n, op, want)]
    return (not bad), ("" if not bad else f"{path} = {bad[0]!r}, expected {op} {want!r}")
