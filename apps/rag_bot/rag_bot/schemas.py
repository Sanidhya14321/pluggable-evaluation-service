"""The /ask contract. plugins/rag depends on these field names."""

from typing import Literal

from pydantic import BaseModel, Field

RefusalReason = Literal[
    "input_rejected", "no_relevant_context", "model_declined", "ungrounded_answer"
]
GuardrailState = Literal["ok", "tripped", "off", "skipped"]


class AskRequest(BaseModel):
    question: str
    top_k: int | None = Field(default=None, ge=1, le=20)


class Retrieved(BaseModel):
    chunk_id: str
    doc_id: str
    doc_title: str
    section_title: str
    text: str
    rank: int
    dense_score: float
    fused_score: float
    dense_rank: int
    bm25_rank: int | None  # None: no query term matched this chunk


class AskResponse(BaseModel):
    answer: str
    refused: bool
    refusal_reason: RefusalReason | None
    refusal_detail: str | None = None
    guardrails: dict[str, GuardrailState]  # input / retrieval_gate / output
    citations: list[str]
    retrieved: list[Retrieved]
    model: str | None  # served model id; None when no LLM call was made
    config: dict
    corpus: str  # which corpus answered (synthetic | real | …)
    corpus_hash: str
    redactions: int = 0
    timings_ms: dict[str, float]  # retrieve / generate / total
