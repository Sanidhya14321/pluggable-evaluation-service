"""Offline retrieval evaluation: no LLM calls, no API quota. Measure a retrieval change here
first and spend LLM calls only on the final end-to-end run.

    python -m tuning.retrieval_eval --corpus real                      # dev labels only
    python -m tuning.retrieval_eval --corpus real --testset rag/real_policies@2   # + test set

Dev: tuning/dev_<corpus>_labels.yaml (any listed chunk = hit; "prefix*" wildcards).
Test set: all-of recall over gold_chunk_ids, like plugins/rag. Looking at test-set retrieval
is diagnosis, not tuning: a change chosen on it must still improve the dev numbers."""

import argparse
import json
import sys
from pathlib import Path

import yaml

from rag_bot import config
from rag_bot.index import build_or_load
from rag_bot.retrieve import search

ROOT = Path(__file__).resolve().parents[3]


def _match(cid: str, pattern: str) -> bool:
    return cid.startswith(pattern[:-1]) if pattern.endswith("*") else cid == pattern


def first_rank(ids: list[str], gold: list[str]) -> int | None:
    return next((r for r, c in enumerate(ids, 1) if any(_match(c, g) for g in gold)), None)


def dev_cases(corpus: str) -> list[tuple[str, list[str]]]:
    path = config.APP_DIR / "tuning" / f"dev_{corpus}_labels.yaml"
    return [(r["q"], r["gold"]) for r in yaml.safe_load(path.read_text())]


def test_cases(ref: str) -> list[tuple[str, list[str]]]:
    name, _, ver = ref.partition("@")
    data = json.loads((ROOT / "testsets" / name / f"v{ver.lstrip('v')}.json").read_text())
    return [
        (c["input"]["question"], c["expected"]["gold_chunk_ids"])
        for c in data["cases"]
        if c["expected"].get("answerable")
    ]


def evaluate(idx, cases, *, mode: str, top_k: int, rrf_k: int, all_of: bool) -> dict:
    hits = recall = mrr = 0.0
    misses = []
    for q, gold in cases:
        ids = [h.chunk_id for h in search(idx, q, top_k=top_k, mode=mode, rrf_k=rrf_k)]
        r = first_rank(ids, gold)
        found = sum(any(_match(c, g) for c in ids) for g in gold) / len(gold)
        hits += r is not None
        recall += found if all_of else float(r is not None)
        mrr += 1 / r if r else 0.0
        if (found < 1) if all_of else r is None:
            misses.append(q[:60])
    n = len(cases)
    return {"n": n, "hit": hits / n, "recall": recall / n, "mrr": mrr / n, "misses": misses}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=config.corpora(), default="real")
    ap.add_argument("--testset", help="also report a published test set, e.g. rag/real_policies@2")
    ap.add_argument("--top-k", type=int, nargs="+", default=[5])
    ap.add_argument("--mode", nargs="+", default=["hybrid"], choices=config.MODES)
    args = ap.parse_args()
    cfg = config.load(corpus=args.corpus)
    idx = build_or_load(cfg)
    sets = [("dev", dev_cases(args.corpus), False)]
    if args.testset:
        sets.append((f"test {args.testset}", test_cases(args.testset), True))
    for label, cases, all_of in sets:
        for mode in args.mode:
            for k in args.top_k:
                m = evaluate(
                    idx, cases, mode=mode, top_k=k, rrf_k=cfg["retrieval"]["rrf_k"], all_of=all_of
                )
                print(
                    f"{label:<28} {mode:<6} k={k:<2} n={m['n']:<2} hit={m['hit']:.3f} "
                    f"recall={m['recall']:.3f} mrr={m['mrr']:.3f}  misses={m['misses']}"
                )
    sys.stdout.flush()


if __name__ == "__main__":
    main()
