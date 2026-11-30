"""Service hardening shared by evalcore and every app (docs/SECURITY.md, Part 6 step 4).

    from common.security import harden
    harden(app, service="rag_bot", llm_paths={"/ask"}, required_secrets=["LLM_API_KEY"])

One pure-ASGI middleware (streaming-safe) plus exception handlers:
- request id: X-Request-ID (accepted if well-formed, else generated) on every response and log;
- structured JSON logs with redaction (Authorization, keys, tokens, emails, phones, card
  numbers, sensitive ML attributes); request bodies are never logged;
- body size limit (Content-Length and streamed), 413;
- security headers (CSP default-src 'none' for API responses, HSTS in prod, nosniff,
  Referrer-Policy, frame-ancestors 'none', Permissions-Policy);
- CORS from CORS_ORIGINS (no wildcard with credentials; never '*' in prod);
- rate limits per client IP and per credential, stricter on LLM-backed paths, 429 + Retry-After;
- internal service key: when SERVICE_KEY is set (required in prod), every non-public path needs
  X-Service-Key; compared in constant time;
- generic error bodies {error, request_id}; details only in the server log; the LLM budget
  maps to 429; docs/openapi removed in prod (evalcore re-adds them behind auth);
- startup fails in prod when a required secret is missing (names only, never values)."""

import hashlib
import hmac
import json
import logging
import os
import re
import sys
import time
import traceback
import uuid
from collections import defaultdict, deque
from collections.abc import Iterable
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from common.llm_budget import LLMBudgetExceeded
from common.ssrf import is_prod

REQUEST_ID: ContextVar[str] = ContextVar("request_id", default="-")
_RID = re.compile(r"^[A-Za-z0-9_.-]{8,64}$")
DOCS_PATHS = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}


# --------------------------------------------------------------------------- logging
_REDACTIONS = [
    (
        re.compile(
            r"(authorization|x-service-key|x-api-key|x-bff-secret|cookie)(\"?\s*[:=]\s*\"?)"
            r"(?:(?:bearer|basic)\s+)?[^\s\",}]+",
            re.I,
        ),
        r"\1\2[redacted]",
    ),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+", re.I), "Bearer [redacted]"),
    (
        re.compile(
            r"\b(sk-[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{20,}|ek_[A-Za-z0-9]+_[A-Za-z0-9_-]+|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"
        ),
        "[key]",
    ),
    (
        re.compile(r"((?:api[_-]?key|secret|password|token)\"?\s*[:=]\s*\"?)[^\s\",}&]+", re.I),
        r"\1[redacted]",
    ),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "[email]"),
    (re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), "[card]"),
    (re.compile(r"(?<!\d)(?:\+?\d{1,3}[ -]?)?(?:\d[ -]?){9}\d(?!\d)"), "[phone]"),
    (re.compile(r"(\"?(?:sex|race)\"?\s*[:=]\s*\"?)[^\",}\s]+", re.I), r"\1[sensitive]"),
]


def redact(text: str) -> str:
    for pat, repl in _REDACTIONS:
        text = pat.sub(repl, text)
    return text


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + "Z",
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "request_id": REQUEST_ID.get(),
            "msg": redact(record.getMessage()),
        }
        for k in ("method", "path", "status", "duration_ms", "client", "event"):
            if hasattr(record, k):
                out[k] = getattr(record, k)
        if record.exc_info:
            out["exc"] = redact("".join(traceback.format_exception(*record.exc_info))[-4000:])
        return json.dumps(out, ensure_ascii=False)


def configure_logging(service: str, level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = name != "uvicorn.access"  # our middleware writes the access line


log = logging.getLogger("security")


# --------------------------------------------------------------------------- secrets
class MissingSecret(RuntimeError):
    pass


def check_secrets(names: Iterable[str], *, prod: bool | None = None) -> None:
    """Fail at startup in prod when a required secret is unset (names only, never values)."""
    if not (is_prod() if prod is None else prod):
        return
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise MissingSecret(f"required secret(s) not set: {', '.join(missing)}")


# --------------------------------------------------------------------------- rate limits
class RateLimiter:
    """Sliding one-minute window per key, in memory (per process)."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.hits: dict[str, deque] = defaultdict(deque)

    MAX_KEYS = 50_000

    def _prune(self, now: float) -> None:
        """Drop idle keys; if still over the cap, drop the oldest (memory stays bounded)."""
        for k in [k for k, q in self.hits.items() if not q or q[-1] <= now - 60]:
            del self.hits[k]
        while len(self.hits) >= self.MAX_KEYS:
            self.hits.pop(next(iter(self.hits)))

    def allow(self, key: str, per_minute: int) -> tuple[bool, int]:
        now = self.clock()
        if key not in self.hits and len(self.hits) >= self.MAX_KEYS:
            self._prune(now)
        q = self.hits[key]
        while q and q[0] <= now - 60:
            q.popleft()
        if len(q) >= per_minute:
            return False, max(1, int(60 - (now - q[0])) + 1)
        q.append(now)
        return True, 0


def _client_ip(scope) -> str:
    if os.environ.get("TRUST_PROXY") == "1":  # behind Render/Vercel: the proxy APPENDS the peer
        for k, v in scope.get("headers", []):
            if k == b"x-forwarded-for":
                return v.decode("latin-1").split(",")[-1].strip()
    client = scope.get("client")
    return client[0] if client else "unknown"


def _credential(headers: dict[bytes, bytes]) -> str | None:
    raw = headers.get(b"authorization") or headers.get(b"x-api-key")
    return hashlib.sha256(raw).hexdigest()[:16] if raw else None


def security_headers(prod: bool) -> list[tuple[bytes, bytes]]:
    h = [
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"x-frame-options", b"DENY"),
        (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
        (b"cross-origin-opener-policy", b"same-origin"),
        (b"cross-origin-resource-policy", b"same-origin"),
        (b"cross-origin-embedder-policy", b"require-corp"),
    ]
    if prod:
        h.append((b"strict-transport-security", b"max-age=63072000; includeSubDomains"))
    return h


# API responses carry no active content: nothing may load. HTML pages served by a service
# (Jinja reports, the assistant playground) get a self-only policy without inline script.
API_CSP = b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
HTML_CSP = (
    b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    b"img-src 'self' data:; "
    b"connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
    b"object-src 'none'"
)


class Guard:
    """Request id, access log, body limit, rate limits, service key and security headers."""

    def __init__(
        self,
        app,
        *,
        service: str,
        public_paths: set[str],
        llm_paths: set[str],
        body_limit: int,
        per_minute: int,
        llm_per_minute: int,
        prod: bool,
        service_key: str | None = None,
        html_inline_script_paths: set[str] = frozenset(),
    ):
        self.app, self.service = app, service
        self.public, self.llm = public_paths, llm_paths
        self.body_limit, self.per_minute, self.llm_per_minute = (
            body_limit,
            per_minute,
            llm_per_minute,
        )
        self.prod = prod
        self.service_key = service_key
        self.internal_per_minute = int(os.environ.get("RATE_LIMIT_INTERNAL_PER_MIN", "1200"))
        self.bff_secret = (os.environ.get("EVAL_BFF_SECRET") or "").encode() or None
        self.limiter = RateLimiter()
        self.access = logging.getLogger(f"{service}.access")
        self.inline = html_inline_script_paths

    def _end_user_ip(self, scope, headers: dict[bytes, bytes]) -> str:
        """The frontend's backend calls from one egress IP for every user; when it proves
        itself (X-BFF-Secret) its X-Client-IP is the end user's, so limits stay per user."""
        sent = headers.get(b"x-bff-secret")
        client = headers.get(b"x-client-ip", b"").decode("latin-1").strip()
        if self.bff_secret and sent and hmac.compare_digest(sent, self.bff_secret) and client:
            return client[:64]
        return _client_ip(scope)

    async def _reply(self, send, status: int, body: dict, extra: list | None = None) -> None:
        payload = json.dumps({**body, "request_id": REQUEST_ID.get()}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode()),
        ]
        await send(
            {"type": "http.response.start", "status": status, "headers": headers + (extra or [])}
        )
        await send({"type": "http.response.body", "body": payload})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        incoming = headers.get(b"x-request-id", b"").decode("latin-1")
        rid = incoming if _RID.fullmatch(incoming) else uuid.uuid4().hex
        token = REQUEST_ID.set(rid)
        path, method = scope.get("path", ""), scope.get("method", "")
        started, status_box = time.perf_counter(), {"status": 500}

        async def send_wrapped(msg):
            if msg["type"] == "http.response.start":
                status_box["status"] = msg["status"]
                hs = [
                    h
                    for h in msg.get("headers", [])
                    if h[0].lower() not in (b"server", b"x-powered-by")
                ]
                ctype = next((v for k, v in hs if k.lower() == b"content-type"), b"")
                csp = HTML_CSP if ctype.startswith(b"text/html") else API_CSP
                if ctype.startswith(b"text/html") and path in self.inline:
                    csp = csp.replace(b"script-src 'self'", b"script-src 'self' 'unsafe-inline'")
                hs += [(b"x-request-id", rid.encode())] + security_headers(self.prod)
                if not any(k.lower() == b"content-security-policy" for k, _ in hs):
                    hs.append((b"content-security-policy", csp))
                msg = {**msg, "headers": hs}
            await send(msg)

        try:
            if method != "OPTIONS" and path not in self.public:
                is_llm = method == "POST" and any(path == p or path.endswith(p) for p in self.llm)
                if self.service_key is not None:
                    got = headers.get(b"x-service-key", b"")
                    if not hmac.compare_digest(got, self.service_key.encode()):
                        return await self._reply(
                            send_wrapped, 401, {"error": "service key required"}
                        )
                    # internal callers (evalcore, the assistant, the BFF): one generous budget
                    keys, limit = ["svc"], self.internal_per_minute
                else:
                    limit = self.llm_per_minute if is_llm else self.per_minute
                    ip = self._end_user_ip(scope, headers)
                    keys = [k for k in (f"ip:{ip}", _credential(headers)) if k]
                for key in keys:
                    ok, retry = self.limiter.allow(f"{key}:{is_llm}", limit)
                    if not ok:
                        return await self._reply(
                            send_wrapped,
                            429,
                            {"error": "rate limit exceeded"},
                            [(b"retry-after", str(retry).encode())],
                        )
            declared = headers.get(b"content-length")
            if declared is not None and (not declared.isdigit() or int(declared) > self.body_limit):
                return await self._reply(send_wrapped, 413, {"error": "request body too large"})
            # Read the body first, bounded (a chunked body has no Content-Length), then replay
            # it: an over-limit body is refused before the app sees a byte of it.
            body, more = [], True
            while more:
                msg = await receive()
                if msg["type"] != "http.request":
                    break
                body.append(msg.get("body", b""))
                more = msg.get("more_body", False)
                if sum(map(len, body)) > self.body_limit:
                    return await self._reply(send_wrapped, 413, {"error": "request body too large"})
            replay = [{"type": "http.request", "body": b"".join(body), "more_body": False}]

            async def receive_replayed():
                return replay.pop() if replay else await receive()

            started_box = {"started": False}

            async def send_tracked(msg):
                started_box["started"] |= msg["type"] == "http.response.start"
                await send_wrapped(msg)

            try:
                await self.app(scope, receive_replayed, send_tracked)
            except Exception as exc:  # generic body + request id; details only in the log
                log.error("unhandled %s on %s", type(exc).__name__, path, exc_info=exc)
                if not started_box["started"]:
                    await self._reply(send_wrapped, 500, {"error": "internal error"})
        finally:
            self.access.info(
                "%s %s %s",
                method,
                path,
                status_box["status"],
                extra={
                    "method": method,
                    "path": path,
                    "status": status_box["status"],
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "client": _client_ip(scope),
                    "event": "access",
                },
            )
            REQUEST_ID.reset(token)


# --------------------------------------------------------------------------- errors
def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "request_id": REQUEST_ID.get()}, status_code=status)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code >= 500:
            log.error("HTTP %s: %s", exc.status_code, exc.detail)
            return _error(exc.status_code, "upstream or internal error")
        detail = exc.detail if isinstance(exc.detail, str) else "request failed"
        resp = JSONResponse(
            {"detail": detail, "request_id": REQUEST_ID.get()}, status_code=exc.status_code
        )
        for k, v in (exc.headers or {}).items():
            resp.headers[k] = v
        return resp

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        errors = [
            {"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return JSONResponse({"detail": errors, "request_id": REQUEST_ID.get()}, status_code=422)

    @app.exception_handler(LLMBudgetExceeded)
    async def budget(request: Request, exc: LLMBudgetExceeded):
        return JSONResponse(
            {"error": str(exc), "request_id": REQUEST_ID.get()},
            status_code=429,
            headers={"Retry-After": "3600"},
        )

    @app.exception_handler(Exception)
    async def crash(request: Request, exc: Exception):
        log.error("unhandled %s on %s", type(exc).__name__, request.url.path, exc_info=exc)
        return _error(500, "internal error")


# --------------------------------------------------------------------------- entry point
def _cors_origins(prod: bool) -> list[str]:
    raw = os.environ.get(
        "CORS_ORIGINS", "" if prod else "http://localhost:3000,http://127.0.0.1:3000"
    )
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    if "*" in origins:
        raise ValueError("CORS_ORIGINS may not contain '*' (credentials are allowed)")
    return origins


def harden(
    app: FastAPI,
    *,
    service: str,
    llm_paths: Iterable[str] = (),
    public_paths: Iterable[str] = ("/health",),
    required_secrets: Iterable[str] = (),
    body_limit: int = 256_000,
    per_minute: int | None = None,
    llm_per_minute: int | None = None,
    keep_docs: bool = False,
    html_inline_script_paths: Iterable[str] = (),
    require_service_key: bool = True,
) -> FastAPI:
    """Apply every control above to `app`. Call once, after the routes are registered."""
    prod = is_prod()
    required = list(required_secrets) + (["SERVICE_KEY"] if require_service_key else [])
    check_secrets(required, prod=prod)
    app.debug = False
    if prod and not keep_docs:
        app.router.routes = [
            r for r in app.router.routes if getattr(r, "path", None) not in DOCS_PATHS
        ]
        app.openapi_url = app.docs_url = app.redoc_url = None
    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(prod),
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Session-Id"],
        expose_headers=["X-Request-ID", "X-Trace-Id", "X-Session-Id"],
        max_age=600,
    )
    app.add_middleware(
        Guard,
        service=service,
        public_paths=set(public_paths),
        llm_paths=set(llm_paths),
        body_limit=body_limit,
        per_minute=per_minute
        or int(os.environ.get("RATE_LIMIT_PER_MIN", "120" if prod else "600")),
        llm_per_minute=llm_per_minute
        or int(os.environ.get("RATE_LIMIT_LLM_PER_MIN", "20" if prod else "120")),
        prod=prod,
        service_key=(os.environ.get("SERVICE_KEY") or None) if require_service_key else None,
        html_inline_script_paths=set(html_inline_script_paths),
    )
    return app
