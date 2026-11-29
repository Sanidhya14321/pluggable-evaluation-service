"""config.yaml (paths relative to the app directory) + env overrides + the repo .env."""

import os
import re
from pathlib import Path

import yaml

APP_DIR = Path(__file__).resolve().parents[1]


def load(path: Path | None = None) -> dict:
    path = path or Path(os.environ.get("ASSISTANT_CONFIG") or APP_DIR / "config.yaml")
    cfg = yaml.safe_load(path.read_text())
    svc = cfg["services"]
    for key, env in (("rag_url", "RAG_URL"), ("chat_url", "CHAT_URL"), ("ml_url", "ML_URL")):
        svc[key] = normalise_url(os.environ.get(env) or svc[key], v1=key == "chat_url")
    # Its own variable: the repo .env's DATABASE_URL is evalcore's (a relative sqlite path).
    db = os.environ.get("ASSISTANT_DATABASE_URL")
    if os.getenv("TARGET_PRODUCTION") == "1":
        from sqlalchemy.engine import make_url

        db = os.environ["DATABASE_URL"]
        url = make_url(db)
        if url.get_backend_name() not in {"postgres", "postgresql"} or url.query.get(
            "sslmode"
        ) not in {"require", "verify-ca", "verify-full"}:
            raise RuntimeError("Assistant production storage requires Postgres with TLS")
    cfg["trace_url"] = db or f"sqlite:///{(path.parent / cfg['trace_db']).resolve()}"
    return cfg


def normalise_url(url: str, v1: bool = False) -> str:
    """Render's `hostport` has no scheme ("rag-bot:10000"); the chat bot's OpenAI base needs
    /v1. So "host:port" → "http://host:port", and the chat URL gets /v1 if it has no path."""
    url = url.rstrip("/")
    if "://" not in url:
        url = "http://" + url
    if v1 and url.split("://", 1)[1].count("/") == 0:
        url += "/v1"
    return url


def load_env_file(path: Path | None = None) -> int:
    """KEY=VALUE lines into os.environ without overriding what is set. Values never logged."""
    path = path or Path(os.environ.get("ASSISTANT_ENV_FILE") or APP_DIR.parents[1] / ".env")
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
