"""Fetch only the selected files at an immutable Hugging Face revision."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download


def main():
    kind, repo, revision, dest = sys.argv[1:]
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise SystemExit("Hugging Face revisions must be full commit SHA values")
    token_file = Path("/run/secrets/hf_token")
    token = token_file.read_text().strip() if token_file.exists() else False
    root = Path(dest)
    if kind == "corpus":
        downloaded = hf_hub_download(
            repo, "manifest.json", repo_type="dataset", revision=revision, token=token
        )
        files = json.loads(Path(downloaded).read_text())["files"]
        if not files:
            raise SystemExit("Corpus manifest is empty")
        for filename, want in files.items():
            if Path(filename).name != filename or not filename.endswith(".md"):
                raise SystemExit("Corpus entries must be Markdown basenames")
            file = Path(
                hf_hub_download(repo, filename, repo_type="dataset", revision=revision, token=token)
            )
            if hashlib.sha256(file.read_bytes()).hexdigest() != want:
                raise SystemExit(f"Corpus checksum differs for {filename}")
            root.mkdir(parents=True, exist_ok=True)
            (root / filename).write_bytes(file.read_bytes())
    else:
        patterns = {
            "onnx": ["*.json", "*.onnx"],
            "models": ["*/metadata.json", "*/model.joblib"],
            "adult": ["adult.data", "adult.test", "adult.names"],
        }
        snapshot_download(
            repo_id=repo,
            repo_type="dataset" if kind == "adult" else "model",
            revision=revision,
            token=token,
            local_dir=root,
            allow_patterns=patterns[kind],
        )
    with Path("/opt/assets/revision").open("a") as revisions:
        revisions.write(f"{repo}@{revision}\n")


if __name__ == "__main__":
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    main()
