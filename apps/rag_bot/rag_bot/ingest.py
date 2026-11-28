"""Parse data/policies/*.md into one chunk per "## N. Heading" section.

Chunk ids are stable: "<doc_id>#s<section_no>" (split sections: #s3a, #s3b). The document
title and section heading are prepended to the text. Run: python -m rag_bot.ingest"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from rag_bot import config

CHUNKS_PATH = config.APP_DIR / "data" / "chunks.jsonl"  # committed: gold labels point here
INGEST_VERSION = 1  # bump when chunking logic changes (part of the corpus hash)
_SECTION = re.compile(r"^## (\d+)\. (.+?)\s*$", re.M)
_META = re.compile(r"^\*\*(.+?):\*\*\s*(.+?)\s*$", re.M)
_TOKEN = re.compile(r"\w+|[^\w\s]")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    doc_title: str
    section_no: str
    section_title: str
    owner: str
    effective_date: str
    source_path: str
    text: str
    content_sha256: str


def count_tokens(text: str) -> int:
    """Approximate token count (words + punctuation). Used only for the split rule/summary."""
    return len(_TOKEN.findall(text))


def _split(body: str, limit: int) -> list[str]:
    """Split an over-long section on paragraph boundaries into parts of <= ~limit tokens."""
    parts, cur = [], []
    for para in [p for p in body.split("\n\n") if p.strip()]:
        if cur and count_tokens("\n\n".join([*cur, para])) > limit:
            parts.append("\n\n".join(cur))
            cur = []
        cur.append(para)
    return parts + (["\n\n".join(cur)] if cur else [])


def parse_doc(path: Path, root: Path, split_tokens: int = 350) -> list[Chunk]:
    raw = path.read_text(encoding="utf-8")
    title = re.search(r"^# (.+?)\s*$", raw, re.M).group(1)
    meta = {k.strip().lower(): v for k, v in _META.findall(raw)}
    doc_id = meta["document id"]
    heads = list(_SECTION.finditer(raw))
    if not heads:
        raise ValueError(f"{path.name}: no '## N. Heading' sections")
    chunks = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(raw)
        body = raw[m.end() : end].strip()
        no, heading = m.group(1), m.group(2)
        bodies = [body] if count_tokens(body) <= split_tokens else _split(body, split_tokens)
        for j, part in enumerate(bodies):
            suffix = "" if len(bodies) == 1 else "abcdefghijklmnopqrstuvwxyz"[j]
            text = f"{title} — {no}. {heading}\n\n{part}"
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}#s{no}{suffix}",
                    doc_id=doc_id,
                    doc_title=title,
                    section_no=f"{no}{suffix}",
                    section_title=heading,
                    owner=meta.get("owner", ""),
                    effective_date=meta.get("effective date", ""),
                    source_path=str(path.relative_to(root.parent)),
                    text=text,
                    content_sha256=hashlib.sha256(text.encode()).hexdigest(),
                )
            )
    return chunks


def ingest(corpus_dir: Path, split_tokens: int = 350) -> list[Chunk]:
    files = sorted(corpus_dir.glob("POL-*.md"))
    if not files:
        raise FileNotFoundError(f"no POL-*.md documents in {corpus_dir}")
    chunks = [c for f in files for c in parse_doc(f, corpus_dir, split_tokens)]
    ids = [c.chunk_id for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate chunk ids")
    return chunks


def corpus_hash(chunks: list[Chunk]) -> str:
    """Changes iff chunk ids, chunk content or the chunking logic change."""
    payload = json.dumps(
        {"v": INGEST_VERSION, "chunks": sorted((c.chunk_id, c.content_sha256) for c in chunks)},
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def write_jsonl(chunks: list[Chunk], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(asdict(c), ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> list[Chunk]:
    return [Chunk(**json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines()]


def main() -> None:
    cfg = config.load()
    chunks = ingest(cfg["corpus_dir"], cfg["retrieval"]["split_tokens"])
    out = CHUNKS_PATH
    write_jsonl(chunks, out)
    longest = max(chunks, key=lambda c: count_tokens(c.text))
    docs = len({c.doc_id for c in chunks})
    print(f"docs={docs} chunks={len(chunks)} corpus_hash={corpus_hash(chunks)[:12]}")
    print(f"longest chunk: {longest.chunk_id} ≈{count_tokens(longest.text)} tokens")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
