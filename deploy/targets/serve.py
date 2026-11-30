"""Container entry point shared by the target services."""

import hashlib
import json
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from uvicorn.importer import import_from_string


def create_app() -> FastAPI:
    target = import_from_string(os.environ["TARGET_APP"])
    app = target() if os.getenv("TARGET_FACTORY") == "1" else target
    production = os.getenv("TARGET_PRODUCTION") == "1"

    config = Path("config.yaml")
    public_env = (
        "ECHO_MODE",
        "LLM_MODEL",
        "LLM_BASE_URL",
        "LLM_MIN_INTERVAL_S",
        "LLM_REASONING_EFFORT",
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

    @app.middleware("http")
    async def build_metadata(request: Request, call_next):
        if request.url.path != "/health" or request.method != "GET":
            return await call_next(request)
        if request.url.query and production:
            return JSONResponse({"detail": "Health takes no parameters"}, status_code=400)
        response = await call_next(request)
        if response.status_code != 200:
            return response
        body = b"".join([part async for part in response.body_iterator])
        headers = dict(response.headers)
        headers.pop("content-length", None)
        return JSONResponse({**json.loads(body), **version}, headers=headers)

    return app
