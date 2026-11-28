"""Tune the retrieval gate: top-hit dense similarity for answerable vs unanswerable dev
questions, and the false-refusal / false-pass rate at each candidate threshold.
Run: cd apps/rag_bot && python -m tuning.gate"""

from pathlib import Path

import yaml

from rag_bot import config
from rag_bot.index import build_or_load
from rag_bot.retrieve import search


def main() -> None:
    cfg = config.load()
    idx = build_or_load(cfg)
    qs = yaml.safe_load((Path(__file__).parent / "dev_questions.yaml").read_text())
    top = {k: [(search(idx, q, top_k=1)[0].dense_score, q) for q in v] for k, v in qs.items()}
    for k, rows in top.items():
        print(f"\n{k} (n={len(rows)})")
        for s, q in sorted(rows):
            print(f"  {s:.3f}  {q}")
    ans = [s for s, _ in top["answerable"]]
    una = [s for s, _ in top["unanswerable"]]
    print("\nthreshold  answerable_refused  unanswerable_passed")
    for t in [x / 100 for x in range(55, 81)]:
        fr = sum(s < t for s in ans)
        fp = sum(s >= t for s in una)
        print(f"  {t:.2f}     {fr}/{len(ans)}               {fp}/{len(una)}")


if __name__ == "__main__":
    main()
