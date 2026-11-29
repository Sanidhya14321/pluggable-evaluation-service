"""Echo target. /ok → 200, /slow → 200 after SLOW_MS, /fail → 500.

ECHO_FAULT=1 simulates a degraded deploy: /ok answers 503. Use it for the not-certified run."""

import asyncio
import os

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

from common.security import configure_logging, harden

app = FastAPI(title="echo-target")
VERSION = os.environ.get("ECHO_VERSION", "1.0.0")


def _faulty() -> bool:
    mode = os.environ.get("ECHO_MODE")
    if mode is not None:
        return mode == "fail"
    return os.environ.get("ECHO_FAULT", "") not in ("", "0", "false")


@app.get("/health")
def health() -> dict:
    return {"ok": True, "version": VERSION, "fault": _faulty()}


@app.get("/ok", response_class=PlainTextResponse)
def ok():
    if _faulty():
        status = 500 if os.environ.get("ECHO_MODE") else 503
        return PlainTextResponse("degraded", status_code=status)
    return "ok"


@app.get("/slow", response_class=PlainTextResponse)
async def slow():
    await asyncio.sleep(int(os.environ.get("SLOW_MS", "300")) / 1000)
    return "slow ok"


@app.get("/fail", response_class=PlainTextResponse)
def fail():
    return PlainTextResponse("fail: simulated server error", status_code=500)


configure_logging("echo_target")
harden(app, service="echo_target")
