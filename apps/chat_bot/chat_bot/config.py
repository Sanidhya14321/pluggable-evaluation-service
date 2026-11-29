"""Load config.yaml (paths resolved relative to the app directory) and the .env file."""

import os
import re
from pathlib import Path

import yaml

APP_DIR = Path(__file__).resolve().parents[1]


def load(path: Path | None = None) -> dict:
    path = path or Path(os.environ.get("CHAT_CONFIG") or APP_DIR / "config.yaml")
    cfg = yaml.safe_load(path.read_text())
    base = path.parent
    for key in ("scope_file", "faq_file", "oos_examples_file"):
        cfg[key] = (base / cfg[key]).resolve()
    gate = cfg["scope_gate"]
    gate["raw_dir"] = Path(os.environ.get("CHAT_RAW_DIR") or base / gate["raw_dir"]).resolve()
    gate["cache_dir"] = Path(os.environ.get("CHAT_GATE_DIR") or base / gate["cache_dir"]).resolve()
    return cfg


def load_env_file(path: Path | None = None) -> int:
    """KEY=VALUE lines into os.environ without overriding what is set (real env wins).
    Default: CHAT_ENV_FILE, else the repo-root .env. Values are never logged."""
    path = path or Path(os.environ.get("CHAT_ENV_FILE") or APP_DIR.parents[1] / ".env")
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


def _env_value(raw: str) -> str:
    """A .env value: quoted → the text inside the quotes; unquoted → up to an inline " #"
    comment (so `LLM_SEED=   # empty` is the empty string, not the comment)."""
    v = raw.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return re.split(r"\s+#", v, maxsplit=1)[0].strip() if not v.startswith("#") else ""
