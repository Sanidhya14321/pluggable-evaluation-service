"""Northwind Assistant behind an OpenAI-compatible endpoint (so the chat plugin can evaluate it
unchanged).

    POST /v1/chat/completions   {model, messages, stream?, ...}   header X-Session-Id (optional)
                                → header X-Trace-Id, body field x_trace_id
    GET  /v1/models             northwind-assistant
    GET  /traces/{id}           route, tool calls (inputs, outputs, latency, error), composer
    GET  /sessions/{id}         full session state (turns, summary, slots, tool results)
    DELETE /sessions/{id}       wipe it
    GET  /ui/playground          chat + per-turn route / tool calls / citations / estimate
    GET  /health

Without X-Session-Id the session is addressed by the conversation itself (session.py); the
id is returned in the X-Session-Id response header either way.

Streaming is buffered, like chat_bot: the answer is composed in full (tool calls, citation
check), then sent as deterministic SSE chunks ending in data: [DONE]."""

import hashlib
import json
import logging
import re
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import Field, field_validator

from assistant import config, guard
from assistant.compose import COMPOSER_SYSTEM
from assistant.llm import LLMClient, LLMNotConfigured
from assistant.memory import SUMMARY_SYSTEM
from assistant.pipeline import Assistant, BadRequest
from assistant.router import ROUTER_SYSTEM, Router
from assistant.session import SessionStore
from assistant.slots import EXTRACT_SYSTEM
from assistant.tools import Tools
from assistant.trace import TraceStore, make_engine
from common import leaks
from common.bounds import OpenAIParams, check_messages
from common.security import configure_logging, harden
from common.ssrf import is_prod

# The assistant's own instructions: an answer must never repeat them (OWASP LLM07).
PROMPTS = [
    leaks.instructions_only(p, guard.REFUSAL, guard.INJECTION_REPLY, guard.CAN_DO)
    for p in (ROUTER_SYSTEM, COMPOSER_SYSTEM, SUMMARY_SYSTEM, EXTRACT_SYSTEM)
]
log = logging.getLogger("assistant")
MODEL = "northwind-assistant"
WORDS_PER_CHUNK = 3


class ChatRequest(OpenAIParams):
    """Known OpenAI parameters are accepted (OpenAIParams); any other field is rejected."""

    model: str = Field(max_length=100)
    messages: list[dict] = Field(min_length=1)
    stream: bool = False
    temperature: float | None = Field(default=None, ge=0, le=2)
    seed: int | None = None
    max_tokens: int | None = Field(default=None, ge=1, le=32768)

    @field_validator("messages")
    @classmethod
    def _bounded(cls, v: list[dict]) -> list[dict]:
        return check_messages(v)


def chunks(text: str) -> list[str]:
    words = re.findall(r"\s*\S+", text)
    return ["".join(words[i : i + WORDS_PER_CHUNK]) for i in range(0, len(words), WORDS_PER_CHUNK)]


def completion_id(messages: list[dict]) -> str:
    blob = json.dumps(messages, sort_keys=True, separators=(",", ":"))
    return "chatcmpl-" + hashlib.sha256(blob.encode()).hexdigest()[:24]


def sse(cid: str, created: int, text: str, trace_id: str):
    def event(delta: dict, finish: str | None, extra: dict | None = None) -> str:
        body = {
            "id": cid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": MODEL,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            **(extra or {}),
        }
        return f"data: {json.dumps(body, ensure_ascii=False)}\n\n"

    yield event({"role": "assistant", "content": ""}, None)
    for piece in chunks(text):
        yield event({"content": piece}, None)
    yield event({}, "stop", {"x_trace_id": trace_id})
    yield "data: [DONE]\n\n"


def build(
    cfg: dict,
    llm: LLMClient | None,
    tools: Tools | None,
    traces: TraceStore | None,
    sessions: SessionStore | None = None,
):
    s = cfg["services"]
    tools = tools or Tools(
        rag_url=s["rag_url"],
        chat_url=s["chat_url"],
        ml_url=s["ml_url"],
        rag_profile=s["rag_profile"],
        chat_model=s["chat_model"],
        ml_model=s["ml_model"],
        timeout_s=s["timeout_s"],
        retries=s["retries"],
    )
    router_llm = llm.scoped("router", cfg["llm"]["router_max_tokens"]) if llm else None
    traces = traces or TraceStore(engine=make_engine(cfg["trace_url"]))
    return Assistant(
        tools=tools,
        router=Router(cfg["router"], router_llm),
        traces=traces,
        sessions=sessions or SessionStore(traces.engine),
        composer=llm.scoped("composer", cfg["llm"]["max_tokens"]) if llm else None,
        helper=llm.scoped("helper", cfg["llm"]["router_max_tokens"]) if llm else None,
        questions=cfg["slots"]["questions"],
        per_turn=cfg["slots"]["per_turn"],
        max_chars=cfg["input"]["max_message_chars"],
        max_messages=cfg["input"]["max_messages"],
    )


def create_app(
    cfg: dict | None = None,
    llm: LLMClient | None = None,
    tools: Tools | None = None,
    traces: TraceStore | None = None,
    sessions: SessionStore | None = None,
) -> FastAPI:
    config.load_env_file()
    cfg = cfg or config.load()
    if llm is None:
        try:
            llm = LLMClient.from_env(cfg["llm"])
        except LLMNotConfigured as exc:
            log.warning("%s: ambiguous turns are refused, policy answers pass through", exc)
    bot = build(cfg, llm, tools, traces, sessions)
    app = FastAPI(title="Northwind Assistant (OpenAI-compatible)")

    @app.get("/health")
    def health():
        # Internal service URLs are operator config: keep them off a public route.
        services = {k: v for k, v in cfg["services"].items() if not k.endswith("_url")}
        return {"status": "ok", "llm": llm.public() if llm else None, "services": services}

    if not is_prod():  # dev only: in prod the frontend's /playground (authenticated) replaces it

        @app.get("/ui/playground", response_class=HTMLResponse)
        def playground():
            """Chat with the assistant and see, per turn, the route, tool calls, citations and
            the model estimate, linked to the trace (assistant-specific, so it lives here, not
            in evalcore's app-agnostic UI)."""
            return HTMLResponse((Path(__file__).parent / "playground.html").read_text())

    @app.get("/v1/models")
    def models():
        return {
            "object": "list",
            "data": [{"id": MODEL, "object": "model", "owned_by": "northwind"}],
        }

    @app.get("/traces/{trace_id}")
    def get_trace(trace_id: str):
        t = bot.traces.get(trace_id)
        if t is None:
            raise HTTPException(404, f"no trace {trace_id}")
        return t

    @app.get("/sessions/{session_id}")
    def get_session(session_id: str):
        s = bot.sessions.load(session_id)
        if s is None:
            raise HTTPException(404, f"no session {session_id} (unknown or expired after 24 h)")
        return {"session_id": session_id, **s}

    @app.delete("/sessions/{session_id}", status_code=204)
    def delete_session(session_id: str):
        if not bot.sessions.delete(session_id):
            raise HTTPException(404, f"no session {session_id}")

    @app.post("/v1/chat/completions")
    def chat(req: ChatRequest, x_session_id: str | None = Header(default=None)):
        try:
            turn = bot.turn(req.messages, session_id=x_session_id)
        except BadRequest as exc:
            body = {"error": {"message": str(exc), "type": "invalid_request_error"}}
            return JSONResponse(body, status_code=400)
        if why := leaks.leak(turn.text, system_prompts=PROMPTS, secrets=leaks.env_secrets()):
            log.warning("output leak check blocked a reply (trace %s): %s", turn.trace_id, why)
            turn.text = guard.REFUSAL
        cid, created = completion_id(req.messages), int(time.time())
        headers = {"X-Trace-Id": turn.trace_id, "X-Session-Id": turn.session_id}
        log.info("turn route=%s trace=%s", turn.trace["route"]["tool"], turn.trace_id)
        if req.stream:
            gen = sse(cid, created, turn.text, turn.trace_id)
            return StreamingResponse(gen, media_type="text/event-stream", headers=headers)
        msg = {"role": "assistant", "content": turn.text}
        body = {
            "id": cid,
            "object": "chat.completion",
            "created": created,
            "model": MODEL,
            "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
            "x_trace_id": turn.trace_id,
            "x_session_id": turn.session_id,
        }
        return JSONResponse(body, headers=headers)

    return harden(
        app,
        service="assistant",
        llm_paths={"/v1/chat/completions"},
        required_secrets=["LLM_API_KEY", "LLM_DAILY_TOKEN_BUDGET"],
        html_inline_script_paths={"/ui/playground"},
    )


configure_logging("assistant")
app = create_app()
