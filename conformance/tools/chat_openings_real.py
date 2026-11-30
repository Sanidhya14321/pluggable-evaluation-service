"""Exit 1 unless every conversation in the latest published chat sets opens with a real dataset
utterance: input.opening_seed names a row of data/banking/seed_utterances.jsonl whose source is
"dataset" (BANKING77 / CLINC150 / BANKING77-OOS), and the opening is that row's text verbatim."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETS = ["chat/banking"]
DATASETS = ("BANKING77", "CLINC150")  # names in the seed file carry a split, e.g. "CLINC150 test"


def problems(root: Path = ROOT) -> list[str]:
    from evalcore import testsets

    seeds = {}
    for line in (root / "data/banking/seed_utterances.jsonl").read_text().splitlines():
        row = json.loads(line)
        seeds[row["id"]] = row
    out = []
    for name in SETS:
        ts = testsets.load_published(name, "latest", root / "testsets")
        for c in ts.cases:
            sid, opening = c.input.get("opening_seed"), c.input.get("opening")
            row = seeds.get(sid)
            if row is None:
                out.append(f"{name}:{c.id}: opening_seed {sid!r} is not in the seed file")
            elif row.get("source") != "dataset" or not str(row.get("dataset", "")).startswith(
                tuple(DATASETS)
            ):
                out.append(
                    f"{name}:{c.id}: seed {sid} is not a dataset utterance ({row.get('source')})"
                )
            elif row["text"] != opening:
                out.append(f"{name}:{c.id}: opening differs from {row['dataset']} {sid} text")
    return out


def main() -> int:
    bad = problems()
    print("\n".join(bad) or "every opening is a verbatim dataset utterance with its source id")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
