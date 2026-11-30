"""Maintenance helper: replace whole rule blocks in rulebook.yaml by id, keeping every other
line (comments included) as written. Usage: python -m conformance.tools.replace_rules PATCH.yaml

PATCH.yaml holds rule blocks in the rulebook's own format (`  - id: R07` … ); each replaces
the block with the same id, or is appended to the end when the id is new."""

from __future__ import annotations

import re
import sys
from pathlib import Path

BOOK = Path(__file__).resolve().parents[1] / "rulebook.yaml"
START = re.compile(r"^  - id: (R\d+)\s*$", re.MULTILINE)


def blocks(text: str) -> dict[str, tuple[int, int]]:
    """id → (start, end) offsets; a block ends at the next rule or the next section comment."""
    marks = [(m.group(1), m.start()) for m in START.finditer(text)]
    out = {}
    for i, (rid, s) in enumerate(marks):
        nxt = marks[i + 1][1] if i + 1 < len(marks) else len(text)
        sect = re.search(r"^# ", text[s:nxt], re.MULTILINE)
        out[rid] = (s, s + sect.start() if sect else nxt)
    return out


def main(patch_path: str) -> None:
    text, patch = BOOK.read_text(), Path(patch_path).read_text()
    for m in reversed(list(START.finditer(patch))):
        rid = m.group(1)
        nxt = [x.start() for x in START.finditer(patch) if x.start() > m.start()]
        new = patch[m.start() : nxt[0] if nxt else len(patch)].rstrip() + "\n\n"
        where = blocks(text)
        if rid in where:
            s, e = where[rid]
            text = text[:s] + new + text[e:]
        else:
            text = text.rstrip() + "\n\n" + new
    BOOK.write_text(text.rstrip() + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
