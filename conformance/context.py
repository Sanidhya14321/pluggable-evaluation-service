"""Everything a check needs: repo root, base URLs, database, and the batched test runs."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def expand(value: str, env: dict[str, str] | None = None) -> str:
    """${VAR} / ${VAR:-default} expansion; an unset variable without a default is empty, and
    a check that needs that base then reports it as an error."""
    env = os.environ if env is None else env
    return re.sub(
        r"\$\{(\w+)(?::-([^}]*))?\}", lambda m: env.get(m.group(1)) or (m.group(2) or ""), value
    )


@dataclass
class Context:
    root: Path = ROOT
    bases: dict[str, str] = field(default_factory=dict)  # {"api": url, "web": url}
    db_url: str | None = None
    local: bool = False
    timeout_s: float = 600.0
    defaults: dict[str, Any] = field(default_factory=dict)
    confirmations: dict[str, dict] = field(default_factory=dict)
    # filled lazily by the batch runners in checks/test.py, shared by every rule
    batches: dict[str, Any] = field(default_factory=dict)
    pending_tests: dict[str, set] = field(default_factory=dict)

    def base(self, name: str) -> str:
        url = self.bases.get(name, "").rstrip("/")
        if not url:
            raise RuntimeError(f"base '{name}' has no URL (set --base-url / API_URL / BASE_URL)")
        return url

    def database_url(self) -> str:
        return self.db_url or os.environ.get("DATABASE_URL") or f"sqlite:///{self.root}/evalcore.db"

    def python(self) -> str:
        for cand in (self.root / ".venv/bin/python", ROOT / ".venv/bin/python"):
            if cand.exists():
                return str(cand)
        import sys

        return sys.executable
