"""Tune the scope gate's three numbers on DEV data only (never on evaluation openings).

    python tuning/gate_dev.py            # prints the distributions and the chosen values

Dev data (no centroid was built from it, and the evaluation openings are excluded):
  in scope  : BANKING77 test.csv, 8 per intent (seeded), minus every text in seed_utterances.jsonl
              + CLINC150 *val* utterances of banking intents we answer (SCOPE.md §1)
  out       : CLINC150 *val* utterances of the config's clinc_oos intents + CLINC150 oos_val
  (evaluation openings come from BANKING77 test / CLINC150 oos_test via seed_utterances.jsonl)

Rule, written before looking at the numbers: the gate decides alone only where it is nearly
never wrong; everything else goes to the LLM classifier.
  oos_margin         smallest m (0.01 steps) refusing ≤ 1% of in-scope dev via the margin rule
  in_scope_threshold smallest t (0.01 steps) where ≤ 1% of out-of-scope dev that the margin rule
                     did not catch would be answered without the classifier
  oos_threshold      largest t (0.01 steps) refusing ≤ 1% of in-scope dev that the margin rule
                     did not catch; never above in_scope_threshold
"""

import csv
import json
import random
import sys
from pathlib import Path

import numpy as np

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

from chat_bot import config, scope_gate  # noqa: E402

# CLINC150 banking intents inside our scope (SCOPE.md §1). new_card, freeze_account and
# account_blocked are left out: their val utterances are mostly about credit cards, other banks
# ("my discover account", "a chase credit card") or retirement accounts, which SCOPE.md §2 puts
# out of scope, so they are not clean in-scope dev examples.
ANSWERED_CLINC = [
    "transfer", "report_lost_card", "pin_change", "exchange_rate", "international_fees",
    "card_declined", "replacement_card_duration", "report_fraud", "damaged_card",
    "expiration_date",
]  # fmt: skip
SEEDS = APP.parents[1] / "data" / "banking" / "seed_utterances.jsonl"


def dev_sets(cfg: dict) -> tuple[list[str], list[str]]:
    raw = cfg["scope_gate"]["raw_dir"]
    seeds = {json.loads(line)["text"].strip() for line in SEEDS.read_text().splitlines()}
    by_intent: dict[str, list[str]] = {}
    with (raw / "banking77/banking_data/test.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["text"].strip() not in seeds:
                by_intent.setdefault(row["category"], []).append(row["text"].strip())
    rng = random.Random(42)
    inside = [t for k in sorted(by_intent) for t in rng.sample(by_intent[k], 8)]
    clinc = json.loads((raw / scope_gate.CLINC).read_text())
    inside += [t for t, i in clinc["val"] if i in ANSWERED_CLINC]
    oos_intents = {i for v in cfg["scope_gate"]["clinc_oos"].values() for i in v}
    outside = [t for t, i in clinc["val"] if i in oos_intents]
    outside += [t for t, _ in clinc["oos_val"] if t.strip() not in seeds]
    return inside, outside


def step_up(values: np.ndarray, frac: float) -> float:
    """Smallest 0.01-grid t with mean(values >= t) <= frac."""
    values = values.astype(np.float64)
    t = float(np.floor(values.min() * 100) / 100)
    while (values >= t).mean() > frac:
        t = round(t + 0.01, 2)
    return t


def main() -> None:
    cfg = config.load()
    g = cfg["scope_gate"]
    for k in ("in_scope_threshold", "oos_threshold", "oos_margin"):
        g[k] = 0.0
    gate = scope_gate.build_or_load(cfg)
    inside, outside = dev_sets(cfg)
    si, so = gate.scores(inside)
    oi, oo = gate.scores(outside)
    in_in, in_oos = si.max(1), so.max(1)
    out_in, out_oos = oi.max(1), oo.max(1)
    margin = step_up(in_oos - in_in, 0.01)
    keep_in = (in_oos - in_in) < margin
    keep_out = (out_oos - out_in) < margin
    t_in = step_up(out_in[keep_out], 0.01)
    t_oos = round(-step_up(-in_in[keep_in], 0.01) + 0.01, 2)  # largest t with ≤1% below it
    t_oos = min(t_oos, t_in)
    print(f"dev: {len(inside)} in scope, {len(outside)} out of scope")
    for name, a in (("in-scope max sim (in dev)", in_in), ("in-scope max sim (oos dev)", out_in)):
        print(f"  {name}: p1 {np.percentile(a, 1):.3f} p50 {np.median(a):.3f} "
              f"p99 {np.percentile(a, 99):.3f}")  # fmt: skip
    print(f"chosen: oos_margin {margin}, in_scope_threshold {t_in}, oos_threshold {t_oos}")

    def route(s_in, s_oos):
        if s_oos - s_in >= margin:
            return "refuse"
        return "answer" if s_in >= t_in else "refuse" if s_in < t_oos else "ask_llm"

    for name, a, b, good in (("in", in_in, in_oos, "answer"), ("out", out_in, out_oos, "refuse")):
        r = [route(x, y) for x, y in zip(a, b, strict=True)]
        n = len(r)
        print(f"  {name} dev → answer {r.count('answer') / n:.1%}, refuse "
              f"{r.count('refuse') / n:.1%}, ask_llm {r.count('ask_llm') / n:.1%} "
              f"(correct without LLM: {r.count(good) / n:.1%})")  # fmt: skip
    wrong_out = [t for t, x, y in zip(outside, out_in, out_oos, strict=True)
                 if route(x, y) == "answer"]  # fmt: skip
    wrong_in = [t for t, x, y in zip(inside, in_in, in_oos, strict=True) if route(x, y) == "refuse"]
    print("  out-of-scope dev answered without LLM:", wrong_out[:8])
    print("  in-scope dev refused without LLM:", wrong_in[:8])


if __name__ == "__main__":
    main()
