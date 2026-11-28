"""rag_bot is a separate service; make its package importable for tests."""

import hashlib
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

APP = Path(__file__).resolve().parents[3] / "apps" / "rag_bot"
sys.path.insert(0, str(APP))

from rag_bot import config  # noqa: E402


class FakeEmbedder:
    """Deterministic hashed bag-of-words vectors: lets index/retrieval logic be tested
    without loading the real model."""

    model_id, revision, query_instruction = "fake", "0", ""

    def encode(self, texts, *, query=False):
        from rag_bot.index import tokenize

        out = np.zeros((len(texts), 64), dtype=np.float32)
        for i, t in enumerate(texts):
            for tok in tokenize(t):
                out[i, int(hashlib.md5(tok.encode()).hexdigest(), 16) % 64] += 1
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


@pytest.fixture(autouse=True)
def no_real_env_file(monkeypatch, tmp_path):
    """Tests must never read the developer's real .env (it holds live API keys): without this,
    create_app() loaded it and a test made a real LLM call."""
    monkeypatch.setenv("RAG_ENV_FILE", str(tmp_path / "no.env"))
    import os

    for k in [k for k in os.environ if k.startswith("RAG_LLM_")]:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()


@pytest.fixture
def tmp_cfg(tmp_path):
    """Config pointing at a private copy of the corpus and a private cache."""
    cfg = dict(config.load())
    corpus = tmp_path / "policies"
    shutil.copytree(cfg["corpus_dir"], corpus)
    return {**cfg, "corpus_dir": corpus, "cache_dir": tmp_path / "index"}


@pytest.fixture(scope="session")
def real_index():
    """The real pinned model over the real corpus (cached on disk after the first build)."""
    from rag_bot.index import build_or_load

    return build_or_load(config.load())
