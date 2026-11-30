"""Exit 1 unless every environment variable the deployed code reads is listed in .env.example.

Scans os.environ / os.getenv in Python services and process.env in web/ (tests excluded).
Variables set by the platform (CI, Render, Node) are not configuration and are ignored."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = re.compile(
    r"""os\.(?:environ\.get|getenv|environ\.setdefault)\(\s*["']([A-Z][A-Z0-9_]+)["']|"""
    r"""os\.environ\[\s*["']([A-Z][A-Z0-9_]+)["']\s*\]"""
)
JS = re.compile(r"process\.env\.([A-Z][A-Z0-9_]+)|process\.env\[\s*[\"']([A-Z][A-Z0-9_]+)")
PLATFORM = re.compile(
    r"^(GITHUB_|RENDER|CI$|NODE_ENV$|NEXT_RUNTIME$|PYTEST|E2E_|VERCEL|PORT$|"
    r"HOME$|PATH$|PWD$|TMPDIR$|HOSTNAME$)"
)
SKIP = (
    "tests/",
    "/tests/",
    "web/e2e/",
    "node_modules",
    "/tuning/",
    ".claude/",
    "scripts/",
    "conformance/",
    ".venv",
    ".next",
)


def used() -> dict[str, str]:
    found: dict[str, str] = {}
    for pattern, rx in (("**/*.py", PY), ("web/**/*.ts", JS), ("web/**/*.tsx", JS)):
        for f in ROOT.glob(pattern):
            rel = f.relative_to(ROOT).as_posix()
            if any(s in rel or rel.startswith(s) for s in SKIP):
                continue
            for m in rx.finditer(f.read_text(errors="replace")):
                name = m.group(1) or m.group(2)
                if not PLATFORM.match(name):
                    found.setdefault(name, rel)
    return found


def main() -> int:
    listed = set(
        re.findall(
            r"^\s*#?\s*([A-Z][A-Z0-9_]+)\s*=", (ROOT / ".env.example").read_text(), re.MULTILINE
        )
    )
    missing = {k: v for k, v in sorted(used().items()) if k not in listed}
    for k, where in missing.items():
        print(f"missing from .env.example: {k} (read in {where})")
    print(f"{len(missing)} missing" if missing else "every variable read is in .env.example")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
