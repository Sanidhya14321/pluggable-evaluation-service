"""Validate testsets/rag/real_policies against the locally built real chunks:
- every gold id exists; every source_quote is verbatim in its gold chunk
- answerable ⇔ gold ids; answerable cases have key facts; multi cases have >= 2 gold chunks
- unanswerable cases: none of verified_absent_terms appears in ANY real chunk
- composition: 12 single, 6 confusable, 4 multi, 8 unanswerable; both sources represented
Run: python scripts/testsets/validate_real_testset.py [path]
(needs: make fetch-real && make rag-ingest CORPUS=real)"""

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHUNKS = ROOT / "apps" / "rag_bot" / ".cache" / "real" / "chunks.jsonl"
WANT = {"single": 12, "confusable": 6, "multi": 4, "unanswerable": 8}


def validate(ts: dict, chunks: dict[str, dict]) -> list[str]:
    errors = []
    corpus_text = "\n".join(c["text"].lower() for c in chunks.values())
    for c in ts["cases"]:
        cid, exp, tag = c["id"], c["expected"], (c.get("tags") or ["?"])[0]
        gold = exp.get("gold_chunk_ids") or []
        if exp.get("answerable") != bool(gold):
            errors.append(f"{cid}: answerable={exp.get('answerable')} but {len(gold)} gold ids")
        for g in gold:
            if g not in chunks:
                errors.append(f"{cid}: unknown gold chunk id {g}")
                continue
            quote = (exp.get("source_quote") or {}).get(g)
            if not quote:
                errors.append(f"{cid}: no source_quote for {g}")
            elif quote not in chunks[g]["text"]:
                errors.append(f"{cid}: source_quote not verbatim in {g}")
        if gold and not exp.get("key_facts"):
            errors.append(f"{cid}: answerable case has no key_facts")
        if tag == "multi" and len(gold) < 2:
            errors.append(f"{cid}: multi case needs >= 2 gold chunks")
        if not gold:
            terms = exp.get("verified_absent_terms") or []
            if not terms:
                errors.append(f"{cid}: unanswerable case lists no verified_absent_terms")
            if present := [t for t in terms if t.lower() in corpus_text]:
                errors.append(f"{cid}: 'unanswerable' but the corpus mentions {present}")
    tags = Counter((c.get("tags") or ["?"])[0] for c in ts["cases"])
    if dict(tags) != WANT:
        errors.append(f"composition {dict(tags)} != {WANT}")
    sources = {g[:2] for c in ts["cases"] for g in c["expected"].get("gold_chunk_ids") or []}
    if sources != {"GL", "GH"}:
        errors.append(f"both GitLab and GitHub must be represented (got {sorted(sources)})")
    return errors


def main() -> None:
    path = Path(
        sys.argv[1] if len(sys.argv) > 1 else ROOT / "testsets/rag/real_policies/draft.json"
    )
    chunks = {
        json.loads(line)["chunk_id"]: json.loads(line) for line in CHUNKS.read_text().splitlines()
    }
    errors = validate(json.loads(path.read_text()), chunks)
    for e in errors:
        print("ERROR", e)
    print("ok" if not errors else f"{len(errors)} error(s)")
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    main()
