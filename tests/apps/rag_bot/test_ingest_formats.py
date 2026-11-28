"""Ingest must handle real-world policy collections, not just the sample corpus' shape."""

import pytest

from rag_bot.ingest import corpus_hash, ingest

LONG = " ".join(f"Sentence {i} about the reimbursement rules for remote staff." for i in range(80))


def _pdf(path, text):
    """Write a minimal one-page PDF with a single line of text (no PDF library needed)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))


@pytest.fixture
def corpus(tmp_path):
    d = tmp_path / "policies"
    (d / "hr").mkdir(parents=True)
    # unnumbered, nested headings, front matter with an id
    (d / "hr" / "leave.md").write_text(
        "---\ntitle: Leave Handbook\npolicy id: HR-LEAVE\nowner: People Team\n---\n"
        "## Annual leave\n\nYou get 24 days.\n\n## Special leave\n\n### Bereavement\n\n"
        "Five paid days.\n\n### Jury duty\n\nPaid for the duration.\n"
    )
    # no metadata, no title heading, numbered "Section N:" style → id from filename
    (d / "Code-of-Ethics.md").write_text(
        "Applies to everyone.\n\n## Section 1: Gifts\n\nUp to USD 50.\n\n"
        "## Section 2: Conflicts\n\nDeclare them.\n"
    )
    # one very long section → split into #s1a, #s1b, …
    (d / "remote.md").write_text(f"# Remote Policy\n\n## 1. Expenses\n\n{LONG}\n")
    # mixed numbering → sequential numbers, so ids stay unique
    (d / "it.md").write_text("# IT\n\n## 1. Laptops\n\nMacBooks.\n\n## Phones\n\nAndroid.\n")
    # plain text without headings → paragraph windows
    (d / "notes.txt").write_text("Visitors sign in at reception.\n\nBadges are returned on exit.")
    (d / "README.md").write_text("# Not a policy\n\nignored")
    _pdf(d / "safety.pdf", "Fire drills are held every quarter.")
    import docx

    doc = docx.Document()
    doc.add_paragraph("Travel Rules", style="Title")
    doc.add_paragraph("Per diem", style="Heading 1")
    doc.add_paragraph("EUR 45 per day abroad.")
    doc.save(d / "travel.docx")
    return d


def by_id(corpus):
    return {c.chunk_id: c for c in ingest(corpus, split_tokens=120)}


def test_markdown_front_matter_nested_unnumbered(corpus):
    c = by_id(corpus)
    # unnumbered headings → heading-path slug ids, "Title > Section > Subsection" prefix;
    # tiny sections (< min_tokens) merge into the previous chunk of the same top-level section
    a = c["HR-LEAVE#annual-leave"]
    assert a.text.startswith("Leave Handbook > Annual leave") and a.owner == "People Team"
    b = c["HR-LEAVE#special-leave/bereavement"]
    assert b.text.startswith("Leave Handbook > Special leave > Bereavement")
    assert "Five paid days" in b.text and "Jury duty" in b.text  # merged: same section, tiny
    assert "HR-LEAVE#special-leave/jury-duty" not in c


def test_filename_id_section_style_and_preamble(corpus):
    c = by_id(corpus)
    assert c["CODE-OF-ETHICS#s1"].section_title == "Gifts"
    assert c["CODE-OF-ETHICS#s0"].text.endswith("Applies to everyone.")  # preamble → Overview


def test_long_section_is_split_with_part_suffixes_and_overlap(corpus):
    c = by_id(corpus)
    parts = [k for k in c if k.startswith("REMOTE#s1-p")]
    assert len(parts) >= 3 and parts[:2] == ["REMOTE#s1-p1", "REMOTE#s1-p2"]
    # ~50-token overlap: part 2 starts with the end of part 1
    last_unit = c["REMOTE#s1-p1"].text.split("\n\n")[-1]
    p2_body = c["REMOTE#s1-p2"].text.split("\n\n", 1)[1]
    assert p2_body.split("\n\n")[0].endswith(last_unit)  # overlap carried at the start of p2


def test_mixed_numbering_uses_heading_slugs(corpus):
    # "1. Laptops" + "Phones": not fully numbered → slug ids. "Phones" is tiny but a different
    # top-level section, so it is NOT merged into Laptops (merging stays within a section)
    c = by_id(corpus)
    assert {"IT#1-laptops", "IT#phones"} <= set(c) and "Android" not in c["IT#1-laptops"].text


def test_txt_pdf_docx(corpus):
    c = by_id(corpus)
    assert "Badges are returned" in c["NOTES#s1"].text
    assert "Fire drills are held every quarter" in c["SAFETY#s1"].text
    assert c["TRAVEL#per-diem"].text.startswith("Travel Rules > Per diem")
    assert "EUR 45" in c["TRAVEL#per-diem"].text
    assert not any(k.startswith("README") for k in c)


def test_generic_corpus_ids_stable_across_ingests(corpus):
    a, b = ingest(corpus, 120), ingest(corpus, 120)
    assert [x.chunk_id for x in a] == [x.chunk_id for x in b] and corpus_hash(a) == corpus_hash(b)


def test_duplicate_doc_ids_are_refused(corpus):
    (corpus / "leave-copy.md").write_text("---\npolicy id: HR-LEAVE\n---\n## Annual leave\n\nX\n")
    with pytest.raises(ValueError, match="duplicate chunk ids"):
        ingest(corpus)


def test_preamble_and_overview_heading_do_not_collide(tmp_path):
    # seen in the GitLab handbook (GL-035): intro text before the first heading AND a section
    # actually titled "Overview" both slugged to "#overview"
    d = tmp_path / "p"
    d.mkdir()
    (d / "x.md").write_text(
        "# X\n\nIntro text here.\n\n## Overview\n\nReal overview.\n\n## Other\n\nMore.\n"
    )
    ids = [c.chunk_id for c in ingest(d, split_tokens=120, min_tokens=1)]
    assert ids == ["X#overview", "X#overview-2", "X#other"]
