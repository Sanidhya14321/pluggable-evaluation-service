"""Every check type: one passing case, one deliberately failing case, one crashing case
(a crash must surface as ERROR via engine.run_check, never as a pass)."""

import json
import subprocess
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from conformance import engine
from conformance.checks import jsonpath
from conformance.checks import test as test_check
from conformance.context import Context
from evalcore.models import Case


@pytest.fixture
def ctx(tmp_path):
    return Context(
        root=tmp_path,
        bases={"api": "http://api.test", "web": "http://web.test"},
        db_url=f"sqlite:///{tmp_path}/c.db",
        defaults={"manual_expiry_days": 7},
    )


def status(spec, ctx, rule="RX"):
    return engine.run_check(spec, rule, ctx).status


# ---------------------------------------------------------------- file
def test_file_pass_fail_and_crash(ctx):
    (ctx.root / "README.md").write_text("# Title\n## Future work\n- a\n- b\n")
    assert (
        status(
            {"type": "file", "path": "README.md", "heading": "Future work", "section_min_items": 2},
            ctx,
        )
        == "pass"
    )
    assert status({"type": "file", "path": "README.md", "heading": "Data"}, ctx) == "fail"
    assert status({"type": "file", "path": "nope.md"}, ctx) == "fail"
    assert status({"type": "file", "path": "README.md", "contains": "("}, ctx) == "error"


def test_file_brace_alternatives_must_all_exist(ctx):
    (ctx.root / "a.yaml").write_text("x")
    assert status({"type": "file", "path": "{a,b}.yaml"}, ctx) == "fail"
    (ctx.root / "b.yaml").write_text("x")
    assert status({"type": "file", "path": "{a,b}.yaml"}, ctx) == "pass"


# ---------------------------------------------------------------- absent
def test_absent_pass_fail_exclude_and_crash(ctx):
    (ctx.root / "web").mkdir()
    (ctx.root / "web/page.tsx").write_text("const x = 1;\n")
    (ctx.root / "tests").mkdir()
    (ctx.root / "tests/fixture.py").write_text("lorem ipsum\n")
    spec = {
        "type": "absent",
        "pattern": "lorem",
        "paths": ["web/**", "tests/**"],
        "exclude": ["tests/**"],
    }
    assert status(spec, ctx) == "pass"
    (ctx.root / "web/page.tsx").write_text("const t = 'lorem';\n")
    res = engine.run_check(spec, "RX", ctx)
    assert res.status == "fail" and "web/page.tsx:1" in res.reason
    # an empty scan proves nothing: it is an error, not a pass
    assert status({"type": "absent", "pattern": "x", "paths": ["missing/**"]}, ctx) == "error"


# ---------------------------------------------------------------- cli
def test_cli_exit_and_stdout(ctx):
    assert (
        status({"type": "cli", "cmd": "echo certified", "exit": 0, "stdout": "certified"}, ctx)
        == "pass"
    )
    assert status({"type": "cli", "cmd": "exit 3", "exit": 0}, ctx) == "fail"
    assert status({"type": "cli", "cmd": "echo no", "stdout": "^yes$"}, ctx) == "fail"
    assert status({"type": "cli", "cmd": "sleep 5", "timeout": 0.2}, ctx) == "error"


# ---------------------------------------------------------------- http
@pytest.fixture
def fake_http(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={"ok": True, "runs": [{"name": "a", "s": 2}]},
                headers={"x-content-type-options": "nosniff"},
            )
        if request.url.path == "/boom":
            raise httpx.ConnectError("refused")
        return httpx.Response(404, text="missing")

    real = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )


def test_http_status_json_headers(ctx, fake_http):
    ok = {
        "type": "http",
        "base": "api",
        "path": "/health",
        "status": 200,
        "headers": {"x-content-type-options": "nosniff"},
        "json": [
            {"path": "$.ok", "op": "==", "value": True},
            {"path": "$.runs[?(@.name=='a')].s", "op": ">=", "value": 2},
        ],
    }
    assert status(ok, ctx) == "pass"
    assert status({**ok, "json": [{"path": "$.ok", "op": "==", "value": False}]}, ctx) == "fail"
    assert status({"type": "http", "base": "api", "path": "/x", "status": 200}, ctx) == "fail"
    assert status({"type": "http", "base": "api", "path": "/boom"}, ctx) == "error"
    assert status({"type": "http", "base": "nobase", "path": "/"}, ctx) == "error"


def test_jsonpath_subset():
    doc = {"a": [{"n": "x", "v": 1}, {"n": "y", "v": 2}]}
    assert jsonpath.select(doc, "$.a[1].v") == [2]
    assert jsonpath.select(doc, "$.a[*].n") == ["x", "y"]
    assert jsonpath.evaluate(doc, {"path": "$.a", "op": "len>=", "value": 2})[0]
    with pytest.raises(ValueError):
        jsonpath.select(doc, "a.b")


# ---------------------------------------------------------------- db
def _sqlite(ctx, *stmts):
    import sqlite3

    con = sqlite3.connect(ctx.root / "c.db")
    for s in stmts:
        con.execute(s)
    con.commit()
    con.close()


def test_db_read_only_query(ctx):
    _sqlite(ctx, "CREATE TABLE result (status TEXT)", "INSERT INTO result VALUES ('pass')")
    q = "SELECT count(*) AS n FROM result WHERE status NOT IN ('pass','fail','na','error')"
    assert status({"type": "db", "sql": q, "expect": {"value": {"n": 0}}}, ctx) == "pass"
    _sqlite(ctx, "INSERT INTO result VALUES ('zero')")
    assert status({"type": "db", "sql": q, "expect": {"value": {"n": 0}}}, ctx) == "fail"
    # writes are refused before reaching the database; a bad table is a crash
    assert status({"type": "db", "sql": "DELETE FROM result"}, ctx) == "error"
    assert status({"type": "db", "sql": "SELECT 1; DROP TABLE result"}, ctx) == "error"
    assert status({"type": "db", "sql": "SELECT * FROM nope"}, ctx) == "error"


# ---------------------------------------------------------------- testset
def test_testset_counts_review_and_tamper(ctx, publish_set, monkeypatch):
    cases = [
        Case(
            id=f"q{i}",
            input={"q": i},
            expected={"answerable": i % 2 == 0},
            tags=["injection"] if i == 0 else [],
            source="llm",
        )
        for i in range(4)
    ]
    publish_set("rag/t", "rag", cases)
    ok = {
        "type": "testset",
        "name": "rag/*",
        "min_cases": 4,
        "all_reviewed": True,
        "min_where": {"expected.answerable == false": 2},
        "min_tagged": {"injection": 1},
        "checksum_valid": True,
    }
    assert status(ok, ctx) == "pass"
    assert status({**ok, "min_cases": 30}, ctx) == "fail"
    assert status({**ok, "reviewer_not": "^fixture$"}, ctx) == "fail"
    assert status({**ok, "sources": ["human"]}, ctx) == "fail"
    v1 = ctx.root / "testsets/rag/t/v1.json"
    v1.chmod(0o644)
    body = json.loads(v1.read_text())
    body["cases"][0]["input"] = {"q": "tampered"}
    v1.write_text(json.dumps(body))
    assert status(ok, ctx) == "error"  # checksum mismatch raises: a crash, never a pass
    assert status({"type": "testset", "name": "none/*"}, ctx) == "error"


# ---------------------------------------------------------------- run
@pytest.fixture
def run_db(ctx):
    from sqlmodel import Session

    from evalcore import db

    eng = db.get_engine(ctx.db_url)
    t0 = datetime(2026, 11, 29, tzinfo=UTC)

    def add(rid, certified, results, minutes=0, tv="t@1"):
        with Session(eng) as s:
            s.add(
                db.Run(
                    id=rid,
                    plugin="ml",
                    plugin_version="1",
                    testset_name="ml/s",
                    testset_version=1,
                    testset_checksum="c" * 64,
                    target_url="http://x?m=gbm",
                    target_version=tv,
                    config_hash="h",
                    seed=42,
                    started_at=t0 + timedelta(minutes=minutes),
                    finished_at=t0 + timedelta(minutes=minutes + 1),
                    certified=certified,
                )
            )
            for name, st, lo in results:
                s.add(
                    db.Result(
                        run_id=rid,
                        check_name=name,
                        level="run",
                        status=st,
                        reason=f"{name} reason",
                        evidence=f"run/{rid}",
                        ci_low=lo,
                        ci_high=lo,
                        value=None if st == "na" else 0.9,
                    )
                )
            s.commit()

    return add


def test_run_expectations(ctx, run_db):
    run_db("a", True, [("auc", "pass", 0.9), ("eo_gap", "na", None)])
    run_db("b", True, [("auc", "pass", 0.9), ("eo_gap", "na", None)], minutes=5)
    good = {
        "type": "run",
        "component": "ml",
        "target_label": "gbm",
        "expect": {
            "certified": True,
            "checks_present": ["auc"],
            "ci": True,
            "status": {"eo_gap": "na"},
            "identical_reruns": True,
            "exists_certified": True,
        },
    }
    assert status(good, ctx) == "pass"
    assert status({**good, "expect": {"certified": False}}, ctx) == "fail"
    assert status({**good, "expect": {"checks_present": ["f1"]}}, ctx) == "fail"
    assert status({**good, "expect": {"exists_not_certified": True}}, ctx) == "fail"
    run_db("c", True, [("auc", "fail", 0.9), ("eo_gap", "na", None)], minutes=9)
    res = engine.run_check({**good, "expect": {"identical_reruns": True}}, "RX", ctx)
    assert res.status == "fail" and "differ" in res.reason  # same inputs, different verdicts
    assert status({**good, "component": "rag"}, ctx) == "error"  # no runs: nothing proven


# ---------------------------------------------------------------- arch
def test_arch_git_diff(ctx):
    def git(*a):
        subprocess.run(["git", *a], cwd=ctx.root, check=True, capture_output=True)

    git("init", "-q")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "a")
    (ctx.root / "core").mkdir()
    (ctx.root / "core/x.py").write_text("x = 1\n")
    (ctx.root / "plugin.py").write_text("y = 1\n")
    git("add", ".")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "b")
    spec = {"type": "arch", "from_ref": "HEAD~1", "to_ref": "HEAD"}
    assert status({**spec, "paths": ["nothing/"]}, ctx) == "pass"
    assert status({**spec, "paths": ["core/"]}, ctx) == "fail"
    assert status({**spec, "paths": ["core/"], "from_ref": "nope"}, ctx) == "error"


# ---------------------------------------------------------------- manual
def test_manual_pending_confirmed_expired(ctx):
    spec = {"type": "manual", "prompt": "look at it"}
    assert status(spec, ctx, "R9") == "pending"
    now = datetime.now(UTC)
    ctx.confirmations["R9"] = {"by": "rita", "at": now.isoformat(), "note": "ok"}
    assert status(spec, ctx, "R9") == "pass"
    ctx.confirmations["R9"]["at"] = (now - timedelta(days=8)).isoformat()
    assert status(spec, ctx, "R9") == "pending"  # expired
    ctx.confirmations["R9"]["at"] = "not a date"
    assert status(spec, ctx, "R9") == "error"


# ---------------------------------------------------------------- test (pytest / junit)
def test_pytest_batch_pass_fail_and_missing(ctx):
    (ctx.root / "tests").mkdir()
    (ctx.root / "tests/test_demo.py").write_text(
        "def test_ok():\n    assert True\n\ndef test_bad():\n    assert False\n"
    )
    test_check.register({"target": "tests/test_demo.py::test_ok"}, ctx)
    assert status({"type": "test", "target": "tests/test_demo.py::test_ok"}, ctx) == "pass"
    assert status({"type": "test", "target": "tests/test_demo.py::test_bad"}, ctx) == "fail"
    assert status({"type": "test", "target": "tests/test_demo.py"}, ctx) == "fail"
    assert status({"type": "test", "target": "tests/test_demo.py::test_gone"}, ctx) == "error"


def test_parse_playwright_and_vitest_junit(tmp_path):
    xml = (
        '<testsuites><testsuite><testcase classname="two-click.spec.ts" '
        'name="release → failing case in exactly two clicks"/>'
        '<testcase classname="two-click.spec.ts" name="N/A renders"><failure/></testcase>'
        "</testsuite></testsuites>"
    )
    cases = test_check.parse_junit(xml, "playwright", tmp_path)
    assert [c.file for c in cases] == ["web/e2e/two-click.spec.ts"] * 2
    picked = test_check.select(cases, "web/e2e/two-click.spec.ts", "two clicks")
    assert [c.status for c in picked] == ["passed"]
    v = test_check.parse_junit(
        '<testsuite><testcase classname="tests/honesty.test.tsx" '
        'name="NA &gt; is not 0"/></testsuite>',
        "vitest",
        tmp_path,
    )
    assert v[0].file == "web/tests/honesty.test.tsx"


# ---------------------------------------------------------------- unknown type
def test_unknown_check_type_is_an_error(ctx):
    assert status({"type": "vibes"}, ctx) == "error"
