---
name: new-check
description: Template and rules for writing a single evaluation check that returns an honest Verdict (pass/fail/na/error).
---
# Writing a check

```python
@check(name="context_recall", level="case")
def context_recall(case, obs, ctx) -> Verdict:
    gold = case.expected.get("gold_chunk_ids")
    if not gold:                                   # can't apply → NA, never 0
        return Verdict.na("unanswerable question: no gold chunks", evidence=ctx.ref(case))
    got = {c["chunk_id"] for c in obs.output["retrieved"]}
    value = len(got & set(gold)) / len(gold)
    reason = f"retrieved {len(got & set(gold))}/{len(gold)} gold chunks; missing {sorted(set(gold)-got)}"
    return ctx.threshold(value, reason=reason, evidence=ctx.ref(case))
```
Rules:
- Decide NA first, explicitly, with a human-readable reason.
- Don't catch exceptions — the runner turns them into `error`.
- Reasons must name the concrete cause (doc names, slice names, turn numbers), not just a number.
- Run-level metrics on samples → `ctx.bootstrap(fn, data)` for CI; flag low_confidence.
- Latency/TTFT → `stats.percentiles(xs, [50, 95])` only.
- Add tests: normal, NA, boundary.
