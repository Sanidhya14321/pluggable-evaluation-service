"""Authentication, roles and the audit trail (app-agnostic; docs/SECURITY.md A01/A07/A09).

Roles: viewer (read reports), reviewer (review/edit/reject cases, fork and publish test sets),
runner (start runs and releases), admin (everything, API keys, audit log). Public read access
is configurable (EVAL_PUBLIC_READ, default on for the demo).

Identities
- People sign in on the frontend (GitHub OAuth via Auth.js). Its backend, which holds
  EVAL_BFF_SECRET, exchanges the verified GitHub login for a short-lived JWT here
  (POST /auth/token; HS256, EVAL_JWT_SECRET, 15 minutes). Roles come from config:
  EVAL_ADMINS / EVAL_REVIEWERS / EVAL_RUNNERS (comma-separated GitHub logins); any other
  signed-in user is a viewer. The browser keeps only Auth.js's httpOnly, Secure, SameSite=Lax
  session cookie; the JWT stays on the server side.
- Machines (CLI, GitHub Actions) use API keys "ek_<id>_<secret>": stored as sha256(salt+secret)
  with a per-key salt, a name, a role, revocable.
Both are sent as "Authorization: Bearer <token>". Every state-changing endpoint checks the
role server-side; reviewed_by comes from the authenticated identity, never the request body."""

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

import jwt
from fastapi import Header, HTTPException, Request
from sqlalchemy import Engine
from sqlmodel import Session, select

from evalcore.db import ApiKey, AuditEvent

ROLES = ("viewer", "reviewer", "runner", "admin")
PERMISSIONS = {
    "read": {"viewer", "reviewer", "runner", "admin"},
    "review": {"reviewer", "admin"},
    "run": {"runner", "admin"},
    "admin": {"admin"},
}
TOKEN_TTL_S = 15 * 60
ISSUER, AUDIENCE = "evalcore", "evalcore-web"
KEY_PREFIX = "ek_"
log = logging.getLogger("evalcore.auth")


@dataclass(frozen=True)
class Principal:
    subject: str  # "github:<login>", "key:<name>", "anonymous", "cli:<user>"
    kind: str  # user | key | anonymous | cli
    roles: frozenset[str] = field(default_factory=frozenset)
    key_id: str | None = None

    def can(self, permission: str) -> bool:
        return bool(self.roles & PERMISSIONS[permission])


ANONYMOUS = Principal("anonymous", "anonymous", frozenset({"viewer"}))


# --------------------------------------------------------------------------- config
def _logins(var: str) -> set[str]:
    return {x.strip().lower() for x in os.environ.get(var, "").split(",") if x.strip()}


def roles_for_login(login: str) -> frozenset[str]:
    login = login.lower()
    roles = {"viewer"}
    if login in _logins("EVAL_ADMINS"):
        roles |= {"admin", "reviewer", "runner"}
    if login in _logins("EVAL_REVIEWERS"):
        roles.add("reviewer")
    if login in _logins("EVAL_RUNNERS"):
        roles.add("runner")
    return frozenset(roles)


def public_read() -> bool:
    return os.environ.get("EVAL_PUBLIC_READ", "1").lower() in ("1", "true", "yes", "on")


_DEV_SECRET = secrets.token_urlsafe(48)  # dev only: tokens die with the process


def jwt_secret() -> str:
    s = os.environ.get("EVAL_JWT_SECRET") or _DEV_SECRET
    if len(s) < 32:
        raise RuntimeError("EVAL_JWT_SECRET must be at least 32 characters")
    return s


# --------------------------------------------------------------------------- JWT
def issue_token(login: str, *, now: float | None = None) -> tuple[str, frozenset[str]]:
    now = time.time() if now is None else now
    roles = roles_for_login(login)
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": f"github:{login.lower()}",
        "roles": sorted(roles),
        "iat": int(now),
        "nbf": int(now),
        "exp": int(now) + TOKEN_TTL_S,
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(claims, jwt_secret(), algorithm="HS256"), roles


def verify_token(token: str) -> Principal:
    try:
        c = jwt.decode(
            token,
            jwt_secret(),
            algorithms=["HS256"],  # pinned: no "none", no algorithm confusion
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(401, "token expired", headers={"WWW-Authenticate": "Bearer"}) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "invalid token", headers={"WWW-Authenticate": "Bearer"}) from exc
    roles = frozenset(r for r in c.get("roles", []) if r in ROLES)
    return Principal(str(c["sub"]), "user", roles)


# --------------------------------------------------------------------------- API keys
def _hash(salt: str, secret: str) -> str:
    return hashlib.sha256(bytes.fromhex(salt) + secret.encode()).hexdigest()


def create_key(engine: Engine, *, name: str, role: str, created_by: str) -> tuple[str, ApiKey]:
    """Returns (the key, shown ONCE, and the stored record without it)."""
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    kid, secret, salt = secrets.token_hex(6), secrets.token_urlsafe(32), secrets.token_hex(16)
    rec = ApiKey(
        id=kid,
        name=name,
        role=role,
        salt=salt,
        hash=_hash(salt, secret),
        created_by=created_by,
        created_at=datetime.now(UTC),
    )
    with Session(engine, expire_on_commit=False) as s:
        s.add(rec)
        s.commit()
    return f"{KEY_PREFIX}{kid}_{secret}", rec


def revoke_key(engine: Engine, kid: str) -> bool:
    with Session(engine) as s:
        rec = s.get(ApiKey, kid)
        if rec is None or rec.revoked_at is not None:
            return False
        rec.revoked_at = datetime.now(UTC)
        s.add(rec)
        s.commit()
        return True


def list_keys(engine: Engine) -> list[dict]:
    with Session(engine) as s:
        rows = s.exec(select(ApiKey).order_by(ApiKey.created_at.desc())).all()
        return [r.model_dump(mode="json", exclude={"salt", "hash"}) for r in rows]


def verify_key(engine: Engine, token: str) -> Principal:
    bad = HTTPException(401, "invalid or revoked API key", headers={"WWW-Authenticate": "Bearer"})
    body = token[len(KEY_PREFIX) :]
    kid, _, secret = body.partition("_")
    if not kid or not secret:
        raise bad
    with Session(engine) as s:
        rec = s.get(ApiKey, kid)
        if rec is None:
            _hash("00" * 16, secret)  # same work either way
            raise bad
        if not hmac.compare_digest(_hash(rec.salt, secret), rec.hash) or rec.revoked_at is not None:
            raise bad
        rec.last_used_at = datetime.now(UTC)
        s.add(rec)
        s.commit()
        roles = frozenset(
            {rec.role} | ({"reviewer", "runner", "viewer"} if rec.role == "admin" else {"viewer"})
        )
        return Principal(f"key:{rec.name}", "key", roles, key_id=rec.id)


# --------------------------------------------------------------------------- audit
def audit(
    engine: Engine,
    principal: Principal,
    action: str,
    target: str,
    *,
    outcome: str = "ok",
    ip: str | None = None,
    detail: dict | None = None,
) -> None:
    """One row per security-relevant action. Never holds secrets or case content."""
    with Session(engine) as s:
        s.add(
            AuditEvent(
                at=datetime.now(UTC),
                actor=principal.subject,
                actor_kind=principal.kind,
                action=action,
                target=target[:300],
                outcome=outcome,
                ip=ip,
                detail_json=json.dumps(detail or {}, sort_keys=True)[:2000],
            )
        )
        s.commit()
    log.info("audit %s %s %s by %s", action, target[:120], outcome, principal.subject)


def list_audit(engine: Engine, limit: int = 200) -> list[dict]:
    with Session(engine) as s:
        rows = s.exec(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)).all()
        return [r.model_dump(mode="json") for r in rows]


def client_ip(request: Request) -> str:
    if os.environ.get("TRUST_PROXY") == "1" and (xff := request.headers.get("x-forwarded-for")):
        return xff.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


# --------------------------------------------------------------------------- dependencies
def principal_from(engine: Engine, authorization: str | None) -> Principal | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            401, "expected 'Authorization: Bearer <token>'", headers={"WWW-Authenticate": "Bearer"}
        )
    token = token.strip()
    return verify_key(engine, token) if token.startswith(KEY_PREFIX) else verify_token(token)


def require(engine: Engine, permission: str, *, allow_anonymous: bool = True):
    """FastAPI dependency: the caller's Principal, or 401 (not authenticated) / 403 (role)."""

    def dep(request: Request, authorization: str | None = Header(default=None)) -> Principal:
        p = principal_from(engine, authorization)
        if p is None:
            if permission == "read" and allow_anonymous and public_read():
                return ANONYMOUS
            raise HTTPException(
                401, "authentication required", headers={"WWW-Authenticate": "Bearer"}
            )
        if not p.can(permission):
            audit(
                engine,
                p,
                f"denied:{permission}",
                request.url.path,
                outcome="denied",
                ip=client_ip(request),
            )
            raise HTTPException(403, f"role does not allow '{permission}'")
        return p

    return dep


def verify_bff(secret_header: str | None) -> None:
    expected = os.environ.get("EVAL_BFF_SECRET")
    if (
        not expected
        or not secret_header
        or not hmac.compare_digest(secret_header.encode(), expected.encode())
    ):
        raise HTTPException(401, "unknown client")
