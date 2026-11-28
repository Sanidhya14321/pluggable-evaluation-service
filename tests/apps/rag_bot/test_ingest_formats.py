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
    assert c["HR-LEAVE#s1"].text.startswith("Leave Handbook — Annual leave")
    assert c["HR-LEAVE#s2"].text.startswith("Leave Handbook — Special leave › Bereavement")
    assert c["HR-LEAVE#s2"].owner == "People Team" and "Five paid days" in c["HR-LEAVE#s2"].text
    assert "HR-LEAVE#s3" in c  # Jury duty; the empty "Special leave" parent emits no chunk


def test_filename_id_section_style_and_preamble(corpus):
    c = by_id(corpus)
    assert c["CODE-OF-ETHICS#s1"].section_title == "Gifts"
    assert c["CODE-OF-ETHICS#s0"].text.endswith("Applies to everyone.")  # preamble → Overview


def test_long_section_is_split_with_letter_suffixes(corpus):
    parts = sorted(k for k in by_id(corpus) if k.startswith("REMOTE#s1"))
    assert len(parts) >= 3 and parts[:2] == ["REMOTE#s1a", "REMOTE#s1b"]


def test_mixed_numbering_falls_back_to_sequential(corpus):
    assert {"IT#s1", "IT#s2"} <= set(by_id(corpus))


def test_txt_pdf_docx(corpus):
    c = by_id(corpus)
    assert "Badges are returned" in c["NOTES#s1"].text
    assert "Fire drills are held every quarter" in c["SAFETY#s1"].text
    assert (
        c["TRAVEL#s1"].text.startswith("Travel Rules — Per diem")
        and "EUR 45" in c["TRAVEL#s1"].text
    )
    assert not any(k.startswith("README") for k in c)


def test_generic_corpus_ids_stable_across_ingests(corpus):
    a, b = ingest(corpus, 120), ingest(corpus, 120)
    assert [x.chunk_id for x in a] == [x.chunk_id for x in b] and corpus_hash(a) == corpus_hash(b)


def test_duplicate_doc_ids_are_refused(corpus):
    (corpus / "leave-copy.md").write_text("---\npolicy id: HR-LEAVE\n---\n## Annual leave\n\nX\n")
    with pytest.raises(ValueError, match="duplicate chunk ids"):
        ingest(corpus)
