import hashlib
import json
import os
import stat

import pytest

from evalcore import testsets
from evalcore.models import Case, TestSet


def _cases():
    return [
        Case(id="a", input={"q": 1}, expected={"y": 2}),
        Case(id="b", input={"q": 3}),
    ]


def _reviewed(cases, by="alice"):
    return [
        c.model_copy(
            update={"reviewed": True, "reviewed_by": by, "reviewed_hash": testsets.case_hash(c)}
        )
        for c in cases
    ]


def test_checksum_matches_hand_built_canonical_form():
    payload = json.dumps(
        [
            c.model_dump(mode="json", exclude={"reviewed", "reviewed_by", "reviewed_hash"})
            for c in _cases()
        ],
        sort_keys=True,
        separators=(",", ":"),
    )
    assert testsets.checksum(_cases()) == hashlib.sha256(payload.encode()).hexdigest()


def test_checksum_stable_across_key_order_but_not_content():
    c1 = [Case(id="a", input={"p": 1, "q": 2}, expected={"x": 1, "y": 2})]
    c2 = [Case(id="a", expected={"y": 2, "x": 1}, input={"q": 2, "p": 1})]
    c3 = [Case(id="a", input={"q": 2, "p": 9}, expected={"x": 1, "y": 2})]
    assert testsets.checksum(c1) == testsets.checksum(c2)
    assert testsets.checksum(c1) != testsets.checksum(c3)


def test_checksum_excludes_reviewer_metadata():
    raw = [Case(id="a", input={"q": 1})]
    done = _reviewed(raw)
    assert testsets.checksum(raw) == testsets.checksum(done)


def test_publish_refused_when_unreviewed(ts_root):
    cases = _reviewed(_cases())
    cases[1] = cases[1].model_copy(update={"reviewed": False, "source": "llm"})
    testsets.save_draft(TestSet(name="s", plugin="p", cases=cases), ts_root)
    with pytest.raises(testsets.UnreviewedCasesError, match=r"\['b'\]"):
        testsets.publish("s", ts_root)
    assert testsets.published_versions("s", ts_root) == []


def test_review_records_reviewer_then_publish_is_read_only(ts_root):
    testsets.save_draft(TestSet(name="s", plugin="p", cases=_cases()), ts_root)
    testsets.review("s", ["a"], by="alice", root=ts_root)
    with pytest.raises(testsets.UnreviewedCasesError):
        testsets.publish("s", ts_root)
    ts = testsets.review("s", all_cases=True, by="bob", root=ts_root)
    assert [c.reviewed_by for c in ts.cases] == ["bob", "bob"]
    ts = testsets.publish("s", ts_root)
    assert (ts.version, ts.status) == (1, "published")
    assert not os.stat(ts_root / "s" / "v1.json").st_mode & stat.S_IWUSR
    assert not testsets.has_draft("s", ts_root)


def test_review_requires_reviewer_and_known_ids(ts_root):
    testsets.save_draft(TestSet(name="s", plugin="p", cases=_cases()), ts_root)
    with pytest.raises(testsets.TestSetError):
        testsets.review("s", ["a"], by="", root=ts_root)
    with pytest.raises(testsets.TestSetError, match="unknown"):
        testsets.review("s", ["zzz"], by="alice", root=ts_root)


def test_edit_after_publish_creates_v2_and_v1_is_unchanged(ts_root, publish_set):
    v1 = publish_set("s", "p", _cases())
    v1_bytes = (ts_root / "s" / "v1.json").read_bytes()
    draft = testsets.fork("s", ts_root)
    assert draft.parent_version == 1 and draft.status == "draft"
    draft.cases.append(Case(id="c", source="llm"))
    testsets.save_draft(draft, ts_root)
    with pytest.raises(testsets.UnreviewedCasesError, match=r"\['c'\]"):
        testsets.publish("s", ts_root)
    testsets.review("s", ["c"], by="alice", root=ts_root)
    v2 = testsets.publish("s", ts_root)
    assert v2.version == 2 and v2.checksum != v1.checksum
    assert (ts_root / "s" / "v1.json").read_bytes() == v1_bytes
    assert testsets.load_published("s", 1, ts_root).checksum == v1.checksum
    assert testsets.load_published("s", "latest", ts_root).version == 2


def test_published_set_cannot_be_saved_as_draft(ts_root, publish_set):
    v1 = publish_set("s", "p", _cases())
    with pytest.raises(testsets.TestSetError, match="immutable"):
        testsets.save_draft(v1, ts_root)


def test_republishing_identical_content_is_refused(ts_root, publish_set):
    publish_set("s", "p", _cases())
    testsets.fork("s", ts_root)
    with pytest.raises(testsets.TestSetError, match="identical"):
        testsets.publish("s", ts_root)


def test_tampered_file_is_detected_on_load(ts_root, publish_set):
    publish_set("s", "p", _cases())
    path = ts_root / "s" / "v1.json"
    path.chmod(0o644)
    data = json.loads(path.read_text())
    data["cases"][0]["expected"]["y"] = 999
    path.write_text(json.dumps(data))
    with pytest.raises(testsets.TamperedTestSetError, match="checksum mismatch"):
        testsets.load_published("s", 1, ts_root)


def test_empty_and_duplicate_sets_cannot_be_published(ts_root):
    testsets.save_draft(TestSet(name="s", plugin="p", cases=[]), ts_root)
    with pytest.raises(testsets.TestSetError, match="empty"):
        testsets.publish("s", ts_root)
    dup = _reviewed([Case(id="a"), Case(id="a")])
    testsets.save_draft(TestSet(name="s", plugin="p", cases=dup), ts_root)
    with pytest.raises(testsets.TestSetError, match="duplicate"):
        testsets.publish("s", ts_root)


def test_parse_ref():
    assert testsets.parse_ref("echo") == ("echo", "latest")
    assert testsets.parse_ref("echo@2") == ("echo", "2")
    assert testsets.parse_ref("echo@v2") == ("echo", "v2")


def test_editing_a_reviewed_case_in_a_fork_requires_re_review(ts_root, publish_set):
    publish_set("s", "p", _cases())
    draft = testsets.fork("s", ts_root)
    assert all(testsets.is_reviewed(c) for c in draft.cases)  # unchanged cases stay reviewed
    edited = draft.cases[0].model_copy(update={"expected": {"y": 999}})  # reviewed=True kept
    testsets.save_draft(draft.model_copy(update={"cases": [edited, draft.cases[1]]}), ts_root)
    with pytest.raises(testsets.UnreviewedCasesError, match="edited after review"):
        testsets.publish("s", ts_root)
    testsets.review("s", ["a"], by="bob", root=ts_root)
    assert testsets.publish("s", ts_root).version == 2


def test_reviewed_flag_without_hash_is_not_enough(ts_root):
    forged = [c.model_copy(update={"reviewed": True, "reviewed_by": "x"}) for c in _cases()]
    testsets.save_draft(TestSet(name="s", plugin="p", cases=forged), ts_root)
    with pytest.raises(testsets.UnreviewedCasesError):
        testsets.publish("s", ts_root)


def test_file_claiming_another_version_is_rejected(ts_root, publish_set):
    publish_set("s", "p", _cases())
    src = ts_root / "s" / "v1.json"
    data = json.loads(src.read_text())
    (ts_root / "s" / "v2.json").write_text(json.dumps(data))  # copy of v1 posing as v2
    with pytest.raises(testsets.TamperedTestSetError, match="claims to be s@v1"):
        testsets.load_published("s", 2, ts_root)
