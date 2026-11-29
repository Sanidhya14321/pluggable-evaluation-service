"""Exit 0 when two report JSONs have identical CONTENT verdicts (check, case, status, value,
reason). Timing checks are wall-clock and excluded, as in scripts/eval/*. Prints differences."""

import json
import sys

TIMING = ("latency", "ttft")


def verdicts(path: str) -> dict:
    rep = json.load(open(path))
    return {
        (r["check"], r["case_id"]): (r["status"], r["value"], r["reason"])
        for r in rep["results"]
        if not any(t in r["check"] for t in TIMING)
    }


a, b = verdicts(sys.argv[1]), verdicts(sys.argv[2])
diffs = [k for k in sorted(set(a) | set(b), key=str) if a.get(k) != b.get(k)]
for k in diffs[:10]:
    print("DIFF", k, a.get(k), "!=", b.get(k))
sys.exit(1 if diffs or not a else 0)
