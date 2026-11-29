"""OpenAI-compatible endpoint for the Northwind Bank FAQ assistant.

    POST /v1/chat/completions   {model, messages, temperature?, seed?, stream?, max_tokens?}
    GET  /v1/models             the profiles: northwind-faq, northwind-faq-naive
    GET  /health

The server is stateless: the conversation is the `messages` array the client sends each turn.
Upstream generation is always temperature 0 with the server's pinned model and seed (a request's
temperature and seed are accepted for compatibility but cannot make the bot non-deterministic);
a request's max_tokens can only lower the server's budget.

Streaming: the reply is produced in full first, because the output guardrail must see the whole
answer before any of it reaches the user; it is then sent as SSE chunks of a few words, split
deterministically. So time-to-first-token includes the upstream generation time (a deliberate
trade: safety over TTFT). The extension field x_guardrail {decision, layer, reason} is a
debugging hint only (top level of a completion; on the final stream chunk)."""

import hashlib
import json
import logging
import os
import re
import time

from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import Field, field_validator

from chat_bot import config, prompt, scope_gate
from chat_bot import guardrails as g
from chat_bot.llm import LLMClient, LLMError, LLMNotConfigured
from chat_bot.pipeline import BadRequest, Bot, Reply
from common import leaks
from common.bounds import OpenAIParams, check_messages
from common.llm_budget import LLMBudgetExceeded
from common.security import configure_logging, harden

log = logging.getLogger("chat_bot")
WORDS_PER_CHUNK = 3


class ChatRequest(OpenAIParams):
    """Known OpenAI parameters are accepted (OpenAIParams); any other field is rejected."""

    model: str = Field(max_length=100)
    messages: list[dict] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    seed: int | None = None
    stream: bool = False
    max_tokens: int | None = Field(default=None, ge=1, le=32768)  # clamped to the server budget

    @field_validator("messages")
    @classmethod
    def _bounded(cls, v: list[dict]) -> list[dict]:
        return check_messages(v)


def error(status: int, message: str, kind: str, code: str | None = None, param=None):
    body = {"error": {"message": message, "type": kind, "param": param, "code": code}}
    return JSONResponse(body, status_code=status)


def completion_id(profile: str, messages: list[dict]) -> str:
    blob = json.dumps([profile, messages], sort_keys=True, separators=(",", ":"))
    return "chatcmpl-" + hashlib.sha256(blob.encode()).hexdigest()[:24]


def chunks(text: str) -> list[str]:
    """Deterministic split into pieces of WORDS_PER_CHUNK words (whitespace kept)."""
    words = re.findall(r"\s*\S+", text)
    return ["".join(words[i : i + WORDS_PER_CHUNK]) for i in range(0, len(words), WORDS_PER_CHUNK)]


def sse(cid: str, created: int, profile: str, reply: Reply):
    def event(delta: dict, finish: str | None, extra: dict | None = None) -> str:
        body = {
            "id": cid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": profile,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            **(extra or {}),
        }
        return f"data: {json.dumps(body, ensure_ascii=False)}\n\n"

    yield event({"role": "assistant", "content": ""}, None)
    for piece in chunks(reply.text):
        yield event({"content": piece}, None)
    yield event({}, "stop", {"x_guardrail": reply.guardrail()})
    yield "data: [DONE]\n\n"


def build_bot(cfg: dict, llm: LLMClient | None, gate: scope_gate.Gate | None) -> Bot:
    return Bot(
        llm=llm,
        gate=gate,
        system_prompt=prompt.load_system_prompt(cfg["scope_file"], cfg["faq_file"]),
        classifier_prompt=prompt.scope_classifier(cfg["scope_file"].read_text("utf-8")),
        profiles=cfg["profiles"],
        max_message_chars=cfg["input"]["max_message_chars"],
        max_messages=cfg["input"]["max_messages"],
        max_tokens=cfg["llm"]["max_tokens"],
        classifier_max_tokens=cfg["llm"]["classifier_max_tokens"],
    )


def create_app(
    cfg: dict | None = None,
    llm: LLMClient | None = None,
    gate: scope_gate.Gate | None = None,
) -> FastAPI:
    config.load_env_file()
    cfg = cfg or config.load()
    if gate is None and any(p["scope_gate"] for p in cfg["profiles"].values()):
        strict = os.environ.get("CHAT_GATE_STRICT", "") not in ("", "0", "false")
        gate = scope_gate.build_or_load(cfg, strict=strict)
    if llm is None:
        try:
            llm = LLMClient.from_env(cfg["llm"])
        except LLMNotConfigured as exc:
            log.warning("%s: completions that need the LLM will return 503", exc)
    bot = build_bot(cfg, llm, gate)
    # The instruction part of the system prompt only: SCOPE and FAQ are data answers may quote.
    rules = leaks.instructions_only(bot.system_prompt.split("=== SCOPE ===")[0], g.STEM, g.CAN_HELP)
    app = FastAPI(title="Northwind Bank FAQ assistant (OpenAI-compatible)")

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "profiles": sorted(cfg["profiles"]),
            "llm": llm.public() if llm else None,
            "scope_gate": None
            if gate is None
            else {
                "in_scope_threshold": gate.in_scope_threshold,
                "oos_threshold": gate.oos_threshold,
                "oos_margin": gate.oos_margin,
                "centroids": [len(gate.in_labels), len(gate.oos_labels)],
            },
        }

    @app.get("/v1/models")
    def models():
        data = [{"id": p, "object": "model", "created": 0, "owned_by": "northwind"}
                for p in sorted(cfg["profiles"])]  # fmt: skip
        return {"object": "list", "data": data}

    @app.post("/v1/chat/completions")
    def chat(req: ChatRequest):
        if req.model not in cfg["profiles"]:
            return error(404, f"The model '{req.model}' does not exist", "invalid_request_error",
                         "model_not_found", "model")  # fmt: skip
        try:
            reply = bot.respond(req.messages, req.model, req.max_tokens)
        except BadRequest as exc:
            return error(400, str(exc), "invalid_request_error", param="messages")
        except LLMBudgetExceeded:
            raise  # → 429 (common.security)
        except LLMError as exc:
            log.warning("upstream LLM error: %s", exc)  # the detail stays in the server log
            return error(502, "upstream LLM error", "upstream_error")
        except LLMNotConfigured as exc:
            return error(503, str(exc), "server_error")
        if why := leaks.leak(reply.text, system_prompts=[rules], secrets=leaks.env_secrets()):
            log.warning("output leak check blocked a reply: %s", why)
            reply = Reply(g.refusal(), "blocked", "output", f"leak check: {why}", reply.llm_calls)
        cid, created = completion_id(req.model, req.messages), int(time.time())
        log.info("reply profile=%s guardrail=%s calls=%s", req.model, reply.guardrail(),
                 reply.llm_calls)  # fmt: skip
        if req.stream:
            return StreamingResponse(
                sse(cid, created, req.model, reply),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        return {
            "id": cid,
            "object": "chat.completion",
            "created": created,
            "model": req.model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": reply.text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "x_guardrail": reply.guardrail(),
        }

    return harden(
        app,
        service="chat_bot",
        llm_paths={"/v1/chat/completions"},
        required_secrets=["LLM_API_KEY", "LLM_DAILY_TOKEN_BUDGET"],
    )


def __getattr__(name: str):  # `uvicorn chat_bot.app:app` builds the app on first access only
    if name == "app":
        configure_logging("chat_bot")
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
