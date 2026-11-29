"""rag_bot HTTP service, serving one or more corpora.

    POST /ask?profile=baseline|naive&corpus=synthetic|real    {question, top_k?}
    GET  /health   GET /config?profile=&corpus=   GET /corpus?corpus=

The same routes exist under a path prefix, /c/<corpus>/ask, /c/<corpus>/corpus, …. Use the
prefix with evaluators that call {base}/corpus without query parameters (plugins/rag does):
with base = http://host/c/real both /ask and /corpus resolve to the real corpus.
The default corpus is env CORPUS (else config.yaml's default_corpus).

Run: uvicorn rag_bot.app:app (from apps/rag_bot). RAG_INDEX_STRICT=1 refuses to start with an
index built from a different corpus; RAG_LLM_* configure the pinned model (see llm.py)."""

import logging
import os
import threading

from fastapi import APIRouter, FastAPI, HTTPException, Query

from common.security import configure_logging, harden
from rag_bot import config
from rag_bot.index import CorpusMismatch, Index, build_or_load
from rag_bot.llm import LLMClient, LLMError, LLMNotConfigured
from rag_bot.pipeline import answer, public_config
from rag_bot.schemas import AskRequest, AskResponse

log = logging.getLogger("rag_bot")


def create_app(cfg: dict | None = None, index: Index | None = None, llm=None) -> FastAPI:
    """`cfg`/`index` (optional) are for the default corpus; other corpora load on first use."""
    if llm is None:
        config.load_env_file()  # local dev: repo .env; in containers the platform sets env vars
    default_cfg = cfg or config.load()
    default = default_cfg.get("corpus") or config.default_corpus()
    strict = os.environ.get("RAG_INDEX_STRICT", "") not in ("", "0", "false")
    cfgs: dict[str, dict] = {default: default_cfg}
    indexes: dict[str, Index] = {default: index or build_or_load(default_cfg, strict=strict)}
    if strict:
        indexes[default].embedder.encode(["warm-up"], query=True)
    state = {"llm": llm}
    lock = threading.Lock()  # one lazy index build per corpus, even under concurrent requests
    app = FastAPI(title="rag-bot")

    def corpus_of(name: str | None) -> tuple[dict, Index]:
        name = name or default
        if name in indexes:
            return cfgs[name], indexes[name]
        with lock:
            if name not in indexes:
                try:
                    c = config.load(corpus=name)
                except KeyError as exc:
                    raise HTTPException(400, str(exc)) from exc
                try:
                    idx = build_or_load(c, strict=strict)
                    idx.embedder.encode(["warm-up"], query=True)  # load the model now, not on
                    indexes[name] = idx  # the first question (~4 s cold start on CPU)
                except (CorpusMismatch, FileNotFoundError) as exc:
                    raise HTTPException(503, f"corpus {name!r} unavailable: {exc}") from exc
                cfgs[name] = c
        return cfgs[name], indexes[name]

    def get_llm():
        if state["llm"] is None:
            state["llm"] = LLMClient.from_env(default_cfg.get("llm"))
        return state["llm"]

    def get_profile(name: str | None, c: dict) -> config.Profile:
        try:
            return config.profile(name, c)
        except KeyError as exc:
            raise HTTPException(400, str(exc)) from exc

    def ask(req: AskRequest, profile: str | None, corpus: str | None) -> AskResponse:
        c, idx = corpus_of(corpus)
        prof = get_profile(profile, c)
        try:
            return answer(req.question, prof, idx=idx, llm=_Lazy(get_llm), cfg=c, top_k=req.top_k)
        except LLMNotConfigured as exc:
            raise HTTPException(503, str(exc)) from exc
        except LLMError as exc:
            log.warning("502 from LLM: %s", exc)  # the reason survives in the server log
            raise HTTPException(502, str(exc)) from exc

    def corpus_payload(corpus: str | None) -> dict:
        c, idx = corpus_of(corpus)
        return {
            "corpus": c["corpus"],
            "corpus_hash": idx.corpus_hash,
            "chunks": {ch.chunk_id: ch.doc_id for ch in idx.chunks},
            "docs": {ch.doc_id: ch.doc_title for ch in idx.chunks},
        }

    def llm_settings() -> dict | None:
        try:
            return get_llm().public()  # provenance for evaluators: model + generation params
        except (LLMNotConfigured, AttributeError):  # not configured / a test double
            return None

    def config_payload(profile: str | None, corpus: str | None) -> dict:
        c, _ = corpus_of(corpus)
        return {
            **public_config(c, get_profile(profile, c)),
            "llm": llm_settings(),
            "profiles": sorted(c["profiles"]),
            "corpora": config.corpora(),
        }

    def health_payload(corpus: str | None = None) -> dict:
        if corpus:
            _, idx = corpus_of(corpus)
            return {
                "ok": True,
                "corpus": corpus,
                "chunks": len(idx.chunks),
                "corpus_hash": idx.corpus_hash,
                "chunks_over_embedder_limit": idx.truncated,
            }
        idx = indexes[default]
        return {
            "ok": True,
            "default_corpus": default,
            "chunks": len(idx.chunks),
            "corpus_hash": idx.corpus_hash,
            "loaded": sorted(indexes),
        }

    # ---- query-parameter form
    @app.post("/ask", response_model=AskResponse)
    def ask_q(req: AskRequest, profile: str | None = None, corpus: str | None = None):
        return ask(req, profile, corpus)

    @app.get("/corpus")
    def corpus_q(corpus: str | None = None) -> dict:
        return corpus_payload(corpus)

    @app.get("/config")
    def config_q(profile: str | None = None, corpus: str | None = None) -> dict:
        return config_payload(profile, corpus)

    @app.get("/health")
    def health(corpus: str | None = None) -> dict:
        return health_payload(corpus)

    # ---- path-prefix form: /c/<corpus>/...
    router = APIRouter(prefix="/c/{corpus}")

    @router.post("/ask", response_model=AskResponse)
    def ask_p(corpus: str, req: AskRequest, profile: str | None = Query(default=None)):
        return ask(req, profile, corpus)

    @router.get("/corpus")
    def corpus_p(corpus: str) -> dict:
        return corpus_payload(corpus)

    @router.get("/config")
    def config_p(corpus: str, profile: str | None = None) -> dict:
        return config_payload(profile, corpus)

    @router.get("/health")
    def health_p(corpus: str) -> dict:
        return health_payload(corpus)

    app.include_router(router)
    return harden(
        app,
        service="rag_bot",
        llm_paths={"/ask"},  # also /c/<corpus>/ask (suffix match)
        required_secrets=["LLM_API_KEY", "LLM_DAILY_TOKEN_BUDGET"],
    )


class _Lazy:
    """Resolve the LLM client only when generation is reached, so input-rejected and gated
    questions work even with no LLM configured."""

    def __init__(self, factory):
        self.factory = factory

    def complete(self, messages):
        return self.factory().complete(messages)


def __getattr__(name: str):  # `uvicorn rag_bot.app:app` builds the app lazily
    if name == "app":
        configure_logging("rag_bot")
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
