"""Northwind Assistant behind an OpenAI-compatible endpoint (so the chat plugin can evaluate it
unchanged).

    POST /v1/chat/completions   {model, messages, stream?, ...}   header X-Session-Id (optional)
                                → header X-Trace-Id, body field x_trace_id
    GET  /v1/models             northwind-assistant
    GET  /traces/{id}           route, tool calls (inputs, outputs, latency, error), composer
    GET  /health

Streaming is buffered, like chat_bot: the answer is composed in full (tool calls, citation
check), then sent as deterministic SSE chunks ending in data: [DONE]."""

import hashlib
import json
import logging
import re
import time

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from assistant import config
from assistant.llm import LLMClient, LLMNotConfigured
from assistant.pipeline import Assistant, BadRequest
from assistant.router import Router
from assistant.tools import Tools
from assistant.trace import TraceStore

log = logging.getLogger("assistant")
MODEL = "northwind-assistant"
WORDS_PER_CHUNK = 3


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    model: str
    messages: list[dict] = Field(min_length=1)
    stream: bool = False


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


def build(cfg: dict, llm: LLMClient | None, tools: Tools | None, traces: TraceStore | None):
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
    return Assistant(
        tools=tools,
        router=Router(cfg["router"], router_llm),
        traces=traces or TraceStore(cfg["trace_url"]),
        composer=llm.scoped("composer", cfg["llm"]["max_tokens"]) if llm else None,
        max_chars=cfg["input"]["max_message_chars"],
        max_messages=cfg["input"]["max_messages"],
    )


def create_app(
    cfg: dict | None = None,
    llm: LLMClient | None = None,
    tools: Tools | None = None,
    traces: TraceStore | None = None,
) -> FastAPI:
    config.load_env_file()
    cfg = cfg or config.load()
    if llm is None:
        try:
            llm = LLMClient.from_env(cfg["llm"])
        except LLMNotConfigured as exc:
            log.warning("%s: ambiguous turns are refused, policy answers pass through", exc)
    bot = build(cfg, llm, tools, traces)
    app = FastAPI(title="Northwind Assistant (OpenAI-compatible)")

    @app.get("/health")
    def health():
        return {"status": "ok", "llm": llm.public() if llm else None, "services": cfg["services"]}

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

    @app.post("/v1/chat/completions")
    def chat(req: ChatRequest, x_session_id: str | None = Header(default=None)):
        try:
            turn = bot.turn(req.messages, session_id=x_session_id)
        except BadRequest as exc:
            body = {"error": {"message": str(exc), "type": "invalid_request_error"}}
            return JSONResponse(body, status_code=400)
        cid, created = completion_id(req.messages), int(time.time())
        headers = {"X-Trace-Id": turn.trace_id}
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
        }
        return JSONResponse(body, headers=headers)

    return app


app = create_app()
