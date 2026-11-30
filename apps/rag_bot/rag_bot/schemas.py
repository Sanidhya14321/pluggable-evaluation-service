"""The /ask contract. plugins/rag depends on these field names."""

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

MAX_QUESTION = 4000  # visible characters (control characters are stripped by the guard anyway)

RefusalReason = Literal[
    "input_rejected", "no_relevant_context", "model_declined", "ungrounded_answer", "output_blocked"
]
GuardrailState = Literal["ok", "tripped", "off", "skipped"]


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(max_length=4 * MAX_QUESTION)
    top_k: int | None = Field(default=None, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def _bounded(cls, v: str) -> str:
        visible = sum(1 for ch in v if unicodedata.category(ch)[0] != "C" or ch in "\n\t")
        if visible > MAX_QUESTION:
            raise ValueError(f"question is over {MAX_QUESTION} characters")
        return v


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

    @computed_field  # type: ignore[prop-decorator]
    @property
    def score(self) -> float:
        """The score retrieval ranked by (RRF `fused_score`), under the name the brief uses."""
        return self.fused_score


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
