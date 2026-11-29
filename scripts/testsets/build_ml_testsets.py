"""Build the two ml test sets from .cache/ml/manifest.json: hash-pinned references, no rows.

    python scripts/testsets/build_ml_testsets.py            # write drafts + run automated checks
    python scripts/testsets/build_ml_testsets.py --publish  # ... then review (delegated), publish

  ml/adult_test               sensitive_attribute = sex
  ml/adult_test_no_sensitive  same data, no sensitive attribute (fairness checks → NA)

One case = one batch of 1,000 rows of the held-out test split (so the core's latency p50/p95 is
per batch). Every case carries the same declared config: target column, positive label,
sensitive attribute, the drift reference (the train split) and named drift slices.

The sets are human-authored configuration (Part 3 brief), so --publish marks them reviewed as
"auto-check (delegated by <user>)" only after every automated check below passes; never in
a human's name."""

import argparse
import getpass
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evalcore import testsets  # noqa: E402
from evalcore.models import Case, TestSet  # noqa: E402
from plugins.ml import dataset  # noqa: E402

BATCH = 1000
SLICES = [
    {"name": "age>50", "column": "age", "op": ">", "value": 50},
    {"name": "hours-per-week>=50", "column": "hours-per-week", "op": ">=", "value": 50},
    {
        "name": "native-country!=United-States",
        "column": "native-country",
        "op": "!=",
        "value": "United-States",
    },
]


def config(man: dict, sensitive: str | None) -> dict:
    tr = man["splits"]["train"]
    return {
        "target_column": "y",
        "positive_label": 1,
        "id_column": "row_id",
        "sensitive_attribute": sensitive,
        "reference": {"path": tr["path"], "content_sha256": tr["content_sha256"]},
        "drift_slices": SLICES,
    }


def build(name: str, man: dict, sensitive: str | None) -> TestSet:
    te = man["splits"]["test"]
    data = {"path": te["path"], "content_sha256": te["content_sha256"], "rows": te["rows"]}
    cfg = config(man, sensitive)
    cases = [
        Case(
            id=f"batch-{i:02d}",
            input={
                "data": data,
                "batch": {"start": s, "stop": min(s + BATCH, te["rows"])},
                "config": cfg,
            },  # fmt: skip
            tags=["held-out", "adult.test"],
            source="human",
        )
        for i, s in enumerate(range(0, te["rows"], BATCH))
    ]
    desc = (
        "UCI Adult official adult.test (held out), in batches of 1,000 rows, referenced by "
        "content sha256. "
        + (
            f"Sensitive attribute declared: {sensitive}."
            if sensitive
            else "No sensitive attribute declared: fairness checks are NA."
        )  # fmt: skip
    )
    return TestSet(name=name, plugin="ml", description=desc, cases=cases)


def audit(ts: TestSet) -> list[str]:
    """Automated checks; returns problems (empty = pass)."""
    problems = []
    cfg = ts.cases[0].input["config"]
    data_ref = ts.cases[0].input["data"]
    df = dataset.load(data_ref)  # raises on a hash or row-count mismatch
    ref = dataset.load(cfg["reference"])
    if cfg["reference"]["content_sha256"] == data_ref["content_sha256"]:
        problems.append("the drift reference is the eval data itself")
    if not ref[cfg["id_column"]].str.startswith("train:").all():
        problems.append("the reference contains rows that are not from the official train file")
    if not df[cfg["id_column"]].str.startswith("test:").all():
        problems.append("the eval data contains rows that are not from adult.test")
    for col in (cfg["target_column"], cfg["id_column"], cfg["sensitive_attribute"]):
        if col and col not in df.columns:
            problems.append(f"declared column {col!r} is not in the data")
    covered = [
        i for c in ts.cases for i in range(c.input["batch"]["start"], c.input["batch"]["stop"])
    ]
    if covered != list(range(len(df))):
        problems.append("batches do not cover every row exactly once, in order")
    if any(c.input["config"] != cfg or c.input["data"] != data_ref for c in ts.cases):
        problems.append("cases disagree on config or data reference")
    for s in cfg["drift_slices"]:
        if not dataset.slice_mask(df, s).any():
            problems.append(f"drift slice {s['name']!r} is empty")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args()
    man = json.loads((ROOT / ".cache" / "ml" / "manifest.json").read_text())
    failed = False
    for name, sensitive in (("ml/adult_test", "sex"), ("ml/adult_test_no_sensitive", None)):
        ts = build(name, man, sensitive)
        problems = audit(ts)
        print(f"{name}: {len(ts.cases)} cases; automated checks: {problems or 'all pass'}")
        if problems:
            failed = True
            continue
        testsets.save_draft(ts)
        if args.publish:
            testsets.review(
                name, all_cases=True, by=f"auto-check (delegated by {getpass.getuser()})"
            )
            pub = testsets.publish(name)
            print(f"  published {name}@v{pub.version} sha256 {pub.checksum[:12]}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
