"""Part 2b adversarial tests for scripts/: fetch_real_corpus.normalise(), rag_eval's determinism
diff (verdict_key / finish) and auto_review.check_case / --apply. Offline: no network, no LLM,
no bot process, no writes outside tmp_path.

Tests named `test_finding_*` document implementation bugs; they are EXPECTED TO FAIL until fixed."""

import copy
import hashlib
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from evalcore import testsets
from evalcore.models import Case, TestSet

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fr = _load("fetch_real_adv", "data/fetch_real_corpus.py")
re_ = _load("rag_eval_adv", "eval/rag_eval.py")
ar = _load("auto_review_adv", "testsets/auto_review.py")


def norm(raw: str) -> str:
    return fr.normalise(raw)[1]


# =================================================================== normalise()
def test_nested_shortcodes_keep_both_titles_and_all_content():
    raw = (
        '{{% details summary="Outer" %}}\nA\n{{% alert title="Inner" %}}\nB\n'
        "{{% /alert %}}\nC\n{{% /details %}}\n"
    )
    assert norm(raw) == "**Outer**\n\nA\n\n**Inner**\n\nB\n\nC\n"


def test_finding_shortcode_inside_shortcode_attribute_leaves_debris():
    # the non-greedy {{< … >}} match ends at the INNER ">}}", leaving `" >}}` in the text
    out = norm('{{< tab name="{{< x >}}" >}}\nBody\n{{< /tab >}}\n')
    assert ">}}" not in out and "Body" in out, repr(out)


def test_finding_pipe_inside_inline_code_breaks_table_columns():
    # `a | b` is one cell (CommonMark: pipes inside code spans still need escaping, but GitHub/
    # Hugo docs write them this way); the split pairs "Meaning" with "b`" and drops "pipe".
    raw = "| Cmd | Meaning |\n|---|---|\n| `a | b` | pipe |\n| `ls` | list |\n"
    out = norm(raw)
    assert "Cmd: `ls`; Meaning: list" in out  # an ordinary row is fine
    assert "Meaning: pipe" in out, repr(out)


def test_finding_html_table_colspan_misaligns_labels():
    # "Basic" spans Plan+Days, so 100% belongs to Pay; colspan is ignored → "Days: 100%"
    raw = (
        "<table><tr><th>Plan</th><th>Days</th><th>Pay</th></tr>"
        '<tr><td colspan="2">Basic</td><td>100%</td></tr>'
        "<tr><td>Plus</td><td>10</td><td>80%</td></tr></table>"
    )
    out = norm(raw)
    assert "Plan: Plus; Days: 10; Pay: 80%" in out  # rows without colspan are fine
    assert "Pay: 100%" in out and "Days: 100%" not in out, repr(out)


def test_headings_with_trailing_hashes_survive_normalise_and_ingest(tmp_path, monkeypatch):
    # normalise() leaves closing #s alone; the chunker strips them when parsing headings
    out = norm("## Leave ##\n\nText.\n\n### C# usage ###\n\nMore.\n")
    assert out == "## Leave ##\n\nText.\n\n### C# usage ###\n\nMore.\n"
    monkeypatch.syspath_prepend(str(ROOT / "apps" / "rag_bot"))
    from rag_bot.ingest import parse_doc

    (tmp_path / "c").mkdir()
    filler = " ".join(f"w{i}" for i in range(30)) + "."  # 31 tokens >= min_tokens: no merge
    (tmp_path / "c" / "x.md").write_text("# T\n\n" + out.replace("More.", filler))
    assert [c.section_title for c in parse_doc(tmp_path / "c" / "x.md", tmp_path / "c")] == [
        "Leave",
        "C# usage",
    ]


def test_known_liquid_tags_removed():
    raw = "A {% data reusables.x %} B\n{%- note -%}Careful{%- endnote -%}\n{% octicon x %}C\n"
    assert norm(raw) == "A  B\nCareful\nC\n"


def test_finding_liquid_ifversion_else_concatenates_both_branches():
    # both version branches are kept and glued together: "FreePaid" (a word that is in neither)
    out = norm("{% ifversion fpt %}Free{% else %}Paid{% endif %}\n")
    assert "FreePaid" not in out, repr(out)


def test_finding_unlisted_liquid_tags_leak_into_corpus():
    # only a fixed list of tags is stripped; {% comment %} bodies (hidden text) and {% if %} /
    # {% link %} syntax survive into the indexed policy text
    out = norm("{% comment %}internal{% endcomment %}\n{% if x %}y{% endif %}\n{% link /a %}\n")
    assert "{%" not in out and "internal" not in out, repr(out)


def test_normalise_is_deterministic():
    raw = "| A | B |\n|---|---|\n| 1 | 2 |\n\n<b>x</b> [l](u) &amp;\n"
    assert [norm(raw) for _ in range(2)] == [norm(raw)] * 2


@pytest.mark.parametrize(
    "raw",
    [
        "## A\n\nText with [a link](http://x) and <b>bold</b>.\n",
        "| A | B |\n|---|---|\n| 1 | 2 |\n",
        '{{% details summary="S" %}}\nBody\n{{% /details %}}\n',
        "<table><tr><th>H</th></tr><tr><td>v</td></tr></table>\n",
    ],
)
def test_normalise_idempotent_on_ordinary_markup(raw):
    once = norm(raw)
    assert norm(once) == once


@pytest.mark.parametrize(
    "raw,once,twice",
    [
        # html.unescape runs LAST, so escaped markup becomes live markup for the next pass
        ("Use &lt;br&gt; tags.\n", "Use <br> tags.\n", "Use\n tags.\n"),
        ("R&amp;amp;D\n", "R&amp;D\n", "R&D\n"),
        ("x &#123;&#123;% toc %&#125;&#125; y\n", "x {{% toc %}} y\n", "x  y\n"),
    ],
)
def test_normalise_is_NOT_idempotent_on_escaped_markup(raw, once, twice):
    # FINDING (documented, not a guarantee): normalise(normalise(x)) != normalise(x) when the
    # source contains HTML-escaped markup. build() normalises once from the raw clone, so the
    # committed corpus is reproducible, but re-normalising committed output would change it.
    assert norm(raw) == once
    assert norm(once) == twice and twice != once


# =================================================================== rag_eval verdict_key / finish
def _r(check, case_id, status, value, reason="r"):
    return {"check": check, "case_id": case_id, "status": status, "value": value, "reason": reason}


def _rep(results, rid="run1"):
    return {
        "run": {
            "id": rid,
            "testset_name": "rag/policies",
            "testset_version": 1,
            "testset_checksum": "a" * 64,
            "seed": 42,
            "plugin_version": "0.1.0",
        },
        "certified": True,
        "decision_reason": "all required checks pass",
        "metrics": {"latency_ms": {"p50": 100.0, "p95": 200.0}},
        "checks": [],
        "results": results,
    }


BASE = [
    _r("mrr", "q01", "pass", 1.0, "gold at rank 1"),
    _r("context_recall", "q27", "na", None, "unanswerable question: no gold chunks"),
    _r("latency_p95_ms", None, "pass", 900.0, "p95 900 <= 3000"),
]


def _finish(tmp_path, monkeypatch, a, b, expect=None, exits=(0, 1, 0)):
    monkeypatch.setattr(re_, "ROOT", tmp_path)  # finish() prints out.relative_to(ROOT)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    reps = [copy.deepcopy(r) for r in (a, _rep([]), b)]
    for r, rid in zip(reps, ("run-baseline", "run-naive", "run-rerun"), strict=True):
        r["run"]["id"] = rid  # real runs always get distinct ids (rag_eval now rejects repeats)
    runs = [
        {"name": n, "cmd": f"run {n}", "exit": e, "report": r}
        for n, e, r in zip(("baseline", "naive", "baseline_rerun"), exits, reps, strict=True)
    ]
    with pytest.raises(SystemExit) as ei:
        re_.finish(SimpleNamespace(corpus="synthetic", expect=expect), "rag/policies", out, runs)
    return ei.value.code, (out / "summary.md").read_text()


def test_verdict_key_excludes_latency_and_keeps_na_value_none():
    key = re_.verdict_key(_rep(BASE))
    assert key == {  # keyed by (check, case) since the positional-diff fix
        ("mrr", "q01"): ("pass", 1.0, "gold at rank 1"),
        ("context_recall", "q27"): ("na", None, "unanswerable question: no gold chunks"),
    }
    assert key[("context_recall", "q27")][1] is None  # NA stays None, never 0
    assert re_.verdict_key(_rep(BASE)) == re_.verdict_key(copy.deepcopy(_rep(BASE)))


def test_identical_reports_are_identical(tmp_path, monkeypatch):
    code, md = _finish(tmp_path, monkeypatch, _rep(BASE), _rep(copy.deepcopy(BASE), "run2"))
    assert code == 0 and "identical status, value and reason" in md


def test_changed_non_latency_status_is_detected(tmp_path, monkeypatch):
    b = copy.deepcopy(BASE)
    b[0]["status"] = "fail"
    code, md = _finish(tmp_path, monkeypatch, _rep(BASE), _rep(b))
    assert code == 1 and "**1 differences**" in md and "'fail'" in md


def test_changed_value_with_same_status_is_detected(tmp_path, monkeypatch):
    b = copy.deepcopy(BASE)
    b[0]["value"] = 0.5
    code, _ = _finish(tmp_path, monkeypatch, _rep(BASE), _rep(b))
    assert code == 1


def test_na_flipping_to_error_is_detected(tmp_path, monkeypatch):
    b = copy.deepcopy(BASE)
    b[1].update(status="error", reason="ZeroDivisionError")
    code, _ = _finish(tmp_path, monkeypatch, _rep(BASE), _rep(b))
    assert code == 1


def test_latency_only_change_is_not_a_difference(tmp_path, monkeypatch):
    b = copy.deepcopy(BASE)
    b[2].update(status="fail", value=3000.5, reason="p95 3000.5 > 3000")  # even the gate flips
    code, md = _finish(tmp_path, monkeypatch, _rep(BASE), _rep(b))
    assert code == 0 and "identical status" in md


def test_latency_threshold_boundary_value_is_still_excluded(tmp_path, monkeypatch):
    b = copy.deepcopy(BASE)
    b[2]["value"] = 3000.0  # exactly the threshold: still a latency result → ignored
    assert _finish(tmp_path, monkeypatch, _rep(BASE), _rep(b))[0] == 0


def test_extra_result_in_rerun_is_not_identical(tmp_path, monkeypatch):
    b = [*copy.deepcopy(BASE), _r("mrr", "q02", "pass", 1.0)]
    code, _ = _finish(tmp_path, monkeypatch, _rep(BASE), _rep(b))
    assert code == 1  # zip() hides the extra row; the length check catches it


def test_finding_length_mismatch_summary_claims_zero_differences(tmp_path, monkeypatch):
    # not identical (exit 1) but diffs == [] → summary.md says "**0 differences**", which
    # reads as a pass to a human skimming it
    b = [*copy.deepcopy(BASE), _r("mrr", "q02", "pass", 1.0)]
    _, md = _finish(tmp_path, monkeypatch, _rep(BASE), _rep(b))
    assert "**0 differences**" not in md


def test_expect_mismatch_fails_even_when_identical(tmp_path, monkeypatch):
    a, b = _rep(BASE), _rep(copy.deepcopy(BASE))
    ok = _finish(tmp_path, monkeypatch, a, b, expect="baseline=0,naive=1", exits=(0, 1, 0))
    bad = _finish(tmp_path, monkeypatch, a, b, expect="baseline=0,naive=1", exits=(0, 0, 0))
    assert ok[0] == 0 and bad[0] == 1


def test_crashed_run_without_report_never_exits_zero(tmp_path, monkeypatch):
    # a run whose evalcore process crashed writes no JSON → report None. Whatever finish() does,
    # it must not report success (exit 0).
    monkeypatch.setattr(re_, "ROOT", tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    runs = [
        {"name": "baseline", "cmd": "x", "exit": 2, "report": None},
        {"name": "naive", "cmd": "x", "exit": 1, "report": _rep([])},
        {"name": "baseline_rerun", "cmd": "x", "exit": 0, "report": _rep(BASE)},
    ]
    try:
        re_.finish(SimpleNamespace(corpus="synthetic", expect=None), "s", out, runs)
    except SystemExit as e:
        assert e.code != 0
    except Exception:
        pass  # a traceback exits the script with 1: acceptable, not "certified identical"
    else:
        pytest.fail("finish() returned normally")


# =================================================================== auto_review.check_case
CHUNKS = {
    "GL-001#a": "T > A\n\nBook flights at least 21 days in advance.",
    "GH-009#b": "T > B\n\nA User must be at least 13 years of age.",
}
CORPUS_LOWER = "\n".join(CHUNKS.values()).lower()


def _case(cid="c1", **exp):
    return Case(id=cid, input={"question": "q"}, expected=exp)


def _check(case):
    return ar.check_case(case, CHUNKS, CORPUS_LOWER)


def test_answerable_case_with_proven_label_passes():
    c = _case(
        answerable=True,
        gold_chunk_ids=["GL-001#a"],
        key_facts=["twenty-one days | 3 weeks"],  # "twenty-one" normalises to "21"
        source_quote={"GL-001#a": "Book flights at least 21 days in advance."},
    )
    assert _check(c) == []
    assert _check(c) == _check(c)  # deterministic


def test_key_fact_not_in_gold_text_fails():
    c = _case(answerable=True, gold_chunk_ids=["GL-001#a"], key_facts=["14 days"])
    assert _check(c) == ["key fact '14 days' is not in the gold chunk text"]


def test_key_fact_present_only_in_a_non_gold_chunk_fails():
    # "13 years" is in GH-009#b, but the gold chunk is GL-001#a
    c = _case(answerable=True, gold_chunk_ids=["GL-001#a"], key_facts=["13 years"])
    assert _check(c) == ["key fact '13 years' is not in the gold chunk text"]


def test_key_fact_substring_of_a_number_is_not_found():
    # "1 days" must not match inside "21 days" (word-boundary rule)
    c = _case(answerable=True, gold_chunk_ids=["GL-001#a"], key_facts=["1 days"])
    assert _check(c) == ["key fact '1 days' is not in the gold chunk text"]


@pytest.mark.parametrize(
    "quote",
    [
        "book flights at least 21 days in advance.",  # case differs
        "Book  flights at least 21 days in advance.",  # double space
        "Book flights at least twenty-one days in advance.",  # paraphrased number
    ],
)
def test_quote_not_verbatim_fails(quote):
    c = _case(
        answerable=True,
        gold_chunk_ids=["GL-001#a"],
        key_facts=["21 days"],
        source_quote={"GL-001#a": quote},
    )
    assert _check(c) == ["source_quote not verbatim in GL-001#a"]


def test_finding_quote_for_a_nonexistent_non_gold_chunk_passes_silently():
    # source_quote keyed by a chunk id that exists nowhere: `if g in chunks and …` skips it,
    # so an unverifiable quote is approved
    c = _case(
        answerable=True,
        gold_chunk_ids=["GL-001#a"],
        key_facts=["21 days"],
        source_quote={"GL-999#zzz": "anything at all"},
    )
    assert _check(c) != []


def test_missing_gold_chunk_fails():
    c = _case(answerable=True, gold_chunk_ids=["GL-001#nope"], key_facts=["21 days"])
    probs = _check(c)
    assert "gold chunk GL-001#nope does not exist" in probs
    assert "key fact '21 days' is not in the gold chunk text" in probs


def test_unanswerable_with_term_present_in_corpus_fails():
    c = _case(answerable=False, gold_chunk_ids=[], key_facts=[], verified_absent_terms=["FLIGHTS"])
    assert _check(c) == ["'unanswerable' but the corpus mentions 'FLIGHTS'"]  # case-insensitive


def test_unanswerable_with_truly_absent_terms_passes():
    c = _case(answerable=False, verified_absent_terms=["parking", "pet insurance"])
    assert _check(c) == []


def test_unanswerable_without_absent_terms_has_nothing_to_check():
    # the "NA" path: no terms listed → no corpus check applies, and no problem is invented
    assert _check(_case(answerable=False)) == []


def test_unanswerable_with_gold_or_facts_fails():
    c = _case(answerable=False, gold_chunk_ids=["GL-001#a"], key_facts=[])
    assert _check(c) == ["unanswerable but has gold chunks or key facts"]


# =================================================================== auto_review main / --apply
@pytest.fixture
def published_root(tmp_path, monkeypatch):
    root = tmp_path / "testsets"
    monkeypatch.setenv("EVAL_TESTSETS_DIR", str(root))
    case = _case(
        "q1", answerable=True, gold_chunk_ids=["GL-001#a"], key_facts=["21 days"]
    ).model_copy(update={"source": "human"})
    testsets.save_draft(TestSet(name="rag/t", plugin="rag", cases=[case]))
    testsets.review("rag/t", all_cases=True, by="tester")
    testsets.publish("rag/t")
    chunks = tmp_path / "chunks.jsonl"
    chunks.write_text('{"chunk_id": "GL-001#a", "text": "Book flights at least 21 days."}\n')
    return root, chunks


def _main(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["auto_review.py", *argv])
    with pytest.raises(SystemExit) as ei:
        ar.main()
    return ei.value.code


def test_apply_on_published_set_is_refused(published_root, monkeypatch):
    root, chunks = published_root
    v1 = root / "rag" / "t" / "v1.json"
    before = hashlib.sha256(v1.read_bytes()).hexdigest()
    monkeypatch.setattr(ar.testsets, "review", lambda *a, **k: pytest.fail("review() called"))
    code = _main(monkeypatch, "rag/t", "--chunks", str(chunks), "--version", "latest", "--apply")
    assert code == "--apply only applies to drafts (published sets are immutable)"  # exit 1
    assert hashlib.sha256(v1.read_bytes()).hexdigest() == before
    assert not (root / "rag" / "t" / "draft.json").exists()


def test_audit_of_published_set_without_apply_is_read_only(published_root, monkeypatch):
    root, chunks = published_root
    monkeypatch.setattr(ar.testsets, "review", lambda *a, **k: pytest.fail("review() called"))
    assert _main(monkeypatch, "rag/t", "--chunks", str(chunks), "--version", "1") == 0


def test_audit_fails_when_a_case_fails(published_root, monkeypatch, capsys):
    _, chunks = published_root
    chunks.write_text('{"chunk_id": "GL-001#a", "text": "Book flights at least 14 days."}\n')
    assert _main(monkeypatch, "rag/t", "--chunks", str(chunks), "--version", "latest") == 1
    assert "FAIL q1: key fact '21 days' is not in the gold chunk text" in capsys.readouterr().out
