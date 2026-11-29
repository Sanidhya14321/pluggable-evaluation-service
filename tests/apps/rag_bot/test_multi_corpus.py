"""Part 2b step 2: two corpora in one bot, sturdier chunker, synthetic ids untouched.

The real corpus holds GitHub pages (committed) plus GitLab pages only if fetched locally
(scripts/data/fetch_real_corpus.py), so these tests assert properties that hold either way."""

import pytest
from fastapi.testclient import TestClient

from rag_bot import config
from rag_bot.app import create_app
from rag_bot.ingest import CHUNKS_PATH, count_tokens, ingest_corpus, read_jsonl
from rag_bot.llm import Completion

REAL = config.load(corpus="real")
R = REAL["retrieval"]


@pytest.fixture(scope="module")
def real_chunks():
    return ingest_corpus(REAL)


def test_synthetic_chunk_ids_and_text_unchanged():
    # the certification corpus must be byte-identical to the committed chunks.jsonl
    synthetic = ingest_corpus(config.load(corpus="synthetic"))
    assert synthetic == read_jsonl(CHUNKS_PATH)
    assert all(c.chunk_id.split("#")[1].startswith("s") for c in synthetic)  # "#s<N>" style kept


def test_real_chunk_ids_stable_and_unique(real_chunks):
    again = ingest_corpus(REAL)
    assert [c.chunk_id for c in real_chunks] == [c.chunk_id for c in again]
    assert len({c.chunk_id for c in real_chunks}) == len(real_chunks)
    assert {c.doc_id[:3] for c in real_chunks} <= {"GL-", "GH-"}


def test_no_real_chunk_over_max_length(real_chunks):
    # body ≤ split + overlap; the "Title > Section > …" prefix is extra
    limit = R["split_tokens"] + R["overlap_tokens"]
    over = [
        (c.chunk_id, n)
        for c in real_chunks
        if (n := count_tokens(c.text.split("\n\n", 1)[1])) > limit
    ]
    assert over == []


def test_real_chunks_use_slug_ids_and_breadcrumbs(real_chunks):
    tos = [c for c in real_chunks if c.doc_title == "GitHub Terms of Service"]
    assert any(c.chunk_id == "GH-009#a-definitions-p1" for c in tos)
    c = next(c for c in tos if c.chunk_id == "GH-009#a-definitions-p1")
    assert c.text.startswith("GitHub: GitHub Terms of Service > A. Definitions")  # source label


def test_gitlab_chunks_use_their_source_label(real_chunks):
    """GitLab pages exist only when fetched locally (scripts/data/fetch_real_corpus.py), so this
    property is checked when they are there; a clean checkout (CI) skips it, as the module
    docstring promises ("properties that hold either way")."""
    travel = next((c for c in real_chunks if c.doc_id == "GL-001"), None)
    if travel is None:
        pytest.skip("GitLab pages not fetched (gitignored); run scripts/data/fetch_real_corpus.py")
    assert travel.text.startswith("GitLab: Global Travel and Expense Policy > ")  # source label


class FakeLLM:
    def complete(self, messages):
        ctx = messages[1]["content"]
        cid = ctx.split('id="', 1)[1].split('"', 1)[0]
        return Completion(f"See the policy [{cid}].", "fake", False)


@pytest.fixture(scope="module")
def client(real_index):
    return TestClient(create_app(config.load(corpus="synthetic"), index=real_index, llm=FakeLLM()))


def _ids(r):
    return {h["doc_id"][:3] for h in r.json()["retrieved"]}


def test_corpus_switch_returns_chunks_from_the_right_corpus_only(client):
    q = {"question": "How does GitHub handle requests for user data from law enforcement?"}
    syn = client.post("/ask?profile=baseline", json=q)
    real_q = client.post("/ask?profile=baseline&corpus=real", json=q)
    real_p = client.post("/c/real/ask?profile=baseline", json=q)
    assert syn.json()["corpus"] == "synthetic" and _ids(syn) == {"POL"}
    for r in (real_q, real_p):
        assert r.status_code == 200 and r.json()["corpus"] == "real"
        assert _ids(r) <= {"GL-", "GH-"} and "POL" not in _ids(r)
    assert real_q.json()["retrieved"] == real_p.json()["retrieved"]  # same corpus either way
    assert syn.json()["corpus_hash"] != real_q.json()["corpus_hash"]


def test_corpus_endpoints_per_corpus(client):
    syn, real = client.get("/corpus").json(), client.get("/c/real/corpus").json()
    assert syn["corpus"] == "synthetic" and "POL-002#s1" in syn["chunks"]
    assert real["corpus"] == "real" and "GH-009#a-definitions-p1" in real["chunks"]
    assert not set(syn["chunks"]) & set(real["chunks"])
    assert client.get("/corpus?corpus=real").json() == real
    assert client.get("/c/real/health").json()["corpus"] == "real"
    assert (
        client.get("/config?corpus=real").json()["profile"]["min_relevance"]
        == REAL["min_relevance"]
    )


def test_unknown_corpus_is_400(client):
    assert client.post("/ask?corpus=nope", json={"question": "x"}).status_code == 400
    assert client.get("/c/nope/corpus").status_code == 400


def test_min_relevance_is_per_corpus():
    syn, real = config.load(corpus="synthetic"), config.load(corpus="real")
    assert config.profile("baseline", syn).min_relevance == syn["min_relevance"]
    assert config.profile("baseline", real).min_relevance == real["min_relevance"]
    assert syn["min_relevance"] != real["min_relevance"]
