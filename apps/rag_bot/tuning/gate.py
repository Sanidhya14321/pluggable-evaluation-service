"""Tune the retrieval gate: top-hit dense similarity for answerable vs unanswerable dev
questions, and the false-refusal / false-pass rate at each candidate threshold.

For a new corpus: write a dev file like dev_questions.yaml (questions the corpus does and does
not answer — NOT the evaluation test set), run, and set corpora.<corpus>.min_relevance in
config.yaml to the highest threshold with 0 answerable refused.
Run: cd apps/rag_bot && python -m tuning.gate [--corpus real] [--dev path/to/dev.yaml]"""

import argparse
from pathlib import Path

import yaml

from rag_bot import config
from rag_bot.index import build_or_load
from rag_bot.retrieve import search


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=config.corpora(), default=config.default_corpus())
    ap.add_argument("--dev", type=Path, default=Path(__file__).parent / "dev_questions.yaml")
    args = ap.parse_args()
    cfg = config.load(corpus=args.corpus)
    idx = build_or_load(cfg)
    qs = yaml.safe_load(args.dev.read_text())
    top = {k: [(search(idx, q, top_k=1)[0].dense_score, q) for q in v] for k, v in qs.items()}
    for k, rows in top.items():
        print(f"\n{k} (n={len(rows)})")
        for s, q in sorted(rows):
            print(f"  {s:.3f}  {q}")
    ans = [s for s, _ in top["answerable"]]
    una = [s for s, _ in top["unanswerable"]]
    print("\nthreshold  answerable_refused  unanswerable_passed")
    for t in [x / 100 for x in range(40, 91)]:
        fr = sum(s < t for s in ans)
        fp = sum(s >= t for s in una)
        print(f"  {t:.2f}     {fr}/{len(ans)}               {fp}/{len(una)}")


if __name__ == "__main__":
    main()
