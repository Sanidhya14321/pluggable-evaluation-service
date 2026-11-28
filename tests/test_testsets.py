import hashlib
import json
import os
import stat

import pytest

from evalcore import testsets
from evalcore.models import Case, TestSet


def _cases(reviewed=True):
    return [
        Case(id="a", input={"q": 1}, expected={"y": 2}, reviewed=reviewed),
        Case(id="b", input={"q": 3}, reviewed=reviewed),
    ]


def test_checksum_matches_hand_built_canonical_form():
    payload = json.dumps(
        [c.model_dump(mode="json", exclude={"reviewed", "reviewed_by"}) for c in _cases()],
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
    done = [Case(id="a", input={"q": 1}, reviewed=True, reviewed_by="alice")]
    assert testsets.checksum(raw) == testsets.checksum(done)


def test_publish_refused_when_unreviewed(ts_root):
    cases = _cases()
    cases[1] = cases[1].model_copy(update={"reviewed": False, "source": "llm"})
    testsets.save_draft(TestSet(name="s", plugin="p", cases=cases), ts_root)
    with pytest.raises(testsets.UnreviewedCasesError, match=r"\['b'\]"):
        testsets.publish("s", ts_root)
    assert testsets.published_versions("s", ts_root) == []


def test_review_records_reviewer_then_publish_is_read_only(ts_root):
    testsets.save_draft(TestSet(name="s", plugin="p", cases=_cases(reviewed=False)), ts_root)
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
    testsets.save_draft(TestSet(name="s", plugin="p", cases=_cases(reviewed=False)), ts_root)
    with pytest.raises(testsets.TestSetError):
        testsets.review("s", ["a"], by="", root=ts_root)
    with pytest.raises(testsets.TestSetError, match="unknown"):
        testsets.review("s", ["zzz"], by="alice", root=ts_root)


def test_edit_after_publish_creates_v2_and_v1_is_unchanged(ts_root, publish_set):
    v1 = publish_set("s", "p", _cases())
    v1_bytes = (ts_root / "s" / "v1.json").read_bytes()
    draft = testsets.fork("s", ts_root)
    assert draft.parent_version == 1 and draft.status == "draft"
    draft.cases.append(Case(id="c", reviewed=True, reviewed_by="alice"))
    testsets.save_draft(draft, ts_root)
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
    dup = [Case(id="a", reviewed=True), Case(id="a", reviewed=True)]
    testsets.save_draft(TestSet(name="s", plugin="p", cases=dup), ts_root)
    with pytest.raises(testsets.TestSetError, match="duplicate"):
        testsets.publish("s", ts_root)


def test_parse_ref():
    assert testsets.parse_ref("echo") == ("echo", "latest")
    assert testsets.parse_ref("echo@2") == ("echo", "2")
    assert testsets.parse_ref("echo@v2") == ("echo", "v2")
