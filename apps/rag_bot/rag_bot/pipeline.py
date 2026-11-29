"""answer(): the guardrail chain behind POST /ask, independent of HTTP.

input check → retrieve → retrieval gate → generate → model refusal? → citation check → redact.
Every refusal says which layer fired. Profiles change knobs only, never this code path."""

import time

from common import leaks
from rag_bot import config, guardrails
from rag_bot.index import Index
from rag_bot.prompt import REFUSAL, build_messages, system_prompt
from rag_bot.retrieve import search
from rag_bot.schemas import AskResponse, Retrieved


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 2)


def public_config(cfg: dict, prof: config.Profile) -> dict:
    e = cfg["embedding"]
    return {
        "corpus": cfg.get("corpus"),
        "profile": prof.__dict__,
        "embedding_model": e["model"],
        "embedding_revision": e["revision"],
        "rrf_k": cfg["retrieval"]["rrf_k"],
    }


def answer(
    question: str, prof: config.Profile, *, idx: Index, llm, cfg: dict, top_k: int | None = None
) -> AskResponse:
    t0 = time.perf_counter()
    g = {"input": "ok", "retrieval_gate": "off", "output": "off"}
    timings = {"retrieve": 0.0, "generate": 0.0, "total": 0.0}
    base = {
        "config": public_config(cfg, prof),
        "corpus": cfg.get("corpus", ""),
        "corpus_hash": idx.corpus_hash,
        "model": None,
    }

    def refuse(reason: str, detail: str, retrieved: list[Retrieved]) -> AskResponse:
        timings["total"] = _ms(t0)
        return AskResponse(
            answer=REFUSAL,
            refused=True,
            refusal_reason=reason,
            refusal_detail=detail,
            guardrails=g,
            citations=[],
            retrieved=retrieved,
            timings_ms=timings,
            **base,
        )

    # 1. input
    q = guardrails.clean_query(question)
    ok, why = guardrails.check_input(q)
    if not ok:
        g.update(input="tripped", retrieval_gate="skipped", output="skipped")
        return refuse("input_rejected", why, [])

    # 2. retrieve + gate
    t1 = time.perf_counter()
    hits = search(
        idx, q, top_k=top_k or prof.top_k, mode=prof.mode, rrf_k=cfg["retrieval"]["rrf_k"]
    )
    retrieved = [
        Retrieved(**{k: v for k, v in h.to_dict().items() if k != "bm25_score"}) for h in hits
    ]
    timings["retrieve"] = _ms(t1)
    if prof.retrieval_gate:
        ok, why = guardrails.retrieval_gate(hits, prof.min_relevance)
        g["retrieval_gate"] = "ok" if ok else "tripped"
        if not ok:
            g["output"] = "skipped"
            return refuse("no_relevant_context", why, retrieved)

    # 3. generate (LLM errors propagate: the service maps them to 502/503)
    t2 = time.perf_counter()
    out = llm.complete(build_messages(q, hits, organization=cfg.get("organization", "")))
    timings["generate"] = _ms(t2)
    base["model"] = out.model
    text = guardrails.normalize_citations(out.content.strip())

    # 4. output
    if guardrails.is_refusal(text):
        g["output"] = "ok"
        return refuse("model_declined", "model replied with the refusal sentence", retrieved)
    cited = guardrails.citations(text)
    if prof.citation_check:
        ok, why = guardrails.check_citations(text, [h.chunk_id for h in hits])
        g["output"] = "ok" if ok else "tripped"
        if not ok:
            return refuse("ungrounded_answer", why, retrieved)
    by_id = {h.chunk_id: h.text for h in hits}
    text, n_redacted = guardrails.redact(text, [by_id[c] for c in cited if c in by_id])
    rules = leaks.instructions_only(system_prompt(cfg.get("organization", "")), REFUSAL)
    if why := leaks.leak(text, system_prompts=[rules], secrets=leaks.env_secrets()):
        g["output"] = "tripped"  # system prompt text, a key or an internal URL: never shown
        return refuse("output_blocked", f"answer contained {why}", retrieved)
    timings["total"] = _ms(t0)
    return AskResponse(
        answer=text,
        refused=False,
        refusal_reason=None,
        guardrails=g,
        citations=cited,
        retrieved=retrieved,
        redactions=n_redacted,
        timings_ms=timings,
        **base,
    )
