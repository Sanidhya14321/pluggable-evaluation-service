"""The brief's /ask contract names each retrieved item's `score`: it is the RRF fused score."""

from rag_bot.schemas import Retrieved


def test_retrieved_item_carries_score_equal_to_fused_score():
    r = Retrieved(
        chunk_id="POL-001#s1",
        doc_id="POL-001",
        doc_title="Travel Policy",
        section_title="Class of travel",
        text="…",
        rank=1,
        dense_score=0.62,
        fused_score=0.032018,
        dense_rank=4,
        bm25_rank=1,
    )
    dumped = r.model_dump()
    assert dumped["score"] == 0.032018 == dumped["fused_score"]
    assert {"doc_id", "chunk_id", "text", "score"} <= set(dumped)
