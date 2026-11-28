"""Load config.yaml and resolve paths. Profiles only change knobs, never the code path."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

APP_DIR = Path(__file__).resolve().parents[1]
MODES = ("hybrid", "dense", "bm25")


@dataclass(frozen=True)
class Profile:
    name: str
    mode: str
    top_k: int
    retrieval_gate: bool
    min_relevance: float
    citation_check: bool

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"profile {self.name}: mode must be one of {MODES}")
        if self.top_k < 1:
            raise ValueError(f"profile {self.name}: top_k must be >= 1")


def load_env_file(path: Path | None = None) -> int:
    """Load KEY=VALUE lines from a .env file into os.environ without overriding variables that
    are already set (real environment wins). Default: RAG_ENV_FILE, else the repo-root .env.
    Values are never logged. Returns how many variables were set."""
    path = path or Path(os.environ.get("RAG_ENV_FILE") or APP_DIR.parents[1] / ".env")
    if not path.is_file():
        return 0
    n = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            n += 1
    return n


@lru_cache
def load(path: str | None = None) -> dict[str, Any]:
    cfg_path = Path(path or os.environ.get("RAG_CONFIG", APP_DIR / "config.yaml"))
    cfg = yaml.safe_load(cfg_path.read_text())
    base = cfg_path.parent
    cfg["corpus_dir"] = Path(os.environ.get("RAG_CORPUS_DIR") or base / cfg["corpus_dir"]).resolve()
    cfg["cache_dir"] = Path(os.environ.get("RAG_CACHE_DIR") or base / cfg["cache_dir"]).resolve()
    return cfg


def profile(name: str | None = None, cfg: dict[str, Any] | None = None) -> Profile:
    cfg = cfg or load()
    name = name or cfg["default_profile"]
    if name not in cfg["profiles"]:
        raise KeyError(f"unknown profile {name!r}; have {sorted(cfg['profiles'])}")
    return Profile(name=name, **cfg["profiles"][name])
