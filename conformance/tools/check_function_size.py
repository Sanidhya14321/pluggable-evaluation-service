"""Exit 1 if any function in plugins/*/checks.py is longer than --max lines (demo rule:
one check ≈ one function ≤ ~30 lines, small enough to edit live)."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def long_functions(base: Path, limit: int) -> list[str]:
    out = []
    for f in sorted(base.glob("*/checks.py")):
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                n = node.end_lineno - node.lineno + 1
                if n > limit:
                    out.append(f"{f.relative_to(ROOT)}:{node.lineno} {node.name} is {n} lines")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base", nargs="?", default="plugins")
    ap.add_argument("--max", type=int, default=35)
    a = ap.parse_args()
    bad = long_functions(ROOT / a.base, a.max)
    print("\n".join(bad) or f"every check function is ≤ {a.max} lines")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
