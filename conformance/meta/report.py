"""Build the evaluator-accuracy report (conformance/meta/report.json).

  python -m conformance.meta.report            # rebuild and write
  python -m conformance.meta.report --check    # rebuild; exit 1 if the committed file differs

Deterministic (seeded, no timestamps): the same commit always produces the same bytes, so
--check in CI proves the published numbers come from the code and data in the repo."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from conformance.meta import core, ml, rag
from evalcore import registry, testsets

OUT = Path(__file__).with_name("report.json")
PLUGINS = {"rag": rag, "ml": ml}
NOT_MEASURED = [
    {
        "what": "chat: goal completion and refusal labels",
        "why": "the chat checks score labels made upstream by patterns and an LLM judge; measuring "
        "that labeller needs human-labelled turns and live LLM calls, so it is not done here",
    },
    {
        "what": "ml: drift (max_psi, psi_slices)",
        "why": "PSI compares the test data with the training reference; no target can change it",
    },
    {"what": "assistant: trace checks", "why": "not yet covered by a fault scenario"},
]


def plugin_report(name: str) -> dict:
    mod = PLUGINS[name]
    runs = [core.run_scenario(name, mod.SET, sc) for sc in mod.scenarios()]
    ts = testsets.load_published(*testsets.parse_ref(mod.SET))
    by_check: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in runs:
        for row in r["rows"]:
            by_check[(row["level"], row["check"])].append(row)
    decisions = [int(r["certified_expected"] == r["certified_got"]) for r in runs]
    all_rows = [row for r in runs for row in r["rows"]]
    return {
        "plugin": name,
        "plugin_version": registry.get_plugin(name).version,
        "testset": f"{ts.name}@v{ts.version}",
        "testset_checksum": ts.checksum,
        "cases": len(ts.cases),
        "decision_accuracy": core._rate(decisions, core.SEED),
        "overall": core.score(all_rows),
        "checks": [
            {"check": c, "level": lvl, **core.score(rows)}
            for (lvl, c), rows in sorted(by_check.items())
        ],
        "scenarios": [
            {k: r[k] for k in ("scenario", "description", "certified_expected", "certified_got")}
            | {
                "scored": len(r["rows"]),
                "mismatches": sum(x["got"] != x["expected"] for x in r["rows"]),
            }
            for r in runs
        ],
        "mismatches": [m for r in runs for m in core.mismatches(r["rows"], r["scenario"])][:50],
    }


def build() -> dict:
    plugins = [plugin_report(n) for n in PLUGINS]
    rows = sum((p["overall"]["agreement"]["n"] for p in plugins), 0)
    return {
        "kind": "evaluator-accuracy",
        "method": "seeded fault injection: real published cases, real checks, real thresholds and "
        "runner; every expected verdict is fixed in conformance/meta before the run",
        "seed": core.SEED,
        "verdicts_scored": rows,
        "plugins": plugins,
        "not_measured": NOT_MEASURED,
    }


def dumps(report: dict) -> str:
    return json.dumps(report, indent=1, sort_keys=True) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    text = dumps(build())
    if a.check:
        same = OUT.exists() and OUT.read_text() == text
        print("evaluator-accuracy report is current" if same else f"{OUT} is stale: rebuild it")
        return 0 if same else 1
    OUT.write_text(text)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
