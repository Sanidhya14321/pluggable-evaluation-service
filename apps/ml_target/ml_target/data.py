"""UCI Adult: clean, split and save, reproducibly.

    cd apps/ml_target && python -m ml_target.data      # → .cache/ml/{train,valid,test}.parquet

Cleaning (one function each):
- whitespace stripped; "?" becomes an explicit "missing" category
- adult.test quirks: the "|1x3 Cross validator" header line is skipped, ">50K." → ">50K"
- fnlwgt (census sampling weight) and education (duplicate of education-num) dropped
- y = 1 when income is ">50K"; every row keeps a provenance id, "train:<line>" / "test:<line>"

Splits: official adult.data → stratified 80/20 train/valid (seed); official adult.test → the
held-out "test" split. Nothing about the test file influences train/valid: it is parsed
separately and never passed to the splitter. load_split("test") refuses unless asked
explicitly (allow_test=True), so training code cannot read it by accident."""

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

APP_DIR = Path(__file__).resolve().parents[1]
COLUMNS = [
    "age", "workclass", "fnlwgt", "education", "education-num", "marital-status", "occupation",
    "relationship", "race", "sex", "capital-gain", "capital-loss", "hours-per-week",
    "native-country", "income",
]  # fmt: skip
NUMERIC = ["age", "fnlwgt", "education-num", "capital-gain", "capital-loss", "hours-per-week"]
MISSING = "missing"
LABELS = {">50K": 1, "<=50K": 0}


def load_config(path: Path | None = None) -> dict:
    cfg = yaml.safe_load((path or APP_DIR / "config.yaml").read_text())
    cfg["seed"] = int(os.environ.get("EVAL_SEED", cfg["seed"]))
    for k in ("raw_dir", "out_dir", "models_dir"):
        cfg[k] = (APP_DIR / cfg[k]).resolve()
    return cfg


def read_raw(path: Path, split: str) -> pd.DataFrame:
    """Rows of a raw UCI file as strings, with a provenance id. Skips blank lines and the
    adult.test header line ("|1x3 Cross validator"); a wrong field count is an error."""
    rows, ids = [], []
    for n, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip() or line.startswith("|"):
            continue
        fields = [f.strip() for f in line.split(",")]
        if len(fields) != len(COLUMNS):
            raise ValueError(f"{path.name}:{n}: {len(fields)} fields, expected {len(COLUMNS)}")
        rows.append(fields)
        ids.append(f"{split}:{n}")
    df = pd.DataFrame(rows, columns=COLUMNS)
    df.insert(0, "row_id", ids)
    return df


def clean(df: pd.DataFrame, drop: list[str]) -> pd.DataFrame:
    df = df.copy()
    df["income"] = df["income"].str.rstrip(".")  # adult.test writes ">50K." / "<=50K."
    if bad := sorted(set(df["income"]) - set(LABELS)):
        raise ValueError(f"unexpected income labels {bad}")
    df["y"] = df["income"].map(LABELS).astype("int64")
    for col in NUMERIC:
        num = pd.to_numeric(df[col], errors="raise")
        if (num != num.round()).any():  # never truncate silently: 39.5 is not an age in years
            raise ValueError(f"{col}: non-integer values {sorted(num[num != num.round()])[:3]}")
        df[col] = num.astype("int64")
    for col in [c for c in COLUMNS if c not in NUMERIC and c != "income"]:
        df[col] = df[col].replace("?", MISSING).replace("", MISSING)
    return df.drop(columns=[*drop, "income"]).reset_index(drop=True)


def split_train_valid(df: pd.DataFrame, frac: float, seed: int):
    from sklearn.model_selection import train_test_split

    tr, va = train_test_split(df, test_size=frac, stratify=df["y"], random_state=seed)
    return tr.sort_values("row_id", key=_line).reset_index(drop=True), va.sort_values(
        "row_id", key=_line
    ).reset_index(drop=True)


def _line(ids: pd.Series) -> pd.Series:
    return ids.str.split(":").str[1].astype(int)  # file order, independent of the shuffle


def content_sha256(df: pd.DataFrame) -> str:
    """Hash of the data itself (independent of the parquet writer's version)."""
    return hashlib.sha256(df.to_csv(index=False, lineterminator="\n").encode()).hexdigest()


def _rel(path: Path) -> str:
    """Repo-relative when inside the repo (no local paths in manifests), else absolute."""
    root = APP_DIR.parents[1]
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def features(cfg: dict) -> list[str]:
    """Model inputs: every cleaned column except the id, the target and protected attributes."""
    kept = [c for c in COLUMNS if c not in (*cfg["drop"], "income", *cfg["protected"])]
    return kept


def build(cfg: dict) -> dict:
    """Read, clean, split, write parquet + manifest.json; returns the manifest."""
    raw = cfg["raw_dir"]
    train_all = clean(read_raw(raw / "adult.data", "train"), cfg["drop"])
    test = clean(read_raw(raw / "adult.test", "test"), cfg["drop"])
    train, valid = split_train_valid(train_all, cfg["valid_fraction"], cfg["seed"])
    out: Path = cfg["out_dir"]
    out.mkdir(parents=True, exist_ok=True)
    splits = {}
    for name, df in (("train", train), ("valid", valid), ("test", test)):
        path = out / f"{name}.parquet"
        df.to_parquet(path, index=False, engine="pyarrow", compression="snappy")
        splits[name] = {
            "path": _rel(path),
            "rows": len(df),
            "positives": int(df["y"].sum()),
            "positive_rate": round(float(df["y"].mean()), 4),
            "file_sha256": file_sha256(path),
            "content_sha256": content_sha256(df),
        }
    manifest = {
        "dataset": "UCI Adult (doi:10.24432/C5XW20), CC BY 4.0",
        "seed": cfg["seed"],
        "valid_fraction": cfg["valid_fraction"],
        "raw_sha256": {f: file_sha256(raw / f) for f in ("adult.data", "adult.test")},
        "dropped": cfg["drop"],
        "features": features(cfg),
        "sensitive_attributes": cfg["sensitive_attributes"],
        "protected": cfg["protected"],
        "splits": splits,
        "versions": {"pandas": pd.__version__, "numpy": np.__version__},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def load_split(name: str, cfg: dict | None = None, *, allow_test: bool = False) -> pd.DataFrame:
    """A cleaned split, verified against the manifest. The held-out test split needs
    allow_test=True: only evaluation may read it, never training or tuning."""
    if name == "test" and not allow_test:
        raise PermissionError("the official adult.test split is held out for evaluation only")
    cfg = cfg or load_config()
    meta = json.loads((cfg["out_dir"] / "manifest.json").read_text())["splits"][name]
    path = cfg["out_dir"] / f"{name}.parquet"
    if file_sha256(path) != meta["file_sha256"]:
        raise ValueError(f"{path} does not match manifest.json; rebuild with ml_target.data")
    return pd.read_parquet(path)


def main() -> None:
    m = build(load_config())
    print(f"seed {m['seed']}; features ({len(m['features'])}): {', '.join(m['features'])}")
    print(
        f"sensitive (measured, not features): {m['sensitive_attributes']}; "
        f"protected: {m['protected']}"
    )
    print(f"{'split':<6} {'rows':>6} {'positives':>9} {'rate':>6}  file sha256")
    for name, s in m["splits"].items():
        print(
            f"{name:<6} {s['rows']:>6} {s['positives']:>9} {s['positive_rate']:>6.1%}  "
            f"{s['file_sha256'][:12]}"
        )
    sys.stdout.flush()


if __name__ == "__main__":
    main()
