"""rag_bot HTTP service: POST /ask?profile=baseline|naive, GET /health, GET /config.

Run: uvicorn rag_bot.app:app (from apps/rag_bot). RAG_INDEX_STRICT=1 refuses to start with an
index built from a different corpus; RAG_LLM_* configure the pinned model (see llm.py)."""

import os

from fastapi import FastAPI, HTTPException, Query

from rag_bot import config
from rag_bot.index import Index, build_or_load
from rag_bot.llm import LLMClient, LLMError, LLMNotConfigured
from rag_bot.pipeline import answer, public_config
from rag_bot.schemas import AskRequest, AskResponse


def create_app(cfg: dict | None = None, index: Index | None = None, llm=None) -> FastAPI:
    if llm is None:
        config.load_env_file()  # local dev: repo .env; in containers the platform sets env vars
    cfg = cfg or config.load()
    strict = os.environ.get("RAG_INDEX_STRICT", "") not in ("", "0", "false")
    idx = index or build_or_load(cfg, strict=strict)
    app = FastAPI(title="rag-bot")
    state = {"llm": llm}

    def get_llm():
        if state["llm"] is None:
            state["llm"] = LLMClient.from_env(cfg.get("llm"))
        return state["llm"]

    def get_profile(name: str | None) -> config.Profile:
        try:
            return config.profile(name, cfg)
        except KeyError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "chunks": len(idx.chunks), "corpus_hash": idx.corpus_hash}

    @app.get("/corpus")
    def get_corpus() -> dict:
        """chunk_id → doc_id and doc_id → title, so evaluators can name documents in reasons
        and check that a test set's gold ids exist in THIS corpus."""
        return {
            "corpus_hash": idx.corpus_hash,
            "chunks": {c.chunk_id: c.doc_id for c in idx.chunks},
            "docs": {c.doc_id: c.doc_title for c in idx.chunks},
        }

    @app.get("/config")
    def get_config(profile: str | None = None) -> dict:
        return {**public_config(cfg, get_profile(profile)), "profiles": sorted(cfg["profiles"])}

    @app.post("/ask", response_model=AskResponse)
    def ask(req: AskRequest, profile: str | None = Query(default=None)) -> AskResponse:
        prof = get_profile(profile)
        try:
            return answer(req.question, prof, idx=idx, llm=_Lazy(get_llm), cfg=cfg, top_k=req.top_k)
        except LLMNotConfigured as exc:
            raise HTTPException(503, str(exc)) from exc
        except LLMError as exc:
            raise HTTPException(502, str(exc)) from exc

    return app


class _Lazy:
    """Resolve the LLM client only when generation is reached, so input-rejected and gated
    questions work even with no LLM configured."""

    def __init__(self, factory):
        self.factory = factory

    def complete(self, messages):
        return self.factory().complete(messages)


def __getattr__(name: str):  # `uvicorn rag_bot.app:app` builds the app lazily
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
