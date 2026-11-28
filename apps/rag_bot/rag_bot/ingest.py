"""Parse a policy corpus into section chunks. Works for any policy collection, not only the
sample one:

- formats: .md/.markdown, .txt, .pdf (pypdf), .docx (python-docx; Heading styles → headings)
- headings: any ATX level, numbered ("3. Hotels", "3) Hotels", "Section 3: Hotels", "3.2 …")
  or not; nested headings become a breadcrumb ("Leave › Sick leave")
- metadata: YAML front matter, "**Key:** value" or "Key: value" lines before the first section
- doc_id: the "Document ID"/"Policy ID" metadata if present, else a slug of the filename
- documents without headings (plain text, most PDFs) are split into paragraph windows

Chunk ids are stable: "<doc_id>#s<N>" for fully numbered docs, heading-path slugs otherwise;
sections split for length get -p1, -p2 …
The document title and the heading path are prepended to each chunk's text.
Run: python -m rag_bot.ingest"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from rag_bot import config

CHUNKS_PATH = config.APP_DIR / "data" / "chunks.jsonl"  # committed: gold labels point here
INGEST_VERSION = 4  # bump when chunking logic changes (part of the corpus hash)
SUPPORTED = (".md", ".markdown", ".txt", ".pdf", ".docx")

_HEADING = re.compile(r"^(#{1,6})[ \t]+(\S.*?)(?:[ \t]+#+)?[ \t]*$", re.M)
_FENCE = re.compile(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.M | re.S)


def _headings(text: str) -> list[re.Match]:
    """ATX headings outside fenced code blocks ("# install deps" in a ``` block is not one)."""
    fences = [m.span() for m in _FENCE.finditer(text)]
    return [m for m in _HEADING.finditer(text) if not any(a <= m.start() < b for a, b in fences)]


_NUMBERED = re.compile(r"^(?:section\s+)?(\d+(?:\.\d+)*)[.):]?\s+(.+)$", re.I)
_META_BOLD = re.compile(r"^\*\*(.+?):\*\*\s*(.+?)\s*$")
_META_PLAIN = re.compile(r"^([A-Za-z][A-Za-z /-]{1,30}):\s+(\S.*?)\s*$")
_TOKEN = re.compile(r"\w+|[^\w\s]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_ID_KEYS = ("doc_id", "document id", "doc id", "policy id", "policy number", "id")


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
def _units(body: str, limit: int) -> list[str]:
    """Paragraphs; a paragraph over the limit becomes sentences; a sentence over the limit becomes
    word windows — so no unit can exceed the limit."""
    out = []
    for para in [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]:
        if count_tokens(para) <= limit:
            out.append(para)
            continue
        for sent in _SENTENCE.split(para):
            if count_tokens(sent) <= limit:
                out.append(sent)
                continue
            out += _word_windows(sent.split(), limit)
    return out


def _word_windows(words: list[str], limit: int) -> list[str]:
    """Greedy windows of whole words, each <= limit tokens (a word over the limit stands alone)."""
    windows, cur, n = [], [], 0
    for w in words:
        k = count_tokens(w)
        if cur and n + k > limit:
            windows.append(" ".join(cur))
            cur, n = [], 0
        cur.append(w)
        n += k
    return windows + ([" ".join(cur)] if cur else [])


def _tail(text: str, overlap: int) -> str:
    """The last sentences of `text` totalling <= overlap tokens (the overlap carried forward)."""
    tail: list[str] = []
    for sent in reversed(_SENTENCE.split(text.strip())):
        if count_tokens(" ".join([sent, *tail])) > overlap:
            break
        tail.insert(0, sent)
    if tail:
        return " ".join(tail)
    words, keep = text.split(), []  # last sentence alone exceeds the overlap: take its last words
    for w in reversed(words):
        if count_tokens(" ".join([w, *keep])) > overlap:
            break
        keep.insert(0, w)
    return " ".join(keep)


def _split(body: str, limit: int, overlap: int = 0) -> list[str]:
    """Split on paragraph (then sentence, then word) boundaries into parts of <= limit tokens,
    each later part starting with ~overlap tokens carried over from the previous part."""
    parts, cur = [], []
    for u in _units(body, limit):
        if cur and count_tokens("\n\n".join([*cur, u])) > limit:
            parts.append("\n\n".join(cur))
            cur = []
        cur.append(u)
    parts += ["\n\n".join(cur)] if cur else []
    if overlap <= 0:
        return parts
    return [parts[0]] + [
        (f"{t}\n\n{part}" if (t := _tail(parts[i - 1], overlap)) else part)
        for i, part in enumerate(parts[1:], start=1)
    ]


def heading_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


# ------------------------------------------------------------------ parsing
def _sections(body: str) -> list[tuple[str | None, str, list[str], str]]:
    """[(number|None, heading, parent headings, text)] for every heading with text below it."""
    heads = _headings(body)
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


def _entries_numbered(sections, preamble, split_tokens) -> list[tuple[str, list[str], str]]:
    """Fully numbered docs (e.g. the synthetic corpus): ids "#s<N>", unchanged from v1."""
    pre_id = "overview" if any(num == "0" for num, *_ in sections) else "s0"
    entries = [(pre_id, ["Overview"], preamble)] if preamble and sections else []
    entries += [(f"s{num}", [*parents, heading], text) for num, heading, parents, text in sections]
    if not sections:  # no headings: paragraph windows
        body = preamble
        entries = [
            (f"s{i}", [f"Part {i}"], part)
            for i, part in enumerate(_split(body, split_tokens), start=1)
        ]
    return entries


def _entries_slugged(sections, preamble, min_tokens) -> list[tuple[str, list[str], str]]:
    """Unevenly structured docs: ids are heading-path slugs ("travel/booking-flights"); a chunk
    under min_tokens is merged into the previous chunk of the same top-level section."""
    entries: list[list] = [["overview", ["Overview"], preamble]] if preamble else []
    seen: dict[str, int] = {"overview": 1} if preamble else {}  # a real "Overview" heading → -2
    for _num, heading, parents, text in sections:
        path = [*parents, heading]
        if (
            entries
            and count_tokens(text) < min_tokens
            and entries[-1][1][0] == path[0]
            and entries[-1][0] != "overview"
        ):
            entries[-1][2] += f"\n\n{heading}\n\n{text}"  # keep the sub-heading as context
            continue
        sid = "/".join(heading_slug(h) for h in path)
        uid, k = sid, 1
        while uid in seen:
            k += 1
            uid = f"{sid}-{k}"
        seen[uid] = 1
        entries.append([uid, path, text])
    return [tuple(e) for e in entries]


def parse_doc(
    path: Path,
    root: Path,
    split_tokens: int = 350,
    overlap_tokens: int = 50,
    min_tokens: int = 25,
    source_labels: dict[str, str] | None = None,
) -> list[Chunk]:
    """`source_labels` maps a front-matter `source` (e.g. "gitlab") to the name put in front of
    every chunk's title line ("GitLab: Global Travel …"). Questions name the organisation; chunks
    that never mention it lose dense rank to chunks that repeat it (real r13: gold at dense rank
    241 without the label, 9 with it removed from the query). Unlabelled docs are unchanged."""
    meta, raw = _front_matter(load_text(path).replace("\r\n", "\n"))
    heads = _headings(raw)
    title = meta.get("title")
    if heads and len(heads[0].group(1)) == 1 and not raw[: heads[0].start()].strip():
        title = title or heads[0].group(2).strip()
        raw = raw[heads[0].end() :]
        heads = _headings(raw)
    first = heads[0].start() if heads else len(raw)
    pre_meta, preamble = _split_meta(raw[:first])
    meta = {**pre_meta, **meta}
    title = title or meta.get("title") or path.stem.replace("_", " ").replace("-", " ").title()
    doc_id = next((meta[k] for k in _ID_KEYS if meta.get(k)), None) or slug(path.stem)
    label = (source_labels or {}).get(meta.get("source", "").lower(), "")
    # always labelled, even when the title already names the source: measured on the dev set,
    # skipping it there lowered dev hit@5 from 0.933 to 0.867 (tuning/retrieval_eval.py)
    head = f"{label}: {title}" if label else title

    sections = _sections(raw[first:])
    numbers = [n for n, *_ in sections]
    numbered = not sections or (all(numbers) and len(set(numbers)) == len(numbers))
    if numbered:
        body_all = "\n\n".join(p for p in (preamble, raw[first:].strip()) if p)
        entries = _entries_numbered(sections, preamble if sections else body_all, split_tokens)
    else:
        entries = _entries_slugged(sections, preamble, min_tokens)

    chunks = []
    for sid, path_titles, text in entries:
        parts = (
            [text]
            if count_tokens(text) <= split_tokens
            else _split(text, split_tokens, overlap_tokens)
        )
        for j, part in enumerate(parts, start=1):
            sec = sid + ("" if len(parts) == 1 else f"-p{j}")
            heading = path_titles[-1]
            if numbered:  # v1 format, kept byte-identical for the synthetic corpus
                body_text = f"{head} — {' › '.join(path_titles)}\n\n{part}"
                section_title = _NUMBERED.sub(r"\2", heading) if sections else heading
                section_no = sec.removeprefix("s")
            else:
                body_text = f"{head} > {' > '.join(path_titles)}\n\n{part}"
                section_title, section_no = heading, sec
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}#{sec}",
                    doc_id=doc_id,
                    doc_title=title,
                    section_no=section_no,
                    section_title=section_title,
                    owner=meta.get("owner", ""),
                    effective_date=meta.get("effective date", meta.get("effective_date", "")),
                    source_path=str(path.relative_to(root.parent)),
                    text=body_text,
                    content_sha256=hashlib.sha256(body_text.encode()).hexdigest(),
                )
            )
    return chunks


def ingest(
    corpus_dir: Path,
    split_tokens: int = 350,
    overlap_tokens: int = 50,
    min_tokens: int = 25,
    source_labels: dict[str, str] | None = None,
) -> list[Chunk]:
    files = sorted(
        p
        for p in corpus_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED and p.name.lower() != "readme.md"
    )
    if not files:
        raise FileNotFoundError(f"no policy documents ({', '.join(SUPPORTED)}) in {corpus_dir}")
    chunks = [
        c
        for f in files
        for c in parse_doc(f, corpus_dir, split_tokens, overlap_tokens, min_tokens, source_labels)
    ]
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


def ingest_corpus(cfg: dict) -> list[Chunk]:
    r = cfg["retrieval"]
    return ingest(
        cfg["corpus_dir"],
        r["split_tokens"],
        r.get("overlap_tokens", 50),
        r.get("min_tokens", 25),
        cfg.get("source_labels") or None,
    )


def report(chunks: list[Chunk], top: int = 10) -> str:
    """Corpus report: docs, chunks, median / p95 chunk length and the largest chunks."""
    import numpy as np

    sizes = np.array([count_tokens(c.text) for c in chunks])
    lines = [
        f"docs={len({c.doc_id for c in chunks})} chunks={len(chunks)} "
        f"corpus_hash={corpus_hash(chunks)[:12]}",
        f"chunk length (≈tokens): median={np.median(sizes):.0f} p95={np.percentile(sizes, 95):.0f} "
        f"max={sizes.max()}",
        f"{top} largest:",
    ]
    for c in sorted(chunks, key=lambda c: (-count_tokens(c.text), c.chunk_id))[:top]:
        lines.append(f"  {count_tokens(c.text):>5}  {c.chunk_id}")
    return "\n".join(lines)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=config.corpora(), default=config.default_corpus())
    cfg = config.load(corpus=ap.parse_args().corpus)
    chunks = ingest_corpus(cfg)
    write_jsonl(chunks, cfg["chunks_file"])
    print(f"[{cfg['corpus']}] {report(chunks)}")
    print(f"wrote {cfg['chunks_file']}")


if __name__ == "__main__":
    main()
