"""Validate a rag test set against the corpus: every gold id must exist (plugins/rag/corpus.json,
generated from apps/rag_bot/data/chunks.jsonl), answerable ⇔ gold ids present, and the
composition matches the brief.
Run: python -m plugins.rag.validate testsets/rag/policies/draft.json [--target URL]
With --target, gold ids are checked against that service's GET /corpus (use this for a test
set written for your own documents); without it, against the bundled sample corpus."""

import json
from collections import Counter
from pathlib import Path

from plugins.rag import corpus

TAGS = {"single", "confusable", "multi", "unanswerable"}


def chunk_ids(target: str | None = None) -> dict[str, str]:
    """chunk_id → doc_id: from a live target's /corpus, or the bundled plugins/rag/corpus.json."""
    if target:
        import httpx

        return dict(httpx.get(f"{target.rstrip('/')}/corpus", timeout=30).json()["chunks"])
    return dict(corpus.load()["chunks"])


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
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default="testsets/rag/policies/draft.json")
    ap.add_argument("--target", help="RAG service base URL; validate against its /corpus")
    args = ap.parse_args()
    ts = json.loads(Path(args.path).read_text())
    known = chunk_ids(args.target)
    errors = validate(ts, known)
    print(composition(ts, known))
    for e in errors:
        print("ERROR", e)
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    main()
