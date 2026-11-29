"""Container entry point shared by the target services."""

import hashlib
import json
import os
import secrets
import time
from collections import deque
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from uvicorn.importer import import_from_string


def create_app() -> FastAPI:
    target = import_from_string(os.environ["TARGET_APP"])
    app = target() if os.getenv("TARGET_FACTORY") == "1" else target
    production = os.getenv("TARGET_PRODUCTION") == "1"
    key = os.getenv("INTERNAL_SERVICE_KEY", "")
    if production and len(key) < 32:
        raise RuntimeError("INTERNAL_SERVICE_KEY must contain at least 32 characters")

    config = Path("config.yaml")
    public_env = (
        "ECHO_MODE",
        "LLM_MODEL",
        "LLM_BASE_URL",
        "LLM_MIN_INTERVAL_S",
        "EVAL_SEED",
        "RAG_URL",
        "CHAT_URL",
        "ML_URL",
        "CORPUS",
        "SLOW_MS",
        "TARGET_PRODUCTION",
    )
    digest = hashlib.sha256()
    if config.is_file():
        digest.update(config.read_bytes())
    digest.update(json.dumps({name: os.getenv(name) for name in public_env}).encode())
    assets = Path("/opt/assets/revision")
    version = {
        "git_sha": os.getenv("GIT_SHA", "local"),
        "artifact_revision": assets.read_text().strip() if assets.exists() else None,
        "config_hash": digest.hexdigest(),
    }

    authorized_requests = deque()

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.url.path == "/health" and request.method == "GET":
            if request.url.query and production:
                return JSONResponse({"detail": "Health takes no parameters"}, status_code=400)
            response = await call_next(request)
            if response.status_code == 200:
                body = b"".join([part async for part in response.body_iterator])
                return JSONResponse({**json.loads(body), **version})
            return response
        supplied = request.headers.get("X-Internal-Service-Key", "")
        if key and not secrets.compare_digest(supplied.encode(), key.encode()):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        if production:
            now = time.monotonic()
            while authorized_requests and now - authorized_requests[0] >= 60:
                authorized_requests.popleft()
            if len(authorized_requests) >= 120:
                return JSONResponse(
                    {"detail": "Rate limit exceeded"},
                    status_code=429,
                    headers={"Retry-After": "60"},
                )
            authorized_requests.append(now)
        return await call_next(request)

    return app
