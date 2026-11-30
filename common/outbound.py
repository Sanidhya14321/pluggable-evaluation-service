"""What credentials may leave this process with an outbound call (docs/SECURITY.md A01/A02).

1. Env-var credentials a target URL may name (e.g. a connector's `api_key_env=NAME`). A run's
   target URL comes from a user (POST /runs), so a name is honoured only if
   - it is not one of this deployment's own secrets (NEVER_SEND, or EVAL_* / AUTH_* names), and
   - it is in EVAL_TARGET_KEY_ENVS (comma-separated, operator-set); when that is unset, dev
     accepts names shaped like *_API_KEY and prod accepts none.
2. The internal SERVICE_KEY is sent only to hosts listed EXACTLY in EVAL_INTERNAL_HOSTS
   (comma-separated host[:port]; no wildcards): never to third-party targets."""

import os
import re
from urllib.parse import urlsplit

from common.ssrf import DEFAULT_PORTS, is_prod

NEVER_SEND = frozenset(
    {
        "SERVICE_KEY", "EVAL_TARGET_SERVICE_KEY", "EVAL_JWT_SECRET", "EVAL_BFF_SECRET",
        "DATABASE_URL", "ASSISTANT_DATABASE_URL", "AUTH_SECRET", "AUTH_GITHUB_SECRET",
    }
)  # fmt: skip
_API_KEY_SHAPE = re.compile(r"^[A-Z][A-Z0-9_]*_API_KEY(_FALLBACK)?$")


class CredentialNotAllowed(ValueError):
    pass


def check_key_env(name: str) -> str:
    """Return `name` if a target may ask for this env var's value to be sent; else raise."""
    if name in NEVER_SEND or name.startswith(("EVAL_", "AUTH_")):
        raise CredentialNotAllowed(f"env var {name!r} is one of this service's own secrets")
    listed = {n.strip() for n in os.environ.get("EVAL_TARGET_KEY_ENVS", "").split(",") if n.strip()}
    if listed:
        if name not in listed:
            raise CredentialNotAllowed(f"env var {name!r} is not in EVAL_TARGET_KEY_ENVS")
        return name
    if is_prod() or not _API_KEY_SHAPE.match(name):
        raise CredentialNotAllowed(
            f"env var {name!r} not allowed: set EVAL_TARGET_KEY_ENVS to the names targets may use"
        )
    return name


def _hostport(url: str) -> str | None:
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        port = p.port or DEFAULT_PORTS.get(p.scheme)
    except ValueError:
        return None
    return f"{host}:{port}" if host and port else None


def internal_host(url: str) -> bool:
    """Is `url` one of our own services (exact host[:port] match in EVAL_INTERNAL_HOSTS)?

    When EVAL_INTERNAL_HOSTS is unset in production (EVAL_ENV=prod), the hosts of
    EVAL_TARGET_ALLOWLIST count: there that list must be exactly our six target origins. So a
    deployment that predates this setting keeps authenticating to its own targets, and a
    third-party host is still never sent the key."""
    hp = _hostport(url)
    if hp is None:
        return False
    listed = os.environ.get("EVAL_INTERNAL_HOSTS", "").strip()
    if not listed and os.environ.get("EVAL_ENV", "dev").lower() in ("prod", "production"):
        listed = ",".join(
            h
            for o in os.environ.get("EVAL_TARGET_ALLOWLIST", "").split(",")
            if (h := _hostport(o.strip()) or "")
        )
    for entry in listed.split(","):
        entry = entry.strip().lower()
        if not entry:
            continue
        if ":" not in entry:  # bare host: its default https/http ports
            if hp in (f"{entry}:443", f"{entry}:80"):
                return True
        elif hp == entry:
            return True
    return False
