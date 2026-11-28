"""Part 2b adversarial tests: slug-style chunker edge cases and multi-corpus config/app routing.

Everything runs on tmp corpora with the conftest FakeEmbedder and a scripted fake LLM: no real
model, no network, no .env (the conftest autouse fixture blocks it).

Tests named `test_finding_*` document implementation bugs found while writing this file; they
are EXPECTED TO FAIL until the implementation is fixed (do not weaken them)."""

import textwrap

import pytest
import yaml
from fastapi.testclient import TestClient

from rag_bot import app as app_mod
from rag_bot import config
from rag_bot import index as index_mod
from rag_bot.ingest import (
    _split,
    _tail,
    corpus_hash,
    count_tokens,
    heading_slug,
    ingest,
    parse_doc,
)
from rag_bot.llm import Completion, LLMError

# 30 single-token words + "." = 31 tokens (>= min_tokens 25, so never merged)
FILLER = " ".join(f"w{i}" for i in range(30)) + "."


def _doc(tmp_path, text: str, name: str = "d.md", **kw):
    corpus = tmp_path / "corp"
    corpus.mkdir(exist_ok=True)
    p = corpus / name
    p.write_text(textwrap.dedent(text))
    return parse_doc(p, corpus, **kw)


def _ids(chunks):
    return [c.chunk_id for c in chunks]


def _body(chunk) -> str:
    """Chunk text without the "Title > Heading" prefix line."""
    return chunk.text.split("\n\n", 1)[1]


# =================================================================== chunker: heading slugs
def test_unicode_headings_give_stable_unique_ascii_ids(tmp_path):
    md = (
        f"# T\n\n## Política de viaje\n\n{FILLER}\n\n## 休暇\n\n{FILLER}\n\n"
        f"## 出張\n\n{FILLER}\n\n## Intro\n\n{FILLER}\n"
    )
    a, b = _doc(tmp_path, md), _doc(tmp_path, md)
    # "Política de viaje" → lowercase, every non [a-z0-9] run → "-" → "pol-tica-de-viaje"
    # "休暇" and "出張" have no [a-z0-9] at all → "section", then the dedupe suffix "-2"
    assert _ids(a) == ["D#pol-tica-de-viaje", "D#section", "D#section-2", "D#intro"]
    assert _ids(a) == _ids(b)  # determinism
    assert all(c.chunk_id.isascii() for c in a)
    assert a[1].section_title == "休暇"  # the display title keeps the original heading


def test_empty_heading_slug_falls_back_to_section():
    assert heading_slug("") == "section"
    assert heading_slug("!!!") == "section"
    assert heading_slug("  Leave & Time-Off  ") == "leave-time-off"


def test_repeated_heading_gets_numeric_suffix(tmp_path):
    md = f"# T\n\n## FAQ\n\n{FILLER}\n\n## FAQ\n\n{FILLER}\n\n## FAQ\n\n{FILLER}\n"
    assert _ids(_doc(tmp_path, md)) == ["D#faq", "D#faq-2", "D#faq-3"]


def test_finding_heading_that_slugs_to_a_dedupe_suffix_collides(tmp_path):
    # "Travel", "Travel", "Travel 2": the 2nd "travel" becomes "travel-2" (dedupe suffix),
    # and "Travel 2" slugs to "travel-2" as well → two chunks with the same id in ONE document.
    # ingest() then refuses the whole corpus with a misleading "two documents share a doc_id?".
    md = (
        f"# T\n\n## Travel\n\n{FILLER}\n\n## Travel\n\n{FILLER}\n\n"
        f"## Travel 2\n\n{FILLER}\n\n## Intro\n\n{FILLER}\n"
    )
    ids = _ids(_doc(tmp_path, md))
    assert len(ids) == len(set(ids)), f"duplicate chunk ids within one doc: {ids}"


def test_finding_empty_atx_heading_swallows_the_next_paragraph(tmp_path):
    # "##" on its own line: _HEADING's `\s+` crosses the newline, so the paragraph BELOW becomes
    # the heading text; it then has no body and is dropped. The paragraph vanishes from the index.
    md = f"# T\n\n## A\n\n{FILLER}\n\n##\n\nOrphan paragraph text here.\n\n## B\n\n{FILLER}\n"
    chunks = _doc(tmp_path, md)
    assert any("Orphan paragraph text here." in c.text for c in chunks), _ids(chunks)


def test_finding_hash_comment_inside_code_fence_is_treated_as_heading(tmp_path):
    # A shell comment inside a ``` fence is not a heading; the chunker makes it an H1, which
    # also re-parents every later section under it ("install-deps/other").
    md = (
        f"# T\n\n## Setup\n\n{FILLER}\n\n```bash\n# install deps\npip install x\n```\n\n"
        f"## Other\n\n{FILLER}\n"
    )
    chunks = _doc(tmp_path, md)
    assert _ids(chunks) == ["D#setup", "D#other"]
    assert "# install deps" in _body(chunks[0])  # the fence stays inside its section


def test_finding_heading_ending_in_hash_loses_the_hash(tmp_path):
    # closing-sequence stripping `\s*#*\s*$` also eats a literal '#' glued to the last word
    # (CommonMark only strips a closing sequence preceded by a space): "Using C#" → "Using C"
    chunks = _doc(tmp_path, f"# T\n\n## Using C#\n\n{FILLER}\n\n## Other\n\n{FILLER}\n")
    assert chunks[0].section_title == "Using C#"


def test_closing_hash_sequence_is_stripped(tmp_path):
    chunks = _doc(tmp_path, f"# T\n\n## Leave ##\n\n{FILLER}\n\n### C# usage ###\n\n{FILLER}\n")
    assert [c.section_title for c in chunks] == ["Leave", "C# usage"]
    assert _ids(chunks) == ["D#leave", "D#leave/c-usage"]


# =================================================================== chunker: -pN splits
# Sentence "Rule number {i} applies to every team member here." =
#   Rule number i applies to every team member here .  → 10 tokens
SENT = "Rule number {i} applies to every team member here."


def test_split_parts_overlap_exactly_at_the_limit(tmp_path):
    body = " ".join(SENT.format(i=i) for i in range(100))  # 100 × 10 = 1000 tokens, one para
    assert count_tokens(body) == 1000
    chunks = _doc(tmp_path, f"# T\n\n## 1. Rules\n\n{FILLER}\n\n## Big\n\n{body}\n")
    big = [c for c in chunks if c.chunk_id.startswith("D#big")]
    # packing: 35 sentences = 350 <= 350, 36 = 360 > 350 → 35 + 35 + 30 sentences → 3 parts
    assert _ids(big) == ["D#big-p1", "D#big-p2", "D#big-p3"]
    # tail: 5 sentences = 50 <= 50 (6 = 60 > 50) → overlap exactly 50 tokens
    # p1 = 350; p2 = 50 + 350 = 400 (= split + overlap, the boundary); p3 = 50 + 300 = 350
    assert [count_tokens(_body(c)) for c in big] == [350, 400, 350]
    for prev, cur in zip(big, big[1:], strict=False):
        carried = _tail(_body(prev), 50)
        assert count_tokens(carried) == 50 and _body(cur).startswith(carried)
    assert all(count_tokens(_body(c)) <= 350 + 50 for c in big)


def test_section_exactly_at_split_limit_is_not_split(tmp_path):
    body = " ".join(SENT.format(i=i) for i in range(35))  # 35 × 10 = 350 = split_tokens
    chunks = _doc(tmp_path, f"# T\n\n## Edge\n\n{body}\n\n## Other\n\n{FILLER}\n")
    assert _ids(chunks) == ["D#edge", "D#other"]  # <= 350 → no -pN suffix
    body2 = body + " One more."  # 350 + 3 = 353 > 350 → split
    assert _ids(_doc(tmp_path, f"# T\n\n## Edge\n\n{body2}\n\n## Other\n\n{FILLER}\n"))[0] == (
        "D#edge-p1"
    )


def test_overlap_never_exceeds_the_overlap_limit():
    # sentences of 8 tokens ("Sentence number i has some words here ."):
    # 6 × 8 = 48 <= 50, 7 × 8 = 56 > 50 → each carried tail is 48 tokens, never > 50
    text = " ".join(f"Sentence number {i} has some words here." for i in range(200))
    parts = _split(text, 350, 50)
    for prev, cur in zip(parts, parts[1:], strict=False):
        t = _tail(prev, 50)
        assert count_tokens(t) == 48 and cur.startswith(t)
    # 43 × 8 = 344 per part; 200 = 4 × 43 + 28 → [344, 48+344, 48+344, 48+344, 48+224]
    assert [count_tokens(p) for p in parts] == [344, 392, 392, 392, 272]


def test_single_2000_word_sentence_still_splits():
    text = " ".join(f"w{i}" for i in range(2000))  # no sentence boundary at all
    parts = _split(text, 350, 50)
    # (updated after the overlap / token-budget fixes) word windows are sized by TOKENS: 350
    # one-token words each; 2000 = 5 × 350 + 250 → 6 windows. Part 1 = 350; every later part =
    # 50 carried-over tokens + its window: 50 + 350 = 400 (×4), last 50 + 250 = 300
    assert [count_tokens(p) for p in parts] == [350, 400, 400, 400, 400, 300]
    assert all(count_tokens(p) <= 350 + 50 for p in parts)
    rebuilt = parts[0].split() + [w for p in parts[1:] for w in p.split()[50:]]  # drop overlaps
    assert rebuilt == text.split()  # no word lost, none duplicated beyond the overlap


def test_finding_no_overlap_between_word_window_parts():
    # docstring: "each later part starting with ~overlap tokens carried over from the previous
    # part". _tail() only carries whole sentences; a 244-token window is one "sentence" > 50, so
    # the carried tail is "" and consecutive parts of a long sentence share nothing.
    parts = _split(" ".join(f"w{i}" for i in range(2000)), 350, 50)
    assert parts[1].split()[0] != "w244", "part 2 starts exactly where part 1 ended: no overlap"


def test_finding_word_window_fallback_exceeds_limit_for_punctuated_words():
    # _units() assumes <= 1.43 tokens per word (step = 0.7 × limit). "a-b-N" is 5 tokens
    # (a - b - N), so a 244-word window is 244 × 5 = 1220 tokens, 3× over split + overlap = 400.
    text = " ".join(f"a-b-{i}" for i in range(1000))
    sizes = [count_tokens(p) for p in _split(text, 350, 50)]
    assert max(sizes) <= 400, sizes


# =================================================================== chunker: tiny-chunk merge
# t25: 24 words + "." = 25 tokens = min_tokens (not < 25 → stays its own chunk)
T25 = " ".join(f"w{i}" for i in range(24)) + "."


def test_tiny_chunk_merges_only_within_same_top_level_section(tmp_path):
    md = f"# T\n\n## A\n\n{FILLER}\n\n### A1\n\n{T25}\n\n### A2\n\nw1 w2 w3.\n\n## B\n\nTiny b.\n"
    chunks = _doc(tmp_path, md)
    # A1: 25 tokens, not < 25 → own chunk (boundary). A2: "w1 w2 w3." = 4 < 25 → merged into
    # the previous chunk (a/a1, same top level "A"). B: "Tiny b." = 3 < 25 but top level "B" != "A"
    # → NOT merged across sections, kept as its own small chunk.
    assert _ids(chunks) == ["D#a", "D#a/a1", "D#b"]
    assert "A2\n\nw1 w2 w3." in chunks[1].text  # sub-heading kept as context
    assert "Tiny b." not in chunks[1].text and _body(chunks[2]) == "Tiny b."


def test_tiny_chunk_never_merges_into_the_preamble_overview(tmp_path):
    chunks = _doc(tmp_path, "# T\n\nPreamble paragraph.\n\n## A\n\nTiny a.\n\n## B\n\nTiny b.\n")
    assert _ids(chunks) == ["D#overview", "D#a", "D#b"]
    assert _body(chunks[0]) == "Preamble paragraph."


# =================================================================== chunker: id style + overview
def test_numbered_vs_slug_style_selection(tmp_path):
    numbered = _doc(tmp_path, f"# T\n\n## 1. Scope\n\n{FILLER}\n\n## 2. Rules\n\n{FILLER}\n")
    assert _ids(numbered) == ["D#s1", "D#s2"]
    assert [c.section_title for c in numbered] == ["Scope", "Rules"]
    mixed = _doc(tmp_path, f"# T\n\n## 1. Scope\n\n{FILLER}\n\n## Rules\n\n{FILLER}\n")
    assert _ids(mixed) == ["D#1-scope", "D#rules"]  # one unnumbered heading → slug style
    dup = _doc(tmp_path, f"# T\n\n## 1. A\n\n{FILLER}\n\n## 1. B\n\n{FILLER}\n")
    assert _ids(dup) == ["D#1-a", "D#1-b"]  # duplicate numbers → slug style
    none = _doc(tmp_path, "Just a paragraph.\n\nAnother one.\n", name="plain.txt")
    assert _ids(none) == ["PLAIN#s1"]  # no headings → paragraph windows, numbered


def test_preamble_overview_reservation(tmp_path):
    # slug style: preamble → "overview"; a real "Overview" heading is pushed to "overview-2"
    with_pre = _doc(tmp_path, f"# T\n\nIntro.\n\n## Overview\n\n{FILLER}\n\n## Scope\n\n{FILLER}\n")
    assert _ids(with_pre) == ["D#overview", "D#overview-2", "D#scope"]
    no_pre = _doc(tmp_path, f"# T\n\n## Overview\n\n{FILLER}\n\n## Scope\n\n{FILLER}\n")
    assert _ids(no_pre) == ["D#overview", "D#scope"]
    numbered = _doc(tmp_path, f"# T\n\nIntro.\n\n## 1. Scope\n\n{FILLER}\n")
    assert _ids(numbered) == ["D#s0", "D#s1"]  # numbered style reserves s0


def test_finding_numbered_section_zero_collides_with_preamble(tmp_path):
    # numbered style reserves "s0" for the preamble, but a real "## 0. Overview" also maps to s0
    md = f"# T\n\nPreamble text.\n\n## 0. Overview\n\n{FILLER}\n\n## 1. Scope\n\n{FILLER}\n"
    ids = _ids(_doc(tmp_path, md))
    assert len(ids) == len(set(ids)), ids


# =================================================================== chunker: determinism
def _make_corpus(root):
    root.mkdir(parents=True)
    (root / "a.md").write_text(f"# Alpha\n\nIntro.\n\n## X\n\n{FILLER}\n\n### Y\n\nTiny.\n")
    (root / "b.md").write_text(f"# Beta\n\n## 1. One\n\n{FILLER}\n\n## 2. Two\n\n{FILLER}\n")
    long = " ".join(SENT.format(i=i) for i in range(100))
    (root / "c.md").write_text(f"# Gamma\n\n## Long\n\n{long}\n\n## Short\n\n{FILLER}\n")
    (root / "README.md").write_text("# not a policy\n")


def test_two_ingests_of_a_tmp_corpus_are_identical(tmp_path):
    _make_corpus(tmp_path / "one" / "policies")
    _make_corpus(tmp_path / "two" / "policies")
    a1 = ingest(tmp_path / "one" / "policies")
    a2 = ingest(tmp_path / "one" / "policies")
    b = ingest(tmp_path / "two" / "policies")
    assert a1 == a2  # same dir twice: every field identical
    assert a1 == b  # same content elsewhere: source_path is relative, so identical too
    assert corpus_hash(a1) == corpus_hash(a2) == corpus_hash(b)
    assert all(c.doc_id != "README" for c in a1)


# =================================================================== multi-corpus config / app
class FakeLLM:
    def __init__(self, raise_exc=None):
        self.raise_exc = raise_exc

    def complete(self, messages):
        if self.raise_exc:
            raise self.raise_exc
        return Completion("Scripted answer.", "fake-model", False)


@pytest.fixture
def two_corpora(tmp_path, monkeypatch, fake_embedder):
    """A private config.yaml with corpora alpha (default) and beta; FakeEmbedder for indexes."""
    for name, topic in (("alpha", "travel"), ("beta", "expense")):
        d = tmp_path / name
        d.mkdir()
        (d / f"{name}.md").write_text(
            f"---\ndoc_id: {name.upper()}-1\n---\n# {name} policy\n\n"
            f"## {topic.title()}\n\nThe {topic} rule applies to every team member here.\n"
        )
    cfg = {
        "default_corpus": "alpha",
        "corpora": {
            n: {
                "dir": n,
                "chunks_file": f"{n}.jsonl",
                "cache_dir": f"cache/{n}",
                "organization": "",
                "min_relevance": mr,
            }
            for n, mr in (("alpha", 0.11), ("beta", 0.22))
        },
        "llm": {"max_tokens": 10},
        "embedding": {"model": "fake", "revision": "0", "query_instruction": ""},
        "retrieval": {"rrf_k": 60, "split_tokens": 350, "overlap_tokens": 50, "min_tokens": 25},
        "default_profile": "baseline",
        "profiles": {
            "baseline": {
                "mode": "hybrid",
                "top_k": 2,
                "retrieval_gate": False,
                "citation_check": False,
            },
            "strict": {
                "mode": "hybrid",
                "top_k": 2,
                "retrieval_gate": True,
                "citation_check": False,
                "min_relevance": 0.9,
            },
        },
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg))
    monkeypatch.setenv("RAG_CONFIG", str(path))
    for k in ("CORPUS", "RAG_CORPUS_DIR", "RAG_CACHE_DIR"):
        monkeypatch.delenv(k, raising=False)
    real_build = index_mod.build_or_load
    monkeypatch.setattr(
        app_mod,
        "build_or_load",
        lambda c, strict=False: real_build(c, embedder=fake_embedder, strict=strict),
    )
    config._raw.cache_clear()  # _raw(None) is lru-cached and does not key on RAG_CONFIG
    yield tmp_path
    config._raw.cache_clear()


def _client(llm=None):
    return TestClient(app_mod.create_app(llm=llm or FakeLLM()))


Q = {"question": "What does the expense rule say?"}


@pytest.mark.parametrize(
    "method,url",
    [
        ("post", "/ask?corpus=nope"),
        ("get", "/corpus?corpus=nope"),
        ("get", "/config?corpus=nope"),
        ("post", "/c/nope/ask"),
        ("get", "/c/nope/corpus"),
        ("get", "/c/nope/config"),
        ("get", "/c/nope/health"),
        ("post", "/c/nope/ask?profile=baseline"),
    ],
)
def test_unknown_corpus_is_400_on_every_route_form(two_corpora, method, url):
    c = _client()
    r = c.post(url, json=Q) if method == "post" else c.get(url)
    assert r.status_code == 400 and "unknown corpus 'nope'" in r.json()["detail"]


def test_finding_health_query_form_ignores_unknown_corpus(two_corpora):
    # /corpus?corpus= and /config?corpus= honour the parameter; /health?corpus=nope silently
    # answers 200 for the DEFAULT corpus, so a monitor probing a typo'd corpus reports healthy.
    assert _client().get("/health?corpus=nope").status_code == 400


def test_path_prefix_and_query_param_agree(two_corpora):
    c = _client()
    q, p = c.post("/ask?corpus=beta", json=Q), c.post("/c/beta/ask", json=Q)
    assert q.status_code == p.status_code == 200
    for key in ("corpus", "corpus_hash", "retrieved", "answer", "config"):
        assert q.json()[key] == p.json()[key]
    assert q.json()["corpus"] == "beta"
    assert {h["doc_id"] for h in q.json()["retrieved"]} == {"BETA-1"}
    assert c.get("/corpus?corpus=beta").json() == c.get("/c/beta/corpus").json()
    assert c.get("/config?corpus=beta").json() == c.get("/c/beta/config").json()
    default = c.post("/ask", json=Q).json()
    assert default["corpus"] == "alpha" and default["corpus_hash"] != q.json()["corpus_hash"]


def test_two_identical_requests_identical_responses(two_corpora):
    c = _client()
    runs = [c.post("/c/beta/ask", json=Q).json() for _ in range(2)]
    for r in runs:
        r.pop("timings_ms")  # wall-clock, legitimately differs
    assert runs[0] == runs[1]


def test_llm_error_on_non_default_corpus_is_502_on_both_forms(two_corpora):
    c = _client(FakeLLM(raise_exc=LLMError("upstream down")))
    assert c.post("/ask?corpus=beta", json=Q).status_code == 502
    assert c.post("/c/beta/ask", json=Q).status_code == 502


def test_env_corpus_sets_the_default(two_corpora, monkeypatch):
    monkeypatch.setenv("CORPUS", "beta")
    assert config.default_corpus() == "beta" and config.load()["corpus"] == "beta"
    c = _client()
    assert c.get("/health").json()["default_corpus"] == "beta"
    assert c.post("/ask", json=Q).json()["corpus"] == "beta"
    assert c.get("/c/alpha/corpus").json()["corpus"] == "alpha"  # others still reachable


def test_env_corpus_unknown_fails_loudly(two_corpora, monkeypatch):
    monkeypatch.setenv("CORPUS", "nope")
    with pytest.raises(KeyError, match="unknown corpus 'nope'"):
        config.load()


def test_rag_corpus_dir_applies_only_to_the_default_corpus(two_corpora, monkeypatch):
    other = two_corpora / "elsewhere"
    monkeypatch.setenv("RAG_CORPUS_DIR", str(other))
    monkeypatch.setenv("RAG_CACHE_DIR", str(two_corpora / "envcache"))
    assert config.load(corpus="alpha")["corpus_dir"] == other.resolve()
    assert config.load(corpus="alpha")["cache_dir"] == (two_corpora / "envcache").resolve()
    assert config.load(corpus="beta")["corpus_dir"] == (two_corpora / "beta").resolve()
    assert config.load(corpus="beta")["cache_dir"] == (two_corpora / "cache/beta").resolve()
    monkeypatch.setenv("CORPUS", "beta")  # the override follows the default
    assert config.load(corpus="beta")["corpus_dir"] == other.resolve()
    assert config.load(corpus="alpha")["corpus_dir"] == (two_corpora / "alpha").resolve()


def test_profile_min_relevance_override_vs_corpus_value(two_corpora):
    alpha, beta = config.load(corpus="alpha"), config.load(corpus="beta")
    assert config.profile("baseline", alpha).min_relevance == 0.11  # corpus value
    assert config.profile("baseline", beta).min_relevance == 0.22
    assert config.profile("strict", alpha).min_relevance == 0.9  # profile override wins
    assert config.profile("strict", beta).min_relevance == 0.9
    c = _client()
    assert c.get("/c/beta/config").json()["profile"]["min_relevance"] == 0.22
    assert c.get("/config?corpus=alpha&profile=strict").json()["profile"]["min_relevance"] == 0.9


def test_unknown_profile_is_400_on_non_default_corpus(two_corpora):
    c = _client()
    assert c.post("/c/beta/ask?profile=nope", json=Q).status_code == 400
    assert c.get("/config?corpus=beta&profile=nope").status_code == 400
