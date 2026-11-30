"""Adversarial edge cases for the conformance checker. Each test states the behaviour it expects.

Honesty rules under test: a crash is ERROR (never a pass), an empty or vacuous check proves
nothing (never a pass), read-only checks never write, and NA metrics stay None (never 0).

Tests named `test_bug_*` cover bugs this file found and that were fixed alongside it.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import yaml
from sqlmodel import Session, select
from typer.testing import CliRunner

from conformance import engine, history, quality
from conformance.checks import db as db_check
from conformance.checks import jsonpath, manual
from conformance.checks import test as test_check
from conformance.cli import app
from conformance.context import Context
from conformance.history import Point
from conformance.model import CheckResult, RuleResult, exit_code
from evalcore import db
from evalcore.models import Case


@pytest.fixture
def ctx(tmp_path):
    return Context(
        root=tmp_path,
        bases={"api": "http://api.test", "web": "http://web.test"},
        db_url=f"sqlite:///{tmp_path}/c.db",
        defaults={"manual_expiry_days": 7},
    )


def check(spec, ctx, rule="RX") -> CheckResult:
    return engine.run_check(spec, rule, ctx)


# ============================================================================ absent
def test_absent_empty_file_is_scanned_and_passes(ctx):
    # an empty file is a real (scanned) file without the marker: pass, "1 file(s)"
    (ctx.root / "empty.md").write_text("")
    r = check({"type": "absent", "pattern": "lorem", "paths": ["empty.md"]}, ctx)
    assert r.status == "pass" and "1 file(s)" in r.reason


def test_absent_only_binary_files_is_an_error_not_a_pass(ctx):
    # a PNG-ish file cannot be decoded; with nothing else scanned, 0 files → error
    (ctx.root / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff\xfe lorem")
    r = check({"type": "absent", "pattern": "lorem", "paths": ["img.png"]}, ctx)
    assert r.status == "error" and "empty scan" in r.reason


def test_bug_absent_non_utf8_text_file_is_not_silently_skipped(ctx):
    # BUG (fixed): absent.py skipped every file raising UnicodeDecodeError, so a Latin-1 text
    # file containing the forbidden marker made the rule PASS ("absent from 1 file(s)").
    # Expected: the marker in a non-UTF-8 *text* file is found → fail, naming that file.
    (ctx.root / "latin.txt").write_bytes("café lorem\n".encode("latin-1"))
    (ctx.root / "clean.txt").write_text("nothing here\n")
    r = check({"type": "absent", "pattern": "lorem", "paths": ["*.txt"]}, ctx)
    assert r.status == "fail", r.reason
    assert "latin.txt:1" in r.reason


def test_absent_heading_missing_is_an_error(ctx):
    # `path#Heading` where the heading does not exist must not be read as "absent": error
    (ctx.root / "README.md").write_text("# Title\n## Data\nlorem\n")
    r = check({"type": "absent", "pattern": "lorem", "paths": ["README.md#Future work"]}, ctx)
    assert r.status == "error" and "no heading 'Future work'" in r.reason


def test_absent_heading_scopes_the_search(ctx):
    # the marker sits under "Data" only; scanning "Usage" passes, scanning "Data" fails
    (ctx.root / "README.md").write_text("# T\n## Usage\nok\n## Data\nlorem\n")
    assert check(
        {"type": "absent", "pattern": "lorem", "paths": ["README.md#Usage"]}, ctx
    ).status == ("pass")
    assert check(
        {"type": "absent", "pattern": "lorem", "paths": ["README.md#Data"]}, ctx
    ).status == ("fail")


def test_absent_heading_on_empty_file_is_an_error(ctx):
    # an empty file has no headings at all: section() is None → error, not pass
    (ctx.root / "empty.md").write_text("")
    r = check({"type": "absent", "pattern": "x", "paths": ["empty.md#Anything"]}, ctx)
    assert r.status == "error"


# ============================================================================ jsonpath
@pytest.mark.parametrize(
    "doc, path",
    [
        ("a string", "$.key"),  # .key on a string selects nothing
        (42, "$[0]"),  # [N] on a number selects nothing
        ({"a": 1}, "$[0]"),  # [N] on a dict selects nothing
        ({"a": "xyz"}, "$.a[*]"),  # [*] on a string selects nothing (not its characters)
        ({"a": {"k": "v"}}, "$.a[?(@.k=='v')]"),  # filter on a dict (not a list) selects nothing
        (None, "$.a"),
    ],
)
def test_jsonpath_unexpected_types_select_nothing(doc, path):
    assert jsonpath.select(doc, path) == []
    ok, why = jsonpath.evaluate(doc, {"path": path, "op": "exists"})
    assert not ok and "missing or null" in why
    ok, why = jsonpath.evaluate(doc, {"path": path, "op": "==", "value": "v"})
    assert not ok and "selected nothing" in why


def test_jsonpath_exists_on_explicit_null_fails():
    assert jsonpath.evaluate({"a": None}, {"path": "$.a", "op": "exists"})[0] is False


def test_jsonpath_len_on_a_number_fails_not_crashes():
    # len>= on an int: hasattr(5, "__len__") is False → condition fails
    assert jsonpath.evaluate({"a": 5}, {"path": "$.a", "op": "len>=", "value": 1})[0] is False


def test_jsonpath_type_mismatch_comparison_crashes_into_error(ctx, monkeypatch):
    # "abc" >= 1 raises TypeError; through the http check that must become error, not pass
    _mock_http(monkeypatch, lambda req: httpx.Response(200, json={"a": "abc"}))
    spec = {"type": "http", "base": "api", "path": "/", "json": [{"path": "$.a", "op": ">="}]}
    spec["json"][0]["value"] = 1
    assert check(spec, ctx).status == "error"


def test_jsonpath_boundary_equal_to_threshold_passes():
    # boundary: 0.8 >= 0.8 is True, 0.8 <= 0.8 is True; 0.7999 >= 0.8 is False
    assert jsonpath.evaluate({"m": 0.8}, {"path": "$.m", "op": ">=", "value": 0.8})[0]
    assert jsonpath.evaluate({"m": 0.8}, {"path": "$.m", "op": "<=", "value": 0.8})[0]
    assert not jsonpath.evaluate({"m": 0.7999}, {"path": "$.m", "op": ">=", "value": 0.8})[0]
    # len>= boundary: 3 items, threshold 3 → pass; threshold 4 → fail
    assert jsonpath.evaluate({"l": [1, 2, 3]}, {"path": "$.l", "op": "len>=", "value": 3})[0]
    assert not jsonpath.evaluate({"l": [1, 2, 3]}, {"path": "$.l", "op": "len>=", "value": 4})[0]


def test_bug_jsonpath_true_is_not_one():
    # BUG (fixed): `==` used plain Python equality, and 1 == True, so a JSON body {"ok": 1}
    # satisfied {"op": "==", "value": true} and {"ok": 0} satisfied `== false`.
    # Expected: JSON booleans and numbers are different types; only true == true.
    assert not jsonpath.evaluate({"ok": 1}, {"path": "$.ok", "op": "==", "value": True})[0]
    assert not jsonpath.evaluate({"ok": 0}, {"path": "$.ok", "op": "==", "value": False})[0]
    assert jsonpath.evaluate({"ok": 1}, {"path": "$.ok", "op": "!=", "value": True})[0]
    assert jsonpath.evaluate({"ok": True}, {"path": "$.ok", "op": "==", "value": True})[0]
    assert jsonpath.evaluate({"n": 1.0}, {"path": "$.n", "op": "==", "value": 1})[0]  # 1.0 == 1


def test_jsonpath_unknown_op_raises():
    with pytest.raises(ValueError, match="unknown JSON condition op"):
        jsonpath.evaluate({"a": 1}, {"path": "$.a", "op": "~=", "value": 1})


# ============================================================================ db
def _sqlite(path, *stmts):
    con = sqlite3.connect(path)
    for s in stmts:
        con.execute(s)
    con.commit()
    con.close()


def _count(path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT count(*) FROM result").fetchone()[0]
    finally:
        con.close()


@pytest.fixture
def one_row(ctx):
    path = ctx.root / "c.db"
    _sqlite(path, "CREATE TABLE result (status TEXT)", "INSERT INTO result VALUES ('pass')")
    return path


def test_db_trailing_comment_is_accepted_and_reads(ctx, one_row):
    # "SELECT ... -- note" is one statement: count(*) = 1 row → rows "== 1" pass
    sql = "SELECT count(*) AS n FROM result -- trailing note"
    assert check({"type": "db", "sql": sql, "expect": {"value": {"n": 1}}}, ctx).status == "pass"


def test_db_semicolon_then_comment_is_refused(ctx, one_row):
    # "SELECT 1; -- c" contains a statement separator before the comment: refused → error
    r = check({"type": "db", "sql": "SELECT 1; -- c"}, ctx)
    assert r.status == "error" and "one SELECT/WITH" in r.reason


def test_db_leading_comment_hiding_a_write_is_refused(ctx, one_row):
    r = check({"type": "db", "sql": "/* SELECT */ DELETE FROM result"}, ctx)
    assert r.status == "error"
    assert _count(one_row) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "WITH x AS (DELETE FROM result RETURNING *) SELECT * FROM x",  # data-modifying CTE
        "WITH x AS (SELECT 1) DELETE FROM result",  # SQLite: WITH prefix on a DELETE
        "WITH x AS (SELECT 1) INSERT INTO result VALUES ('zero')",
        "with x as (select 1) update result set status = 'zero'",
    ],
)
def test_db_writing_cte_errors_and_never_writes(ctx, one_row, sql):
    # passes the SELECT/WITH prefix filter, so the read-only connection must stop it
    r = check({"type": "db", "sql": sql}, ctx)
    assert r.status == "error"
    assert _count(one_row) == 1
    con = sqlite3.connect(one_row)
    assert con.execute("SELECT status FROM result").fetchall() == [("pass",)]
    con.close()


@pytest.mark.parametrize("query", ["?foo=bar", "?timeout=5", "?cache=private"])
def test_bug_db_url_with_query_string_stays_read_only(ctx, one_row, query):
    # BUG (fixed): engine_for() appended "?mode=ro&uri=true" to a URL that already had a query
    # string. "sqlite:///c.db?foo=bar" became "file:c.db?foo=bar?mode=ro..." so mode=ro was
    # swallowed into foo's value and `WITH x AS (SELECT 1) DELETE FROM result` DELETED the row.
    # Expected: whatever the URL, the db check cannot write.
    ctx.db_url = f"sqlite:///{one_row}{query}"
    r = check({"type": "db", "sql": "WITH x AS (SELECT 1) DELETE FROM result"}, ctx)
    assert r.status == "error"
    assert _count(one_row) == 1
    # and a read through the same URL still works
    ok = {"type": "db", "sql": "SELECT count(*) AS n FROM result", "expect": {"value": {"n": 1}}}
    assert check(ok, ctx).status == "pass"


def test_db_missing_database_is_an_error_and_is_not_created(ctx):
    # read-only open of a nonexistent file must fail, not create an empty db that "passes"
    r = check({"type": "db", "sql": "SELECT 1 AS n", "expect": {"empty": True}}, ctx)
    assert r.status == "error"
    assert not (ctx.root / "c.db").exists()


def test_db_boundary_equal_to_threshold(ctx, one_row):
    # 3 rows total (1 + 2 inserted). n=3: ">= 3" pass, "<= 3" pass, "> 3" fail, "== 3" pass
    _sqlite(one_row, "INSERT INTO result VALUES ('fail')", "INSERT INTO result VALUES ('na')")
    q = "SELECT count(*) AS n FROM result"
    for want, st in ((">= 3", "pass"), ("<= 3", "pass"), ("> 3", "fail"), ("== 3", "pass")):
        assert check({"type": "db", "sql": q, "expect": {"value": {"n": want}}}, ctx).status == st
    # rows boundary: 3 rows, "== 3" and ">= 3" pass, "> 3" fail
    q = "SELECT status FROM result"
    for want, st in (("== 3", "pass"), (">= 3", "pass"), ("> 3", "fail")):
        assert check({"type": "db", "sql": q, "expect": {"rows": want}}, ctx).status == st


def test_db_value_on_empty_result_fails_not_passes(ctx, one_row):
    # expecting n == 0 on zero rows: the value is absent (None), which is not 0 → fail
    q = "SELECT status AS n FROM result WHERE 0"
    r = check({"type": "db", "sql": q, "expect": {"value": {"n": 0}}}, ctx)
    assert r.status == "fail" and "n = None" in r.reason


def test_db_null_value_is_not_zero(ctx, one_row):
    # max() over no rows is NULL: NA-like, must fail "== 0" rather than count as 0
    q = "SELECT max(rowid) AS n FROM result WHERE status = 'nope'"
    r = check({"type": "db", "sql": q, "expect": {"value": {"n": 0}}}, ctx)
    assert r.status == "fail"


# ============================================================================ http
def _mock_http(monkeypatch, handler):
    real = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )


def test_http_redirect_is_not_followed(ctx, monkeypatch):
    # /old 302 → /health (which would pass). follow_redirects=False: status 302 ≠ 200 → fail
    def handler(req):
        if req.url.path == "/old":
            return httpx.Response(302, headers={"location": "http://api.test/health"})
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    spec = {"type": "http", "base": "api", "path": "/old", "json": [{"path": "$.ok"}]}
    r = check(spec, ctx)
    assert r.status == "fail" and "status 302" in r.reason
    # expecting the 302 itself passes; a json condition on its empty body cannot pass
    assert check({**spec, "status": 302, "json": []}, ctx).status == "pass"
    assert check({**spec, "status": 302}, ctx).status == "error"  # empty body is not JSON


@pytest.mark.parametrize(
    "body, ctype",
    [("<html>ok</html>", "text/html"), ("", "application/json"), ("{bad", "application/json")],
)
def test_http_non_json_body_with_json_conditions_is_never_a_pass(ctx, monkeypatch, body, ctype):
    _mock_http(
        monkeypatch, lambda req: httpx.Response(200, text=body, headers={"content-type": ctype})
    )
    spec = {"type": "http", "base": "api", "path": "/", "json": [{"path": "$.ok"}]}
    assert check(spec, ctx).status in ("error", "fail")
    assert check(spec, ctx).status != "pass"


def test_http_json_null_body_fails_exists(ctx, monkeypatch):
    # body "null" is valid JSON; $.ok selects nothing → fail
    _mock_http(monkeypatch, lambda req: httpx.Response(200, text="null"))
    spec = {"type": "http", "base": "api", "path": "/", "json": [{"path": "$.ok"}]}
    assert check(spec, ctx).status == "fail"


def test_http_second_url_failing_fails_the_check(ctx, monkeypatch):
    _mock_http(
        monkeypatch,
        lambda req: httpx.Response(200 if req.url.path == "/a" else 500, text="x"),
    )
    spec = {"type": "http", "url_list": ["http://h/a", "http://h/b"]}
    r = check(spec, ctx)
    assert r.status == "fail" and "http://h/b" in r.reason


# ============================================================================ testset
def _cases(n):
    return [Case(id=f"q{i}", input={"q": i}, expected={"answerable": i % 2 == 0}) for i in range(n)]


def test_testset_never_published_draft_is_fail_not_error(ctx, ts_root):
    # a known set that exists only as an unreviewed draft is a failing requirement → fail,
    # and the reason carries the publish blocker
    from evalcore import testsets
    from evalcore.models import TestSet

    ctx.root = ts_root.parent
    testsets.save_draft(TestSet(name="rag/d", plugin="rag", cases=_cases(2)), ts_root)
    r = check({"type": "testset", "name": "rag/d", "min_cases": 1}, ctx)
    assert r.status == "fail"
    assert "no published version" in r.reason and "unreviewed" in r.reason


def test_testset_glob_over_only_drafts_is_an_error(ctx, ts_root):
    # a glob whose sets are all unpublished proves nothing: error (LookupError)
    from evalcore import testsets
    from evalcore.models import TestSet

    ctx.root = ts_root.parent
    testsets.save_draft(TestSet(name="rag/d", plugin="rag", cases=_cases(2)), ts_root)
    r = check({"type": "testset", "name": "rag/*"}, ctx)
    assert r.status == "error" and "no published versions" in r.reason


def test_testset_glob_matching_nothing_is_an_error(ctx, ts_root, publish_set):
    ctx.root = ts_root.parent
    publish_set("rag/t", "rag", _cases(2))
    r = check({"type": "testset", "name": "chat/*"}, ctx)
    assert r.status == "error" and "no test set matches" in r.reason
    # an exact name that does not exist is also an error, not a fail-with-no-reason or a pass
    assert check({"type": "testset", "name": "rag/nope"}, ctx).status == "error"


def test_testset_boundary_min_cases_equal(ctx, ts_root, publish_set):
    # 4 cases, 2 with answerable == false (i = 1, 3). min_cases 4 → pass, 5 → fail;
    # min_where 2 → pass, 3 → fail
    ctx.root = ts_root.parent
    publish_set("rag/t", "rag", _cases(4))
    base = {"type": "testset", "name": "rag/t"}
    assert check({**base, "min_cases": 4}, ctx).status == "pass"
    assert check({**base, "min_cases": 5}, ctx).status == "fail"
    where = "expected.answerable == false"
    assert check({**base, "min_where": {where: 2}}, ctx).status == "pass"
    assert check({**base, "min_where": {where: 3}}, ctx).status == "fail"


def test_testset_unknown_version_is_an_error(ctx, ts_root, publish_set):
    ctx.root = ts_root.parent
    publish_set("rag/t", "rag", _cases(2))
    assert check({"type": "testset", "name": "rag/t", "version": 7}, ctx).status == "error"


def test_testset_bad_min_where_expression_is_an_error(ctx, ts_root, publish_set):
    ctx.root = ts_root.parent
    publish_set("rag/t", "rag", _cases(2))
    spec = {"type": "testset", "name": "rag/t", "min_where": {"expected.answerable >> 1": 1}}
    assert check(spec, ctx).status == "error"


# ============================================================================ run
T0 = datetime(2026, 11, 29, tzinfo=UTC)


def _run(eng, rid, *, minutes=0, certified=True, tv="t@1", results=(), cases=None):
    with Session(eng) as s:
        s.add(
            db.Run(
                id=rid,
                plugin="rag",
                plugin_version="1",
                testset_name="rag/s",
                testset_version=1,
                testset_checksum="c" * 64,
                target_url="http://x",
                target_version=tv,
                config_hash="h",
                seed=42,
                started_at=T0 + timedelta(minutes=minutes),
                finished_at=T0 + timedelta(minutes=minutes + 1),
                certified=certified,
            )
        )
        for name, case_id, st in results:
            s.add(
                db.Result(
                    run_id=rid,
                    check_name=name,
                    level="case" if case_id else "run",
                    case_id=case_id,
                    status=st,
                    reason=f"{name} {st}",
                    evidence=f"run/{rid}/case/{case_id}",
                    value=None if st == "na" else 0.5,
                )
            )
        if cases is not None:
            s.add(
                db.TestSetRecord(
                    name="rag/s",
                    version=1,
                    plugin="rag",
                    checksum="c" * 64,
                    body_json=json.dumps({"cases": cases}),
                )
            )
        s.commit()


@pytest.fixture
def eng(ctx):
    return db.get_engine(ctx.db_url)


UNANSWERABLE = [
    {"id": "u1", "expected": {"answerable": False}},
    {"id": "a1", "expected": {"answerable": True}},
]
NA_SPEC = {
    "type": "run",
    "component": "rag",
    "expect": {"na_for": {"where": "expected.answerable == false", "checks": ["mrr"]}},
}


def test_run_na_for_passes_when_unanswerable_is_na(ctx, eng):
    _run(eng, "a", results=[("mrr", "u1", "na"), ("mrr", "a1", "pass")], cases=UNANSWERABLE)
    assert check(NA_SPEC, ctx).status == "pass"


def test_run_na_for_fails_when_unanswerable_scored_zero(ctx, eng):
    # NA is never 0: mrr on the unanswerable case u1 is "fail" (a 0 score) → the rule fails
    _run(eng, "a", results=[("mrr", "u1", "fail"), ("mrr", "a1", "pass")], cases=UNANSWERABLE)
    r = check(NA_SPEC, ctx)
    assert r.status == "fail" and "mrr on u1 is fail, not na" in r.reason


def test_bug_run_na_for_on_a_run_with_zero_results_is_not_a_pass(ctx, eng):
    # BUG (fixed): with zero stored results the na_for loop never ran, so "every unanswerable
    # case is NA" held vacuously and the rule PASSED with nothing proven.
    # Expected: no result for the named checks on any matching case → fail.
    _run(eng, "a", results=[], cases=UNANSWERABLE)
    r = check(NA_SPEC, ctx)
    assert r.status == "fail", r.reason
    assert "mrr" in r.reason


def test_bug_run_na_for_with_no_matching_cases_is_not_a_pass(ctx, eng):
    # same vacuous truth: results exist, but no case satisfies the `where` → nothing proven
    _run(
        eng,
        "a",
        results=[("mrr", "a1", "pass")],
        cases=[{"id": "a1", "expected": {"answerable": True}}],
    )
    assert check(NA_SPEC, ctx).status == "fail"


def test_run_zero_results_fail_every_results_expectation(ctx, eng):
    # the latest run stored no results: each results-based expectation fails, none passes
    _run(eng, "old", results=[("auc", None, "pass")])
    _run(eng, "new", minutes=5, results=[])
    base = {"type": "run", "component": "rag"}
    for exp in (
        {"checks_present": ["auc"]},
        {"status": {"auc": "pass"}},
        {"raw_has": ["answer"]},
        {"reason_matches": {"auc": "."}},
        {"reasons_match_all": {"checks": ["auc"], "pattern": "."}},
    ):
        r = check({**base, "expect": exp}, ctx)
        assert r.status == "fail", (exp, r.reason)
        assert "run new" in r.reason


def test_bug_run_identical_reruns_with_zero_verdicts_is_not_a_pass(ctx, eng):
    # BUG (fixed): two runs on identical inputs that both stored zero results compared as
    # equal empty sets, so "identical verdicts" PASSED with nothing compared.
    _run(eng, "a", results=[])
    _run(eng, "b", minutes=5, results=[])
    r = check({"type": "run", "component": "rag", "expect": {"identical_reruns": True}}, ctx)
    assert r.status == "fail", r.reason


def test_run_status_expectation_treats_na_as_distinct_from_zero(ctx, eng):
    # stored NA results keep value None (not 0); `status: {eo_gap: na}` passes, `pass` fails
    _run(eng, "a", results=[("eo_gap", None, "na")])
    with Session(eng) as s:
        r = s.exec(select(db.Result).where(db.Result.check_name == "eo_gap")).one()
        assert r.value is None
    base = {"type": "run", "component": "rag"}
    assert check({**base, "expect": {"status": {"eo_gap": "na"}}}, ctx).status == "pass"
    assert check({**base, "expect": {"status": {"eo_gap": "pass"}}}, ctx).status == "fail"


# ============================================================================ manual
class _Frozen(datetime):
    NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)

    @classmethod
    def now(cls, tz=None):
        return cls.NOW


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(manual, "datetime", _Frozen)
    return _Frozen.NOW


def _confirm(ctx, at: str):
    ctx.confirmations["R9"] = {"by": "rita", "at": at, "note": "ok"}
    return check({"type": "manual", "prompt": "look"}, ctx, "R9")


def test_manual_boundary_exactly_at_expiry(ctx, frozen):
    # age == 7 days exactly: `age > 7 days` is False → still valid → pass.
    # age == 7 days + 1 s → expired → pending.
    assert _confirm(ctx, (frozen - timedelta(days=7)).isoformat()).status == "pass"
    assert _confirm(ctx, (frozen - timedelta(days=7, seconds=1)).isoformat()).status == "pending"


def test_bug_manual_confirmation_dated_in_the_future_is_not_a_pass(ctx, frozen):
    # BUG (fixed): a confirmation dated 2030 had a negative age, never exceeded the expiry, and
    # PASSED for years. Expected: a future-dated confirmation is not a pass (pending).
    r = _confirm(ctx, datetime(2030, 1, 1, tzinfo=UTC).isoformat())
    assert r.status != "pass"
    assert r.status == "pending" and "future" in r.reason


def test_manual_small_clock_skew_is_tolerated(ctx, frozen):
    # a confirmation 30 s "ahead" (another machine's clock) is still accepted
    assert _confirm(ctx, (frozen + timedelta(seconds=30)).isoformat()).status == "pass"


def test_manual_naive_timestamp_is_an_error(ctx, frozen):
    # "2026-11-30T10:00:00" has no timezone: aware - naive raises TypeError → error, never pass
    assert _confirm(ctx, "2026-11-30T10:00:00").status == "error"


def test_manual_missing_by_field_is_an_error(ctx, frozen):
    ctx.confirmations["R9"] = {"at": frozen.isoformat()}
    assert check({"type": "manual", "prompt": "look"}, ctx, "R9").status == "error"


# ============================================================================ rules / exit code
def _rule(rid, severity, checks):
    return {
        "id": rid,
        "area": "a",
        "requirement": "r",
        "source": "s",
        "severity": severity,
        "checks": checks,
    }


def test_rule_with_zero_checks_is_error_and_blocks_exit(ctx):
    # evaluate() on a must rule with checks: [] → ERROR (nothing proven) → exit 1
    out = engine.evaluate([_rule("R1", "must", [])], ctx)
    assert [r.status for r in out] == ["ERROR"]
    assert exit_code(out) == 1


def test_bug_rule_with_zero_checks_reason_does_not_claim_a_pass(ctx):
    # BUG (fixed): RuleResult.reason returned "all checks pass" for an ERROR rule with no
    # checks (the loop over zero checks fell through). Expected: the reason says nothing ran.
    out = engine.evaluate([_rule("R1", "must", [])], ctx)
    assert out[0].reason != "all checks pass"
    assert "no checks" in out[0].reason


def test_exit_code_zero_when_only_should_rules_fail():
    # documented: only `must` rules gate. must PASS + should FAIL/ERROR/PENDING → exit 0
    rules = [
        RuleResult("R1", "a", "r", "must", "PASS"),
        RuleResult("R2", "a", "r", "should", "FAIL"),
        RuleResult("R3", "a", "r", "should", "ERROR"),
        RuleResult("R4", "a", "r", "should", "MANUAL-PENDING"),
    ]
    assert exit_code(rules) == 0
    # and one must ERROR flips it: error counts as fail
    assert exit_code([*rules, RuleResult("R5", "a", "r", "must", "ERROR")]) == 1


def test_bug_exit_code_with_no_rules_selected_is_not_zero():
    # BUG (fixed): exit_code([]) was all([]) → 0, so `conformance check --rule TYPO` (or an
    # --area that matches nothing) exited 0 having checked nothing. Expected: 1.
    assert exit_code([]) == 1


def test_cli_rule_filter_matching_nothing_exits_nonzero(tmp_path, monkeypatch):
    monkeypatch.setattr("conformance.cli.ROOT", tmp_path)
    (tmp_path / "ok.md").write_text("x")
    book = tmp_path / "rb.yaml"
    book.write_text(
        yaml.safe_dump({"rules": [_rule("R1", "must", [{"type": "file", "path": "ok.md"}])]})
    )
    args = [
        "check",
        "--rulebook",
        str(book),
        "--out-dir",
        str(tmp_path / "rep"),
        "--evidence-dir",
        str(tmp_path / "ev"),
        "--no-store",
        "--rule",
        "R999",
    ]
    res = CliRunner().invoke(app, args)
    assert res.exit_code == 1, res.output


def test_cli_only_should_rules_failing_exits_zero(tmp_path, monkeypatch):
    monkeypatch.setattr("conformance.cli.ROOT", tmp_path)
    (tmp_path / "ok.md").write_text("x")
    book = tmp_path / "rb.yaml"
    rules = [
        _rule("R1", "must", [{"type": "file", "path": "ok.md"}]),
        _rule("R2", "should", [{"type": "file", "path": "gone.md"}]),
    ]
    book.write_text(yaml.safe_dump({"rules": rules}))
    args = ["check", "--rulebook", str(book), "--out-dir", str(tmp_path / "rep")]
    args += ["--evidence-dir", str(tmp_path / "ev"), "--no-store"]
    res = CliRunner().invoke(app, args)
    assert res.exit_code == 0, res.output
    report = json.loads(next((tmp_path / "rep").glob("*.json")).read_text())
    assert {r["id"]: r["status"] for r in report["rules"]} == {"R1": "PASS", "R2": "FAIL"}


def test_raising_check_makes_the_run_not_certified(ctx):
    # a check that raises (bad regex) → error → its must rule ERROR → exit 1
    (ctx.root / "a.md").write_text("x")
    rules = [
        _rule("R1", "must", [{"type": "file", "path": "a.md"}]),
        _rule("R2", "must", [{"type": "file", "path": "a.md", "contains": "(unclosed"}]),
    ]
    out = engine.evaluate(rules, ctx)
    assert [r.status for r in out] == ["PASS", "ERROR"]
    assert out[1].checks[0].status == "error" and "error" in out[1].checks[0].reason.lower()
    assert exit_code(out) == 1


def test_determinism_same_rules_twice_identical_verdicts(ctx, one_row):
    # run the same rule set twice over the same inputs: identical (id, status, reason) lists
    (ctx.root / "README.md").write_text("# T\n## Data\n- a\n- b\n")
    rules = [
        _rule("R1", "must", [{"type": "file", "path": "README.md", "heading": "Data"}]),
        _rule("R2", "must", [{"type": "absent", "pattern": "lorem", "paths": ["README.md"]}]),
        _rule(
            "R3",
            "must",
            [
                {
                    "type": "db",
                    "sql": "SELECT count(*) AS n FROM result",
                    "expect": {"value": {"n": 1}},
                }
            ],
        ),
        _rule("R4", "should", [{"type": "file", "path": "missing.md"}]),
        _rule("R5", "must", [{"type": "manual", "prompt": "p"}]),
        _rule("R6", "must", [{"type": "file", "path": "README.md", "contains": "["}]),
    ]

    def verdicts():
        return [(r.id, r.status, r.reason) for r in engine.evaluate(rules, ctx)]

    first, second = verdicts(), verdicts()
    assert first == second
    assert [s for _, s, _ in first] == ["PASS", "PASS", "PASS", "FAIL", "MANUAL-PENDING", "ERROR"]


# ============================================================================ history.drift
def P(run_id, certified=True, metrics=None, **inputs):
    return Point(
        run_id=run_id,
        at=run_id,
        release_id="r",
        certified=certified,
        target_version=inputs.get("tv", "t1"),
        testset="s@v1",
        testset_checksum="c1",
        config_hash="h1",
        plugin_version="1",
        metrics=metrics or {},
    )


def M(value, ci=None, status="pass"):
    return {"value": value, "ci": ci, "status": status}


def test_drift_metric_missing_in_one_run_does_not_crash_or_flag():
    # auc only in the previous run, f1 only in the current: no common metric, same verdict →
    # no flag (current behaviour: a vanished metric is not itself drift; see report)
    flags = history.drift(
        [P("a", metrics={"auc": M(0.9, [0.88, 0.92])}), P("b", metrics={"f1": M(0.5)})]
    )
    assert flags == []


def test_drift_metric_missing_still_reports_verdict_flip():
    flags = history.drift(
        [P("a", True, {"auc": M(0.9, [0.88, 0.92])}), P("b", False, {"f1": M(0.5)})]
    )
    assert len(flags) == 1 and flags[0]["verdict_flip"] and flags[0]["moved"] == []
    assert flags[0]["reproducibility_failure"]


def test_drift_nan_value_is_flagged_not_treated_as_inside_ci():
    # NaN compares False to everything, so `lo <= nan <= hi` is False → flagged as moved
    flags = history.drift(
        [P("a", metrics={"auc": M(0.9, [0.88, 0.92])}), P("b", metrics={"auc": M(float("nan"))})]
    )
    assert len(flags) == 1 and "nan outside previous 95% CI" in flags[0]["moved"][0]


def test_drift_ci_none_falls_back_to_status_flip():
    # no CI on the previous run: value moved 0.9 → 0.1 but status same → no flag;
    # status pass → fail → flagged as "auc pass → fail"
    same = history.drift([P("a", metrics={"auc": M(0.9)}), P("b", metrics={"auc": M(0.1)})])
    assert same == []
    flip = history.drift(
        [P("a", metrics={"auc": M(0.9)}), P("b", metrics={"auc": M(0.1, status="fail")})]
    )
    assert flip[0]["moved"] == ["auc pass → fail"]


def test_bug_drift_half_open_ci_still_reports_status_flip():
    # BUG (fixed): a CI stored with ci_high NULL ([0.8, None]) skipped the CI test AND the
    # status fallback (it only ran when lo was None), so pass → fail was never flagged.
    flags = history.drift(
        [
            P("a", metrics={"auc": M(0.9, [0.8, None])}),
            P("b", metrics={"auc": M(0.85, status="fail")}),
        ]
    )
    assert len(flags) == 1 and flags[0]["moved"] == ["auc pass → fail"]


def test_drift_boundary_value_on_ci_edge_is_inside():
    # CI is inclusive: value == lo (0.88) or == hi (0.92) → no flag; 0.9201 → flag
    prev = P("a", metrics={"auc": M(0.9, [0.88, 0.92])})
    assert history.drift([prev, P("b", metrics={"auc": M(0.88)})]) == []
    assert history.drift([prev, P("b", metrics={"auc": M(0.92)})]) == []
    assert len(history.drift([prev, P("b", metrics={"auc": M(0.9201)})])) == 1


def test_drift_na_metric_stays_none_and_na_to_na_is_not_drift():
    # NA metrics carry value None (never 0) and no CI; na → na with same verdict → no flag
    a = P("a", metrics={"eo_gap": M(None, status="na")})
    b = P("b", metrics={"eo_gap": M(None, status="na")})
    assert history.drift([a, b]) == []
    assert b.metrics["eo_gap"]["value"] is None
    # na → pass is a status change → flagged
    c = P("c", metrics={"eo_gap": M(0.02, status="pass")})
    assert history.drift([a, c])[0]["moved"] == ["eo_gap na → pass"]


def test_drift_empty_and_single_point():
    assert history.drift([]) == [] and history.drift([P("a")]) == []


def test_drift_is_deterministic():
    pts = [
        P("a", True, {"auc": M(0.9, [0.88, 0.92])}),
        P("b", False, {"auc": M(0.7, [0.68, 0.72], "fail")}, tv="t2"),
        P("c", True, {"auc": M(0.9, [0.88, 0.92])}),
    ]
    assert history.drift(pts) == history.drift(pts)


def test_components_keep_na_metric_value_none(tmp_path):
    # through the database: an NA run-level result is read back as value None, not 0
    eng = db.get_engine(f"sqlite:///{tmp_path}/e.db")
    with Session(eng) as s:
        s.add(
            db.Run(
                id="ra",
                plugin="ml",
                plugin_version="1",
                testset_name="ml/s",
                testset_version=1,
                testset_checksum="c",
                target_url="u",
                target_version="v",
                config_hash="h",
                seed=42,
                started_at=T0,
                finished_at=T0,
                certified=True,
            )
        )
        s.add(
            db.Result(
                run_id="ra",
                check_name="eo_gap",
                level="run",
                status="na",
                reason="no sensitive attribute declared",
                evidence="run/ra",
            )
        )
        s.add(
            db.Release(
                id="rel0",
                name="n",
                manifest_hash="m",
                created_at=T0,
                certified=True,
                components_json=json.dumps(
                    {"components": [{"name": "ml", "run_id": "ra", "certified": True}]}
                ),
            )
        )
        s.commit()
    m = history.components(eng)["ml"][0].metrics["eo_gap"]
    assert m["value"] is None and m["value"] != 0 and m["ci"] is None and m["status"] == "na"


# ============================================================================ quality
def _ingest(eng, xml, run="1", suite="pytest", sha="abc", root=None):
    return quality.ingest(
        eng,
        xml,
        suite=suite,
        git_sha=sha,
        ci_run_id=run,
        ci_url=None,
        run_at="2026-11-30T00:00:00+00:00",
        root=root,
    )


@pytest.fixture
def qeng(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text("")
    return quality.engine(f"sqlite:///{tmp_path}/q.db")


def test_quality_empty_testsuite_inserts_nothing(qeng, tmp_path):
    for xml in ("<testsuite/>", "<testsuites><testsuite></testsuite></testsuites>"):
        assert _ingest(qeng, xml, root=tmp_path) == {
            "testcases": 0,
            "inserted": 0,
            "already_stored": 0,
        }
    assert quality.summary(qeng) == [] and quality.flaky(qeng) == []


def test_quality_error_element_counts_as_failed(qeng, tmp_path):
    # <error> (a crash in setup) is a failure, not a pass: 1 passed, 1 failed → pass rate 0.5
    xml = (
        '<testsuite><testcase classname="tests.test_a" name="t1"/>'
        '<testcase classname="tests.test_a" name="t2"><error message="boom"/></testcase>'
        "</testsuite>"
    )
    _ingest(qeng, xml, root=tmp_path)
    s = quality.summary(qeng)[0]
    assert (s["passed"], s["failed"], s["skipped"]) == (1, 1, 0) and s["pass_rate"] == 0.5


def test_quality_same_report_under_two_suites_is_stored_twice(qeng, tmp_path):
    # the idempotency key includes the suite: the same XML as pytest and as vitest are two
    # distinct uploads (2 + 2 rows); re-uploading either inserts 0
    xml = (
        '<testsuite><testcase classname="tests.test_a" name="t1"/>'
        '<testcase classname="tests.test_a" name="t2"/></testsuite>'
    )
    assert _ingest(qeng, xml, suite="pytest", root=tmp_path)["inserted"] == 2
    assert _ingest(qeng, xml, suite="vitest", root=tmp_path)["inserted"] == 2
    assert _ingest(qeng, xml, suite="vitest", root=tmp_path)["inserted"] == 0
    assert sorted(s["suite"] for s in quality.summary(qeng)) == ["pytest", "vitest"]


def test_quality_unicode_names_round_trip_and_stay_idempotent(qeng, tmp_path):
    name = "NA ≠ 0 › renders “N/A” — 日本語 ✓"
    xml = (
        '<testsuite><testcase classname="e2e/über.spec.ts" '
        f'name="{name}"><failure/></testcase></testsuite>'
    )
    assert _ingest(qeng, xml, suite="playwright", root=tmp_path)["inserted"] == 1
    assert _ingest(qeng, xml, suite="playwright", root=tmp_path)["inserted"] == 0
    ok = xml.replace("<failure/>", "")
    _ingest(qeng, ok, run="2", suite="playwright", root=tmp_path)
    flaky = quality.flaky(qeng)
    assert [(f["file"], f["name"]) for f in flaky] == [("web/e2e/über.spec.ts", name)]


def test_quality_same_ci_run_different_sha_is_not_flaky(qeng, tmp_path):
    ok = '<testsuite><testcase classname="tests.test_a" name="t"/></testsuite>'
    bad = '<testsuite><testcase classname="tests.test_a" name="t"><failure/></testcase></testsuite>'
    _ingest(qeng, ok, run="1", sha="aaa", root=tmp_path)
    _ingest(qeng, bad, run="2", sha="bbb", root=tmp_path)
    assert quality.flaky(qeng) == []  # passed on aaa, failed on bbb: a regression, not flaky


def test_bug_quality_same_name_in_two_classes_is_not_a_retry(qeng, tmp_path):
    xml = (
        '<testsuite><testcase classname="tests.test_a.TestA" name="test_x"/>'
        '<testcase classname="tests.test_a.TestB" name="test_x"><failure/></testcase>'
        "</testsuite>"
    )
    _ingest(qeng, xml, root=tmp_path)
    # two different tests: one passed, one failed. Neither is flaky.
    assert quality.flaky(qeng) == []


def test_bug_test_check_selects_class_based_node_ids(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text("")
    xml = '<testsuite><testcase classname="tests.test_a.TestA" name="test_x"/></testsuite>'
    cases = test_check.parse_junit(xml, "pytest", tmp_path)
    assert len(test_check.select(cases, "tests/test_a.py::TestA::test_x", None)) == 1
    assert len(test_check.select(cases, "tests/test_a.py::test_x", None)) == 1  # bare name too


# ============================================================================ db guard, direct
@pytest.mark.parametrize(
    "sql",
    ["", "   ", ";", "PRAGMA writable_schema=1", "ATTACH 'x.db' AS x", "select 1;select 2"],
)
def test_db_check_sql_refuses_non_select(sql):
    with pytest.raises(ValueError):
        db_check._check_sql(sql)
