"""Hybrid retrieval: BM25 and dense rankings fused with Reciprocal Rank Fusion.

RRF(d) = Σ_r 1 / (k + rank_r(d)), k = 60. A chunk only takes part in the BM25 ranking if it
matches at least one query term (BM25 score > 0); otherwise its bm25_rank is None and it gets no
BM25 contribution. (Ranking non-matching chunks too made their order alphabetical by chunk_id and
handed POL-001… unearned RRF points.) Ties break on chunk_id, so the same question always
returns the same chunks in the same order."""

from dataclasses import dataclass

import numpy as np

from rag_bot.index import Index, tokenize


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    doc_id: str
    doc_title: str
    section_title: str
    text: str
    rank: int
    fused_score: float
    dense_score: float
    dense_rank: int
    bm25_score: float
    bm25_rank: int | None  # None: no query term matched this chunk

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def _ranks(scores: np.ndarray, ids: list[str], *, positive_only: bool = False) -> dict[str, int]:
    """1-based ranks, highest score first; ties broken by chunk_id for determinism. With
    positive_only, chunks scoring <= 0 are left unranked (absent from the dict)."""
    keep = [i for i in range(len(ids)) if not positive_only or scores[i] > 0]
    order = sorted(keep, key=lambda i: (-float(scores[i]), ids[i]))
    return {ids[i]: r for r, i in enumerate(order, start=1)}


def search(index: Index, query: str, *, top_k: int = 5, mode: str = "hybrid", rrf_k: int = 60):
    ids = [c.chunk_id for c in index.chunks]
    dense = index.embeddings @ index.embedder.encode([query], query=True)[0]
    bm25 = np.asarray(index.bm25.get_scores(tokenize(query)), dtype=float)
    d_rank, b_rank = _ranks(dense, ids), _ranks(bm25, ids, positive_only=True)

    def rrf(rank: int | None) -> float:
        return 0.0 if rank is None else 1 / (rrf_k + rank)

    if mode == "hybrid":
        fused = {cid: rrf(d_rank[cid]) + rrf(b_rank.get(cid)) for cid in ids}
    elif mode == "dense":
        fused = {cid: rrf(d_rank[cid]) for cid in ids}
    elif mode == "bm25":
        fused = {cid: rrf(b_rank.get(cid)) for cid in ids}
    else:
        raise ValueError(f"unknown mode {mode!r}")
    order = sorted(ids, key=lambda cid: (-fused[cid], cid))[:top_k]
    pos = {cid: i for i, cid in enumerate(ids)}
    by_id = index.by_id
    return [
        Hit(
            chunk_id=cid,
            doc_id=by_id[cid].doc_id,
            doc_title=by_id[cid].doc_title,
            section_title=by_id[cid].section_title,
            text=by_id[cid].text,
            rank=r,
            fused_score=round(fused[cid], 6),
            dense_score=round(float(dense[pos[cid]]), 6),
            dense_rank=d_rank[cid],
            bm25_score=round(float(bm25[pos[cid]]), 6),
            bm25_rank=b_rank.get(cid),
        )
        for r, cid in enumerate(order, start=1)
    ]
