"""Validate a rag test set against the corpus chunks: every gold id must exist in
apps/rag_bot/chunks.jsonl, answerable ⇔ gold ids present, composition per the brief.
Run: python -m plugins.rag.validate testsets/rag/policies/draft.json"""

import json
import sys
from collections import Counter
from pathlib import Path

CHUNKS = Path(__file__).resolve().parents[2] / "apps" / "rag_bot" / "data" / "chunks.jsonl"
TAGS = {"single", "confusable", "multi", "unanswerable"}


def chunk_ids(path: Path = CHUNKS) -> dict[str, str]:
    """chunk_id → doc_id for every chunk in the corpus."""
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    return {r["chunk_id"]: r["doc_id"] for r in rows}


def validate(ts: dict, known: dict[str, str] | None = None) -> list[str]:
    known = known if known is not None else chunk_ids()
    errors = []
    for c in ts["cases"]:
        cid, exp, tags = c["id"], c["expected"], set(c.get("tags", []))
        gold = exp.get("gold_chunk_ids", [])
        if unknown := [g for g in gold if g not in known]:
            errors.append(f"{cid}: unknown gold chunk ids {unknown}")
        if exp.get("answerable") != bool(gold):
            errors.append(f"{cid}: answerable={exp.get('answerable')} but {len(gold)} gold ids")
        if not exp.get("answerable") and exp.get("key_facts"):
            errors.append(f"{cid}: unanswerable case has key_facts")
        if exp.get("answerable") and not exp.get("key_facts"):
            errors.append(f"{cid}: answerable case has no key_facts")
        if len(tags & TAGS) != 1:
            errors.append(f"{cid}: needs exactly one of {sorted(TAGS)}, has {sorted(tags)}")
        if "multi" in tags and len({known.get(g) for g in gold}) < 2:
            errors.append(f"{cid}: multi-doc case must have gold chunks from >= 2 documents")
    return errors


def composition(ts: dict, known: dict[str, str] | None = None) -> dict:
    known = known if known is not None else chunk_ids()
    tags = Counter(t for c in ts["cases"] for t in c["tags"] if t in TAGS)
    single_docs = {
        known[g]
        for c in ts["cases"]
        if "single" in c["tags"]
        for g in c["expected"]["gold_chunk_ids"]
        if g in known
    }
    return {"cases": len(ts["cases"]), **tags, "single_distinct_docs": len(single_docs)}


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "testsets/rag/policies/draft.json")
    ts = json.loads(path.read_text())
    errors = validate(ts)
    print(composition(ts))
    for e in errors:
        print("ERROR", e)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
