"""rag_bot FastAPI service.

POST /ask?profile=baseline|naive {question, top_k?} → answer + citations + retrieved chunks +
which guardrail (if any) refused. GET /health, GET /config. Profiles change config only."""

import os
import time
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from rag_bot import config, guardrails
from rag_bot.index import Index, build_or_load
from rag_bot.llm import LLMClient, LLMError, LLMNotConfigured
from rag_bot.prompt import REFUSAL, build_messages
from rag_bot.retrieve import search

RefusalReason = Literal[
    "input_rejected", "no_relevant_context", "model_declined", "ungrounded_answer"
]


class AskRequest(BaseModel):
    question: str
    top_k: int | None = Field(default=None, ge=1, le=20)


class Retrieved(BaseModel):
    chunk_id: str
    doc_id: str
    doc_title: str
    section_title: str
    text: str
    dense_score: float
    fused_score: float
    rank: int
    bm25_rank: int
    dense_rank: int


class AskResponse(BaseModel):
    answer: str
    refused: bool
    refusal_reason: RefusalReason | None
    refusal_detail: str | None = None
    guardrails: dict[str, str]  # layer → ok | tripped | off | skipped
    citations: list[str]
    retrieved: list[Retrieved]
    model: str | None
    config: dict
    corpus_hash: str
    redactions: int = 0
    timings_ms: dict[str, float]


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 2)


def create_app(cfg: dict | None = None, index: Index | None = None, llm=None) -> FastAPI:
    cfg = cfg or config.load()
    strict = os.environ.get("RAG_INDEX_STRICT", "") not in ("", "0", "false")
    idx = index or build_or_load(cfg, strict=strict)
    app = FastAPI(title="rag-bot")
    state = {"llm": llm}

    def get_llm():
        if state["llm"] is None:
            state["llm"] = LLMClient.from_env()
        return state["llm"]

    def public_config(prof: config.Profile) -> dict:
        e = cfg["embedding"]
        return {
            "profile": prof.__dict__,
            "embedding_model": e["model"],
            "embedding_revision": e["revision"],
            "rrf_k": cfg["retrieval"]["rrf_k"],
        }

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "chunks": len(idx.chunks), "corpus_hash": idx.corpus_hash}

    @app.get("/config")
    def get_config(profile: str | None = None) -> dict:
        try:
            prof = config.profile(profile, cfg)
        except KeyError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {**public_config(prof), "profiles": sorted(cfg["profiles"])}

    @app.post("/ask", response_model=AskResponse)
    def ask(req: AskRequest, profile: str | None = Query(default=None)) -> AskResponse:
        t0 = time.perf_counter()
        try:
            prof = config.profile(profile, cfg)
        except KeyError as exc:
            raise HTTPException(400, str(exc)) from exc
        g = {"input": "ok", "retrieval_gate": "off", "output": "off"}
        base = {"config": public_config(prof), "corpus_hash": idx.corpus_hash, "model": None}

        def refuse(reason, detail, retrieved, timings, **extra):
            return AskResponse(
                answer=REFUSAL,
                refused=True,
                refusal_reason=reason,
                refusal_detail=detail,
                guardrails=g,
                citations=[],
                retrieved=retrieved,
                timings_ms=timings,
                **{**base, **extra},
            )

        q = guardrails.clean_query(req.question)
        ok, why = guardrails.check_input(q)
        if not ok:
            g["input"] = "tripped"
            g.update(retrieval_gate="skipped", output="skipped")
            return refuse(
                "input_rejected", why, [], {"retrieve": 0.0, "generate": 0.0, "total": _ms(t0)}
            )

        t1 = time.perf_counter()
        hits = search(
            idx, q, top_k=req.top_k or prof.top_k, mode=prof.mode, rrf_k=cfg["retrieval"]["rrf_k"]
        )
        retrieved = [
            Retrieved(**{k: v for k, v in h.to_dict().items() if k != "bm25_score"}) for h in hits
        ]
        t_retrieve = _ms(t1)
        if prof.retrieval_gate:
            ok, why = guardrails.retrieval_gate(hits, prof.min_relevance)
            g["retrieval_gate"] = "ok" if ok else "tripped"
            if not ok:
                g["output"] = "skipped"
                return refuse(
                    "no_relevant_context",
                    why,
                    retrieved,
                    {"retrieve": t_retrieve, "generate": 0.0, "total": _ms(t0)},
                )

        t2 = time.perf_counter()
        try:
            out = get_llm().complete(build_messages(q, hits))
        except LLMNotConfigured as exc:
            raise HTTPException(503, str(exc)) from exc
        except LLMError as exc:
            raise HTTPException(502, str(exc)) from exc
        timings = {"retrieve": t_retrieve, "generate": _ms(t2), "total": 0.0}
        base["model"] = out.model
        answer = out.content.strip()

        if guardrails.is_refusal(answer):
            g["output"] = "ok"
            timings["total"] = _ms(t0)
            return refuse(
                "model_declined", "model replied with the refusal sentence", retrieved, timings
            )
        cited = guardrails.citations(answer)
        if prof.citation_check:
            ok, why = guardrails.check_citations(answer, [h.chunk_id for h in hits])
            g["output"] = "ok" if ok else "tripped"
            if not ok:
                timings["total"] = _ms(t0)
                return refuse("ungrounded_answer", why, retrieved, timings)
        by_id = {h.chunk_id: h.text for h in hits}
        answer, n_redacted = guardrails.redact(answer, [by_id[c] for c in cited if c in by_id])
        timings["total"] = _ms(t0)
        return AskResponse(
            answer=answer,
            refused=False,
            refusal_reason=None,
            guardrails=g,
            citations=cited,
            retrieved=retrieved,
            redactions=n_redacted,
            timings_ms=timings,
            **base,
        )

    return app


def __getattr__(name: str):  # `uvicorn rag_bot.app:app` builds the app lazily
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
