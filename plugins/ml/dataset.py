"""Hash-pinned references to tabular data. A test set never contains rows or labels, only
{"path", "content_sha256"}; this module loads and verifies them for the connector and checks.

content_sha256 = sha256 of the frame as CSV (index=False, "\\n" line endings): it is
independent of the parquet writer's version, so the same data verifies on any machine.
pandas is imported lazily, so registering the plugin does not need it (pip install .[ml])."""

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]  # relative paths in a test set are repo-relative


class DataMismatch(ValueError):
    pass


def content_sha256(df) -> str:
    return hashlib.sha256(df.to_csv(index=False, lineterminator="\n").encode()).hexdigest()


def resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


@lru_cache(maxsize=8)
def _load(path: str, sha: str):
    import pandas as pd

    df = pd.read_parquet(resolve(path))
    if (got := content_sha256(df)) != sha:
        raise DataMismatch(f"{path}: content sha256 {got[:12]} != pinned {sha[:12]}")
    return df


def load(ref: dict[str, Any]):
    """The verified frame for a {"path", "content_sha256"} reference (cached per process)."""
    df = _load(ref["path"], ref["content_sha256"])
    if "rows" in ref and len(df) != ref["rows"]:
        raise DataMismatch(f"{ref['path']}: {len(df)} rows, test set declares {ref['rows']}")
    return df


def batch(case_input: dict[str, Any]):
    b = case_input["batch"]
    return load(case_input["data"]).iloc[b["start"] : b["stop"]]


def slice_mask(df, s: dict[str, Any]):
    """A declared drift slice as a boolean mask (structural: column, op, value — never eval)."""
    col, op, v = df[s["column"]], s["op"], s["value"]
    ops = {">": col > v, ">=": col >= v, "<": col < v, "<=": col <= v, "==": col == v}
    ops["!="] = col != v
    if op not in ops:
        raise ValueError(f"slice {s.get('name')!r}: unknown op {op!r}")
    return ops[op]
