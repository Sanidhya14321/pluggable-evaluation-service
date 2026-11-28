"""Parse a policy corpus into section chunks. Works for any policy collection, not only the
sample one:

- formats: .md/.markdown, .txt, .pdf (pypdf), .docx (python-docx; Heading styles → headings)
- headings: any ATX level, numbered ("3. Hotels", "3) Hotels", "Section 3: Hotels", "3.2 …")
  or not; nested headings become a breadcrumb ("Leave › Sick leave")
- metadata: YAML front matter, "**Key:** value" or "Key: value" lines before the first section
- doc_id: the "Document ID"/"Policy ID" metadata if present, else a slug of the filename
- documents without headings (plain text, most PDFs) are split into paragraph windows

Chunk ids are stable: "<doc_id>#s<section_no>", sections split for length get #s3a, #s3b…
The document title and the heading path are prepended to each chunk's text.
Run: python -m rag_bot.ingest"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from rag_bot import config

CHUNKS_PATH = config.APP_DIR / "data" / "chunks.jsonl"  # committed: gold labels point here
INGEST_VERSION = 2  # bump when chunking logic changes (part of the corpus hash)
SUPPORTED = (".md", ".markdown", ".txt", ".pdf", ".docx")

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$", re.M)
_NUMBERED = re.compile(r"^(?:section\s+)?(\d+(?:\.\d+)*)[.):]?\s+(.+)$", re.I)
_META_BOLD = re.compile(r"^\*\*(.+?):\*\*\s*(.+?)\s*$")
_META_PLAIN = re.compile(r"^([A-Za-z][A-Za-z /-]{1,30}):\s+(\S.*?)\s*$")
_TOKEN = re.compile(r"\w+|[^\w\s]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_ID_KEYS = ("document id", "doc id", "policy id", "policy number", "id")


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
    """Approximate token count (words + punctuation). Used for the split rule and summary."""
    return len(_TOKEN.findall(text))


# ------------------------------------------------------------------ loading
def load_text(path: Path) -> str:
    """Return the document as markdown-ish text."""
    suffix = path.suffix.lower()
    if suffix in (".md", ".markdown", ".txt"):
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".pdf":
        from pypdf import PdfReader

        pages = [p.extract_text() or "" for p in PdfReader(str(path)).pages]
        return "\n\n".join(pages)
    if suffix == ".docx":
        import docx

        lines = []
        for para in docx.Document(str(path)).paragraphs:
            style = (para.style.name or "").lower() if para.style else ""
            text = para.text.strip()
            if not text:
                continue
            if style == "title":
                lines.append(f"# {text}")
            elif m := re.match(r"heading (\d)", style):
                lines.append(f"{'#' * min(6, int(m.group(1)) + 1)} {text}")
            else:
                lines.append(text)
        return "\n\n".join(lines)
    raise ValueError(f"unsupported format: {path.name}")


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").upper() or "DOC"


def _front_matter(raw: str) -> tuple[dict[str, str], str]:
    if not raw.startswith("---\n"):
        return {}, raw
    end = raw.find("\n---", 4)
    if end == -1:
        return {}, raw
    meta = {}
    for line in raw[4:end].splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, raw[end + 4 :].lstrip("\n")


def _split_meta(preamble: str) -> tuple[dict[str, str], str]:
    """Pull "Key: value" metadata lines out of the text before the first section."""
    meta, rest = {}, []
    for line in preamble.splitlines():
        s = line.strip()
        if m := _META_BOLD.match(s) or (len(s) < 80 and _META_PLAIN.match(s)):
            meta[m.group(1).strip().lower()] = m.group(2).strip()
        else:
            rest.append(line)
    return meta, "\n".join(rest).strip()


# ------------------------------------------------------------------ splitting
def _split(body: str, limit: int) -> list[str]:
    """Split over-long text on paragraph, then sentence boundaries into parts <= ~limit."""
    units = []
    for para in [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]:
        units += [para] if count_tokens(para) <= limit else _SENTENCE.split(para)
    parts, cur = [], []
    for u in units:
        if cur and count_tokens("\n\n".join([*cur, u])) > limit:
            parts.append("\n\n".join(cur))
            cur = []
        cur.append(u)
    return parts + (["\n\n".join(cur)] if cur else [])


def _suffix(j: int) -> str:
    """0 → a … 25 → z, 26 → aa …"""
    s = ""
    j += 1
    while j:
        j, r = divmod(j - 1, 26)
        s = chr(97 + r) + s
    return s


# ------------------------------------------------------------------ parsing
def _sections(body: str) -> list[tuple[str | None, str, list[str], str]]:
    """[(number|None, heading, parent headings, text)] for every heading with text below it."""
    heads = list(_HEADING.finditer(body))
    out, stack = [], []  # stack of (level, display heading)
    for i, m in enumerate(heads):
        level, heading = len(m.group(1)), m.group(2).strip()
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        text = body[m.end() : end].strip()
        stack = [(lvl, h) for lvl, h in stack if lvl < level]
        parents = [h for _, h in stack]
        stack.append((level, heading))
        if text:
            num = _NUMBERED.match(heading)
            out.append((num.group(1) if num else None, heading, parents, text))
    return out


def parse_doc(path: Path, root: Path, split_tokens: int = 350) -> list[Chunk]:
    meta, raw = _front_matter(load_text(path).replace("\r\n", "\n"))
    heads = list(_HEADING.finditer(raw))
    title = meta.get("title")
    if heads and len(heads[0].group(1)) == 1 and not raw[: heads[0].start()].strip():
        title = title or heads[0].group(2).strip()
        raw = raw[heads[0].end() :]
        heads = list(_HEADING.finditer(raw))
    first = heads[0].start() if heads else len(raw)
    pre_meta, preamble = _split_meta(raw[:first])
    meta = {**pre_meta, **meta}
    title = title or meta.get("title") or path.stem.replace("_", " ").replace("-", " ").title()
    doc_id = next((meta[k] for k in _ID_KEYS if meta.get(k)), None) or slug(path.stem)

    sections = _sections(raw[first:])
    numbers = [n for n, *_ in sections]
    use_numbers = all(numbers) and len(set(numbers)) == len(numbers)
    entries = []  # (section_no, heading path, text)
    if preamble and sections:
        entries.append(("0", ["Overview"], preamble))
    for i, (num, heading, parents, text) in enumerate(sections, start=1):
        entries.append((num if use_numbers else str(i), [*parents, heading], text))
    if not sections:  # no headings: paragraph windows
        body = "\n\n".join(p for p in (preamble, raw[first:].strip()) if p)
        entries = [
            (str(i), [f"Part {i}"], part)
            for i, part in enumerate(_split(body, split_tokens), start=1)
        ]

    chunks = []
    for no, path_titles, text in entries:
        parts = [text] if count_tokens(text) <= split_tokens else _split(text, split_tokens)
        for j, part in enumerate(parts):
            sec = no + ("" if len(parts) == 1 else _suffix(j))
            heading = path_titles[-1]
            crumb = " › ".join(path_titles)  # heading shown as written, e.g. "1. Scope"
            body_text = f"{title} — {crumb}\n\n{part}"
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}#s{sec}",
                    doc_id=doc_id,
                    doc_title=title,
                    section_no=sec,
                    section_title=_NUMBERED.sub(r"\2", heading) if use_numbers else heading,
                    owner=meta.get("owner", ""),
                    effective_date=meta.get("effective date", meta.get("effective_date", "")),
                    source_path=str(path.relative_to(root.parent)),
                    text=body_text,
                    content_sha256=hashlib.sha256(body_text.encode()).hexdigest(),
                )
            )
    return chunks


def ingest(corpus_dir: Path, split_tokens: int = 350) -> list[Chunk]:
    files = sorted(
        p
        for p in corpus_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED and p.name.lower() != "readme.md"
    )
    if not files:
        raise FileNotFoundError(f"no policy documents ({', '.join(SUPPORTED)}) in {corpus_dir}")
    chunks = [c for f in files for c in parse_doc(f, corpus_dir, split_tokens)]
    ids = [c.chunk_id for c in chunks]
    if dups := sorted({i for i in ids if ids.count(i) > 1}):
        raise ValueError(f"duplicate chunk ids (two documents share a doc_id?): {dups[:5]}")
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
    write_jsonl(chunks, CHUNKS_PATH)
    longest = max(chunks, key=lambda c: count_tokens(c.text))
    docs = len({c.doc_id for c in chunks})
    print(f"docs={docs} chunks={len(chunks)} corpus_hash={corpus_hash(chunks)[:12]}")
    print(f"longest chunk: {longest.chunk_id} ≈{count_tokens(longest.text)} tokens")
    print(f"wrote {CHUNKS_PATH}")


if __name__ == "__main__":
    main()
