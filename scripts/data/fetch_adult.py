"""Fetch UCI Adult (census income) for Option C, verified against pinned sha256s.

    python scripts/data/fetch_adult.py            # download into .cache/raw/ (skips verified files)
    python scripts/data/fetch_adult.py --check    # verify the cached files only, no network

Licence: CC BY 4.0 (UCI Machine Learning Repository, dataset 2, doi:10.24432/C5XW20).
Becker, B. & Kohavi, R. (1996). Adult. Source, checksums and licence: data/adult/README.md.
Raw files are cached (gitignored), not committed.

No OpenML fallback: OpenML "adult" v2 merges the official train and test files, so the
held-out adult.test split could not be reproduced from it. If UCI is unreachable this fails
loudly instead of silently changing the evaluation data."""

import argparse
import hashlib
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".cache" / "raw"
BASE = "https://archive.ics.uci.edu/ml/machine-learning-databases/adult/"
FILES = {  # sha256 of the files as served on 2026-11-29
    "adult.data": "5b00264637dbfec36bdeaab5676b0b309ff9eb788d63554ca0a249491c86603d",
    "adult.test": "a2a9044bc167a35b2361efbabec64e89d69ce82d9790d2980119aac5fd7e9c05",
    "adult.names": "c248284c0b5de30c9e1958d6cdd168a34a654758b620e68f46aefa83fc0a576a",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify only, no download")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    bad = []
    for name, want in FILES.items():
        path = OUT / name
        if not args.check and not (path.exists() and sha256(path) == want):
            try:
                r = httpx.get(BASE + name, timeout=60, follow_redirects=True)
                r.raise_for_status()
            except httpx.HTTPError as exc:
                sys.exit(
                    f"{name}: UCI download failed ({exc}). Not falling back to OpenML: its "
                    "'adult' v2 merges train and test, so the held-out split would be lost."
                )
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(r.content)
            if hashlib.sha256(r.content).hexdigest() != want:
                tmp.unlink()
                sys.exit(f"{name}: checksum mismatch (upstream changed?); nothing written")
            tmp.replace(path)
        ok = path.exists() and sha256(path) == want
        print(f"{'ok ' if ok else 'BAD'} {name}")
        bad += [] if ok else [name]
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
