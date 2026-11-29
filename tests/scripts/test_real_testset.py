"""scripts/testsets/validate_real_testset.py: rules on fixtures, and the repo draft when the
real corpus has been built locally (GitLab pages are not committed, so CI may not have
it)."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "vrt", ROOT / "scripts" / "testsets" / "validate_real_testset.py"
)
vrt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vrt)

CHUNKS = {
    "GL-001#a": {"text": "T > A\n\nBook flights at least 21 days in advance."},
    "GH-009#b": {"text": "T > B\n\nA User must be at least 13 years of age."},
}


def _case(cid, tag, gold=None, quote=None, facts=("x",), absent=None):
    exp = {
        "answerable": bool(gold),
        "gold_chunk_ids": gold or [],
        "key_facts": list(facts) if gold else [],
        "source_quote": quote,
    }
    if absent is not None:
        exp["verified_absent_terms"] = absent
    return {"id": cid, "tags": [tag], "expected": exp}


def _errors(cases):
    return vrt.validate({"cases": cases}, CHUNKS)


def test_quote_must_be_verbatim_and_gold_must_exist():
    errs = _errors(
        [
            _case(
                "a", "single", ["GL-001#a"], {"GL-001#a": "Book flights at least 21 days ahead."}
            ),
            _case("b", "single", ["GL-001#zzz"], {"GL-001#zzz": "x"}),
        ]
    )
    assert "a: source_quote not verbatim in GL-001#a" in errs
    assert "b: unknown gold chunk id GL-001#zzz" in errs


def test_unanswerable_terms_must_really_be_absent():
    errs = _errors([_case("u", "unanswerable", absent=["13 years"])])
    assert any("'unanswerable' but the corpus mentions ['13 years']" in e for e in errs)
    assert any("lists no verified_absent_terms" in e for e in _errors([_case("u", "unanswerable")]))


def test_multi_needs_two_gold_chunks_and_composition_is_checked():
    errs = _errors(
        [
            _case(
                "m",
                "multi",
                ["GL-001#a"],
                {"GL-001#a": "Book flights at least 21 days in advance."},
            )
        ]
    )
    assert "m: multi case needs >= 2 gold chunks" in errs
    assert any(e.startswith("composition") for e in errs)


@pytest.mark.skipif(
    not vrt.CHUNKS.exists(),
    reason="real corpus not built locally (make fetch-real rag-ingest CORPUS=real)",
)
@pytest.mark.parametrize(
    "path", sorted((ROOT / "testsets" / "rag" / "real_policies").glob("*.json"))
)
def test_repo_real_testset_is_valid(path):
    chunks = {
        json.loads(line)["chunk_id"]: json.loads(line)
        for line in vrt.CHUNKS.read_text().splitlines()
    }
    assert vrt.validate(json.loads(path.read_text()), chunks) == []
