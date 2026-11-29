"""Load config.yaml and resolve paths. Profiles only change knobs, never the code path."""

import os
import re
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
        key, value = key.strip(), _env_value(value)
        if key and key not in os.environ:
            os.environ[key] = value
            n += 1
    return n


@lru_cache
def _raw(path: str | None = None) -> tuple[dict[str, Any], Path]:
    cfg_path = Path(path or os.environ.get("RAG_CONFIG", APP_DIR / "config.yaml"))
    return yaml.safe_load(cfg_path.read_text()), cfg_path.parent


def corpora(path: str | None = None) -> list[str]:
    return sorted(_raw(path)[0]["corpora"])


def default_corpus(path: str | None = None) -> str:
    return os.environ.get("CORPUS") or _raw(path)[0]["default_corpus"]


def load(path: str | None = None, corpus: str | None = None) -> dict[str, Any]:
    """Flat config for ONE corpus: shared settings + that corpus' dir, chunks file, cache dir,
    organization and min_relevance. Without `corpus`, the default (env CORPUS) is used."""
    raw, base = _raw(path)
    name = corpus or default_corpus(path)
    if name not in raw["corpora"]:
        raise KeyError(f"unknown corpus {name!r}; have {sorted(raw['corpora'])}")
    c = raw["corpora"][name]
    is_default = name == default_corpus(path)
    env_dir = os.environ.get("RAG_CORPUS_DIR") if is_default else None
    env_cache = os.environ.get("RAG_CACHE_DIR") if is_default else None
    shared = {k: v for k, v in raw.items() if k not in ("corpora", "default_corpus")}
    return {
        **shared,
        "corpus": name,
        "corpus_dir": Path(env_dir or base / c["dir"]).resolve(),
        "cache_dir": Path(env_cache or base / c["cache_dir"]).resolve(),
        "chunks_file": (base / c["chunks_file"]).resolve(),
        "organization": c.get("organization", ""),
        "source_labels": dict(c.get("source_labels") or {}),
        "min_relevance": float(c["min_relevance"]),
    }


def profile(name: str | None = None, cfg: dict[str, Any] | None = None) -> Profile:
    """A profile; its min_relevance is the corpus' unless the profile sets one explicitly."""
    cfg = cfg or load()
    name = name or cfg["default_profile"]
    if name not in cfg["profiles"]:
        raise KeyError(f"unknown profile {name!r}; have {sorted(cfg['profiles'])}")
    p = cfg["profiles"][name]
    return Profile(name=name, **{"min_relevance": cfg.get("min_relevance", 0.0), **p})


def _env_value(raw: str) -> str:
    """A .env value: quoted → the text inside the quotes; unquoted → up to an inline " #"
    comment (so `LLM_SEED=   # empty` is the empty string, not the comment)."""
    v = raw.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return re.split(r"\s+#", v, maxsplit=1)[0].strip() if not v.startswith("#") else ""
