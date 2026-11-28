"""chunk_id → doc_id and doc_id → title for the policy corpus, shipped with the plugin
(corpus.json) so reasons can name documents even for gold chunks that were not retrieved, and so
the plugin works where apps/ is not installed. Regenerate: python -m plugins.rag.corpus"""

import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS_JSON = HERE / "corpus.json"
SOURCE = HERE.parents[1] / "apps" / "rag_bot" / "data" / "chunks.jsonl"


def build(source: Path = SOURCE) -> dict:
    rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
    return {
        "chunks": {r["chunk_id"]: r["doc_id"] for r in rows},
        "docs": {r["doc_id"]: r["doc_title"] for r in rows},
    }


@lru_cache
def load() -> dict:
    return json.loads(CORPUS_JSON.read_text(encoding="utf-8"))


def doc_of(chunk_id: str) -> str:
    return load()["chunks"].get(chunk_id) or chunk_id.split("#", 1)[0]


def title_of(doc_id: str) -> str:
    return load()["docs"].get(doc_id, doc_id)


if __name__ == "__main__":
    CORPUS_JSON.write_text(json.dumps(build(), indent=1, sort_keys=True) + "\n")
    print(f"wrote {CORPUS_JSON}")
