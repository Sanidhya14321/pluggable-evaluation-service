"""Production authentication and target policy."""

import os
import secrets
import time
from collections import deque
from urllib.parse import parse_qsl, urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from evalcore.models import TargetConfig

_QUERY = {
    "profile",
    "corpus",
    "model",
    "seed",
    "temperature",
    "max_tokens",
    "timeout_s",
}
_PATHS = {"", "/", "/v1", "/v1/", "/c/synthetic", "/c/real"}
_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def origins(name: str) -> set[str]:
    return {origin.strip() for origin in os.getenv(name, "").split(",") if origin.strip()}


def production() -> bool:
    return os.getenv("EVAL_PRODUCTION") == "1"


def authorize_target(target: TargetConfig) -> TargetConfig:
    allowed = origins("TARGET_ALLOWLIST")
    if not allowed and not production():
        return target
    url = urlsplit(target.url)
    if (
        any(ord(c) < 33 or c == "\\" for c in target.url)
        or url.scheme != "https"
        or "@" in url.netloc
        or f"https://{url.netloc.lower()}" not in allowed
        or url.path not in _PATHS
        or url.fragment
        or target.headers
        or target.params
        or any(key not in _QUERY for key, _ in parse_qsl(url.query, keep_blank_values=True))
    ):
        raise ValueError("Target URL is outside the deployment policy")
    key = os.environ["INTERNAL_SERVICE_KEY"]
    return target.model_copy(update={"headers": {"X-Internal-Service-Key": key}})


def configure(app: FastAPI) -> None:
    if not production():
        return
    runner_key = os.environ["EVAL_RUNNER_API_KEY"]
    reader_key = os.environ["EVAL_READER_API_KEY"]
    require = [runner_key, reader_key, os.environ["INTERNAL_SERVICE_KEY"]]
    if len(set(require)) != 3 or any(len(key) < 32 for key in require):
        raise RuntimeError("Set three distinct production keys of at least 32 characters")
    cors = origins("CORS_ORIGINS")
    targets = origins("TARGET_ALLOWLIST")
    if (
        not cors
        or len(targets) != 6
        or any(
            urlsplit(url).scheme != "https"
            or not urlsplit(url).hostname
            or urlsplit(url).path
            or urlsplit(url).query
            or urlsplit(url).fragment
            or urlsplit(url).username
            or urlsplit(url).port is not None
            for url in cors | targets
        )
    ):
        raise RuntimeError("Expected HTTPS origins for CORS and the six target hosts")

    attempts = {"runner": deque(), "reader": deque()}
    limits = {"runner": 30, "reader": 240}

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.method == "GET" and request.url.path == "/health":
            response = await call_next(request)
        else:
            authorization = request.headers.get("Authorization", "").encode()
            role = next(
                (
                    name
                    for name, key in (("runner", runner_key), ("reader", reader_key))
                    if secrets.compare_digest(authorization, f"Bearer {key}".encode())
                ),
                None,
            )
            if not role:
                return JSONResponse({"detail": "Unauthorized"}, status_code=401, headers=_HEADERS)
            if role == "reader" and request.method != "GET":
                return JSONResponse({"detail": "Forbidden"}, status_code=403, headers=_HEADERS)
            bucket, now = attempts[role], time.monotonic()
            while bucket and now - bucket[0] >= 60:
                bucket.popleft()
            if len(bucket) >= limits[role]:
                return JSONResponse(
                    {"detail": "Rate limit exceeded"},
                    status_code=429,
                    headers={**_HEADERS, "Retry-After": "60"},
                )
            bucket.append(now)
            response = await call_next(request)
        response.headers.update(_HEADERS)
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(cors),
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
