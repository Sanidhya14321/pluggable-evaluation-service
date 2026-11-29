"""Automated label audit for a rag test set (draft or published). It never replaces the human
review: by default it is READ-ONLY; --apply exists only for a human who explicitly delegates the
review step, and records the reviewer as "auto-check (delegated by <user>)".

A case is approved ONLY if machine checks prove its label against the source text:
  answerable   - every gold chunk exists; every key fact (any `a | b` alternative) is found in
                 the gold chunks' text with the plugin's own normalisation; for sets with
                 source_quote, every quote is verbatim in its gold chunk
  unanswerable - no gold chunks and no key facts; if verified_absent_terms are listed, none of
                 them appears anywhere in the corpus
Failing cases are left UNREVIEWED and printed. Approved cases are recorded with
reviewed_by = "auto-check (delegated by <user>)", never as the human.

    python scripts/testsets/auto_review.py rag/policies \
        --chunks apps/rag_bot/data/chunks.jsonl --version latest
    python scripts/testsets/auto_review.py rag/real_policies \
        --chunks apps/rag_bot/.cache/real/chunks.jsonl [--apply]
"""

import argparse
import getpass
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evalcore import testsets  # noqa: E402
from plugins.rag import metrics  # noqa: E402


def check_case(case, chunks: dict[str, str], corpus_lower: str) -> list[str]:
    exp, problems = case.expected, []
    gold = exp.get("gold_chunk_ids") or []
    facts = exp.get("key_facts") or []
    if exp.get("answerable"):
        if not gold:
            problems.append("answerable but no gold chunks")
        if not facts:
            problems.append("answerable but no key facts")
        missing_gold = [g for g in gold if g not in chunks]
        problems += [f"gold chunk {g} does not exist" for g in missing_gold]
        text = metrics.normalize("\n".join(chunks[g] for g in gold if g in chunks))
        for f in facts:
            if not metrics.fact_found(text, f):
                problems.append(f"key fact {f!r} is not in the gold chunk text")
        for g, quote in (exp.get("source_quote") or {}).items():
            if g not in chunks:
                problems.append(f"source_quote keyed to unknown chunk {g}")
            elif quote not in chunks[g]:
                problems.append(f"source_quote not verbatim in {g}")
    else:
        if gold or facts:
            problems.append("unanswerable but has gold chunks or key facts")
        present = [t for t in exp.get("verified_absent_terms") or [] if t.lower() in corpus_lower]
        problems += [f"'unanswerable' but the corpus mentions {t!r}" for t in present]
    return problems


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("testset")
    ap.add_argument("--chunks", required=True, type=Path)
    ap.add_argument("--apply", action="store_true", help="mark passing draft cases reviewed")
    ap.add_argument("--version", help="audit a published version (e.g. latest), not the draft")
    args = ap.parse_args()
    rows = [json.loads(line) for line in args.chunks.read_text().splitlines()]
    chunks = {r["chunk_id"]: r["text"] for r in rows}
    corpus_lower = "\n".join(chunks.values()).lower()
    draft = (
        testsets.load_published(args.testset, args.version)
        if args.version
        else testsets.load_draft(args.testset)
    )
    if args.version and args.apply:
        sys.exit("--apply only applies to drafts (published sets are immutable)")
    ok, bad = [], {}
    for c in draft.cases:
        if problems := check_case(c, chunks, corpus_lower):
            bad[c.id] = problems
        else:
            ok.append(c.id)
    print(f"{args.testset}: {len(ok)}/{len(draft.cases)} cases pass the automated checks")
    for cid, problems in bad.items():
        for p in problems:
            print(f"  FAIL {cid}: {p}")
    # only cases NOT already validly reviewed: a human's review of an unchanged case is kept
    pending = [c.id for c in draft.cases if c.id in ok and not testsets.is_reviewed(c)]
    if args.apply and pending:
        who = f"auto-check (delegated by {getpass.getuser()})"
        testsets.review(args.testset, pending, by=who)
        print(f"marked {pending} reviewed by {who!r}; human reviews of the other cases kept")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
