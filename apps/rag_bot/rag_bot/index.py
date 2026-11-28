"""BM25 + dense index over the chunks, cached in .cache/index keyed by the corpus hash.

Dense: BAAI/bge-small-en-v1.5 at a pinned revision, normalised vectors (cosine = dot).
BM25 is cheap and rebuilt in memory; only embeddings are cached. `strict=True` (production)
refuses to serve when the cached index was built from a different corpus."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import snowballstemmer
from rank_bm25 import BM25Okapi

from rag_bot import config
from rag_bot.ingest import Chunk, corpus_hash, ingest_corpus

_WORD = re.compile(r"[a-z0-9]+")
_STEM = snowballstemmer.stemmer("english")


class CorpusMismatch(RuntimeError):
    pass


def tokenize(text: str) -> list[str]:
    """Lowercase, Porter2-stemmed word tokens; digit groups are joined so "INR 2,000" →
    ["inr", "2000"]. Stemming makes "submit expenses" match "submitted ... Expense claims"."""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text.lower())
    return _STEM.stemWords(_WORD.findall(text))


class Embedder:
    """Pinned sentence-transformers model. Loaded lazily (tests can inject a fake)."""

    def __init__(self, model: str, revision: str, query_instruction: str = ""):
        self.model_id, self.revision, self.query_instruction = model, revision, query_instruction
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_id, revision=self.revision, device="cpu")
        return self._model

    def encode(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        if query:
            texts = [self.query_instruction + t for t in texts]
        vecs = self._load().encode(texts, normalize_embeddings=True, batch_size=32)
        return np.asarray(vecs, dtype=np.float32)


@dataclass
class Index:
    chunks: list[Chunk]
    corpus_hash: str
    embeddings: np.ndarray  # (n, d), L2-normalised
    bm25: BM25Okapi
    embedder: Embedder

    @property
    def by_id(self) -> dict[str, Chunk]:
        return {c.chunk_id: c for c in self.chunks}


def _meta(emb: Embedder, digest: str, n: int) -> dict:
    return {"corpus_hash": digest, "model": emb.model_id, "revision": emb.revision, "n": n}


def build_or_load(
    cfg: dict | None = None, *, embedder: Embedder | None = None, strict: bool = False
) -> Index:
    cfg = cfg or config.load()
    e = cfg["embedding"]
    emb = embedder or Embedder(e["model"], e["revision"], e.get("query_instruction", ""))
    chunks = ingest_corpus(cfg)
    digest = corpus_hash(chunks)
    cache: Path = cfg["cache_dir"]
    meta_path, vec_path = cache / "meta.json", cache / "embeddings.npy"
    want = _meta(emb, digest, len(chunks))
    have = json.loads(meta_path.read_text()) if meta_path.exists() else None
    if have == want and vec_path.exists():
        vecs = np.load(vec_path)
    elif strict:
        raise CorpusMismatch(
            f"index at {cache} was built for {have} but the corpus/model is {want}; "
            "rebuild the index (python -m rag_bot.index) before serving"
        )
    else:
        vecs = emb.encode([c.text for c in chunks])
        cache.mkdir(parents=True, exist_ok=True)
        np.save(vec_path, vecs)
        meta_path.write_text(json.dumps(want, indent=2))
    bm25 = BM25Okapi([tokenize(c.text) for c in chunks])
    return Index(chunks=chunks, corpus_hash=digest, embeddings=vecs, bm25=bm25, embedder=emb)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=config.corpora(), default=config.default_corpus())
    idx = build_or_load(config.load(corpus=ap.parse_args().corpus))
    print(
        f"index ok: {len(idx.chunks)} chunks, dim={idx.embeddings.shape[1]}, "
        f"corpus_hash={idx.corpus_hash[:12]}"
    )


if __name__ == "__main__":
    main()
