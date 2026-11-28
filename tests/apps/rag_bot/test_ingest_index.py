"""Step 1: stable chunking, corpus hash, deterministic hybrid retrieval."""

import json

import pytest

from rag_bot import config
from rag_bot.index import CorpusMismatch, build_or_load, tokenize
from rag_bot.ingest import CHUNKS_PATH, corpus_hash, ingest, read_jsonl
from rag_bot.retrieve import search

CFG = config.load()


def _chunks():
    return ingest(CFG["corpus_dir"], CFG["retrieval"]["split_tokens"])


def test_chunk_ids_identical_across_two_ingests():
    a, b = _chunks(), _chunks()
    assert [c.chunk_id for c in a] == [c.chunk_id for c in b]
    assert corpus_hash(a) == corpus_hash(b)


def test_chunk_ids_follow_convention_and_every_doc_has_a_chunk():
    chunks = _chunks()
    docs = {c.doc_id for c in chunks}
    assert len(docs) == 40  # POL-001..POL-040
    assert all(c.chunk_id == f"{c.doc_id}#s{c.section_no}" for c in chunks)
    assert {f"POL-{i:03d}" for i in range(1, 41)} == docs


def test_chunk_metadata_complete_and_title_heading_prepended():
    for c in _chunks():
        assert all(
            [
                c.doc_id,
                c.doc_title,
                c.section_no,
                c.section_title,
                c.owner,
                c.effective_date,
                c.source_path,
                c.content_sha256,
            ]
        )
        assert c.text.startswith(f"{c.doc_title} — {c.section_no}. {c.section_title}")
    c = next(c for c in _chunks() if c.chunk_id == "POL-002#s1")
    assert (c.doc_title, c.section_title, c.owner) == (
        "Expense Reimbursement Policy",
        "Submission deadline",
        "Finance",
    )


def test_committed_chunks_jsonl_matches_fresh_ingest():
    # gold labels are written against chunks.jsonl; it must never drift from the corpus
    committed = read_jsonl(CHUNKS_PATH)
    assert committed == _chunks()


def test_corpus_hash_changes_when_a_section_changes(tmp_cfg):
    before = corpus_hash(ingest(tmp_cfg["corpus_dir"]))
    p = tmp_cfg["corpus_dir"] / "POL-002_expense_reimbursement_policy.md"
    p.write_text(p.read_text().replace("within 30 days", "within 45 days"))
    assert corpus_hash(ingest(tmp_cfg["corpus_dir"])) != before


def test_index_cached_by_hash_and_strict_refuses_mismatch(tmp_cfg, fake_embedder):
    build_or_load(tmp_cfg, embedder=fake_embedder)  # builds + caches
    meta = json.loads((tmp_cfg["cache_dir"] / "meta.json").read_text())
    assert meta["corpus_hash"] == corpus_hash(ingest(tmp_cfg["corpus_dir"]))
    build_or_load(tmp_cfg, embedder=fake_embedder, strict=True)  # same corpus: ok
    p = tmp_cfg["corpus_dir"] / "POL-001_travel_policy.md"
    p.write_text(p.read_text() + "\n## 6. New section\n\nSomething new.\n")
    with pytest.raises(CorpusMismatch):
        build_or_load(tmp_cfg, embedder=fake_embedder, strict=True)
    idx = build_or_load(tmp_cfg, embedder=fake_embedder)  # non-strict: rebuilds
    assert "POL-001#s6" in idx.by_id


def test_tokenize_normalises_numbers_and_stems():
    assert tokenize("INR 2,000 per day") == ["inr", "2000", "per", "day"]
    assert tokenize("submitted Expenses") == tokenize("submit expense")


def test_rrf_hand_computed(tmp_cfg, fake_embedder):
    idx = build_or_load(tmp_cfg, embedder=fake_embedder)
    (h,) = search(idx, "per diem international", top_k=1, mode="hybrid", rrf_k=60)
    # fused = 1/(60 + dense_rank) + 1/(60 + bm25_rank)
    assert h.fused_score == pytest.approx(
        1 / (60 + h.dense_rank) + 1 / (60 + h.bm25_rank), abs=1e-6
    )
    (d,) = search(idx, "per diem international", top_k=1, mode="dense")
    assert d.fused_score == pytest.approx(1 / 61, abs=1e-6) and d.dense_rank == 1


# ------------------------------------------------------------------ real model (pinned)
def test_same_query_same_order_twice(real_index):
    q = "how long do we keep client data after the project ends"
    a = [h.to_dict() for h in search(real_index, q)]
    b = [h.to_dict() for h in search(real_index, q)]
    assert a == b and len(a) == 5


@pytest.mark.parametrize(
    "query, first",
    [
        ("per diem international", "POL-001#s5"),
        ("expense claim deadline", "POL-002#s1"),
        # regression: before stemming BM25 ranked this #13 and it fell to 3rd overall
        ("how many days to submit expenses", "POL-002#s1"),
    ],
)
def test_known_queries_rank_the_right_chunk_first(real_index, query, first):
    assert search(real_index, query)[0].chunk_id == first


def test_modes_differ_and_scores_reported(real_index):
    hybrid = search(real_index, "hotel cap in Mumbai", top_k=5, mode="hybrid")
    dense = search(real_index, "hotel cap in Mumbai", top_k=2, mode="dense")
    assert len(dense) == 2 and [h.rank for h in hybrid] == [1, 2, 3, 4, 5]
    assert all(-1.0 <= h.dense_score <= 1.0 and h.bm25_rank >= 1 for h in hybrid)


def test_no_bm25_match_contributes_nothing_hybrid_equals_dense(real_index):
    # regression: with zero BM25 matches, ranking all chunks anyway made the BM25 list
    # alphabetical and hybrid returned POL-001/002/003… for "bereavement"
    hybrid = search(real_index, "bereavement", top_k=5, mode="hybrid")
    dense = search(real_index, "bereavement", top_k=5, mode="dense")
    assert [h.chunk_id for h in hybrid] == [h.chunk_id for h in dense]
    assert all(h.bm25_rank is None for h in hybrid)


def test_bm25_ranks_only_matching_chunks(real_index):
    hits = search(real_index, "creche childcare facility", top_k=135, mode="hybrid")
    ranked = [h for h in hits if h.bm25_rank is not None]
    assert 0 < len(ranked) < 10 and all(h.bm25_score > 0 for h in ranked)
    assert sorted(h.bm25_rank for h in ranked) == list(range(1, len(ranked) + 1))
