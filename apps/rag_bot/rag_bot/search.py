"""CLI: python -m rag_bot.search "how many days to submit expenses" [--corpus real] [--top-k 5]
[--mode hybrid]"""

import argparse

from rag_bot import config
from rag_bot.index import build_or_load
from rag_bot.retrieve import search


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("query")
    ap.add_argument("--corpus", choices=config.corpora(), default=config.default_corpus())
    cfg = config.load(corpus=ap.parse_known_args()[0].corpus)
    prof = config.profile(cfg=cfg)
    ap.add_argument("--top-k", type=int, default=prof.top_k)
    ap.add_argument("--mode", choices=config.MODES, default=prof.mode)
    args = ap.parse_args()
    idx = build_or_load(cfg)
    hits = search(
        idx, args.query, top_k=args.top_k, mode=args.mode, rrf_k=cfg["retrieval"]["rrf_k"]
    )
    print(f'"{args.query}"  mode={args.mode} top_k={args.top_k}')
    w = max(12, *(len(h.chunk_id) for h in hits))
    print(f"{'#':>2}  {'chunk':<{w}} {'fused':>8} {'dense':>6} {'d#':>3} {'bm25#':>5}  section")
    for h in hits:
        print(
            f"{h.rank:>2}  {h.chunk_id:<{w}} {h.fused_score:>8.5f} {h.dense_score:>6.3f} "
            f"{h.dense_rank:>3} {h.bm25_rank or '-':>5}  {h.doc_title} › {h.section_title}"
        )


if __name__ == "__main__":
    main()
