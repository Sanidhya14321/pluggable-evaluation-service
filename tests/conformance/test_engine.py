"""Rule aggregation, exit codes, report writing, history storage, diff and the CLI."""

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from conformance import engine, render, store
from conformance.cli import app
from conformance.model import CheckResult, RuleResult, exit_code, rule_status

REPO = Path(__file__).resolve().parents[2]


def C(s):
    return CheckResult("file", s, s)


def test_rule_status_precedence():
    assert rule_status([C("pass"), C("pass")]) == "PASS"
    assert rule_status([C("pass"), C("pending")]) == "MANUAL-PENDING"
    assert rule_status([C("pending"), C("error")]) == "ERROR"
    assert rule_status([C("error"), C("fail")]) == "FAIL"
    assert rule_status([]) == "ERROR"  # a rule with no checks proves nothing


def test_exit_code_only_must_rules_gate():
    must_ok = RuleResult("R1", "a", "r", "must", "PASS")
    should_bad = RuleResult("R2", "a", "r", "should", "FAIL")
    must_pending = RuleResult("R3", "a", "r", "must", "MANUAL-PENDING")
    assert exit_code([must_ok, should_bad]) == 0
    assert exit_code([must_ok, must_pending]) == 1


def test_repo_rulebook_loads_and_is_well_formed():
    book = engine.load_rulebook(REPO / "conformance/rulebook.yaml")
    assert len(book["rules"]) >= 90
    assert {r["severity"] for r in book["rules"]} <= {"must", "should"}


def test_rulebook_rejects_duplicates_and_unknown_types(tmp_path):
    rule = {
        "id": "R1",
        "area": "a",
        "requirement": "r",
        "source": "s",
        "severity": "must",
        "checks": [{"type": "file", "path": "x"}],
    }
    p = tmp_path / "r.yaml"
    p.write_text(yaml.safe_dump({"rules": [rule, rule]}))
    with pytest.raises(ValueError, match="duplicate"):
        engine.load_rulebook(p)
    p.write_text(yaml.safe_dump({"rules": [{**rule, "checks": [{"type": "vibes"}]}]}))
    with pytest.raises(KeyError):
        engine.load_rulebook(p)


def _book(tmp_path):
    (tmp_path / "ok.md").write_text("# ok\n")
    rules = [
        {
            "id": "R1",
            "area": "core.a",
            "requirement": "exists",
            "source": "s",
            "severity": "must",
            "checks": [{"type": "file", "path": "ok.md"}],
        },
        {
            "id": "R2",
            "area": "core.b",
            "requirement": "missing",
            "source": "s",
            "severity": "should",
            "checks": [{"type": "file", "path": "gone.md"}],
        },
        {
            "id": "R3",
            "area": "doc",
            "requirement": "crash",
            "source": "s",
            "severity": "must",
            "checks": [
                {"type": "cli", "cmd": "true"},
                {"type": "file", "path": "ok.md", "contains": "["},
            ],
        },
    ]
    p = tmp_path / "rulebook.yaml"
    p.write_text(yaml.safe_dump({"version": 1, "rules": rules}))
    return p


def test_cli_check_writes_reports_history_and_exit_code(tmp_path, monkeypatch):
    monkeypatch.setattr("conformance.cli.ROOT", tmp_path)
    db = f"sqlite:///{tmp_path}/h.db"
    args = [
        "check",
        "--rulebook",
        str(_book(tmp_path)),
        "--out-dir",
        str(tmp_path / "rep"),
        "--evidence-dir",
        str(tmp_path / "ev"),
        "--db-url",
        db,
    ]
    res = CliRunner().invoke(app, args)
    assert res.exit_code == 1, res.output  # R3 crashed → ERROR → counts as fail
    assert "ERROR" in res.output and "FAIL" in res.output
    report = json.loads(next((tmp_path / "rep").glob("*.json")).read_text())
    assert {r["id"]: r["status"] for r in report["rules"]} == {
        "R1": "PASS",
        "R2": "FAIL",
        "R3": "ERROR",
    }
    assert (tmp_path / "ev/R3/latest.txt").read_text().count("error") >= 1
    eng = store.engine(db)
    assert store.count(eng) == 1 and store.latest(eng)["id"] == report["id"]
    assert [h["status"] for h in store.rule_history(eng, "R3")] == ["ERROR"]
    only = CliRunner().invoke(app, [*args, "--rule", "R1"])
    assert only.exit_code == 0, only.output


def test_diff_shows_moved_rules():
    a = {
        "rules": [
            {"id": "R1", "status": "FAIL", "reason": "x"},
            {"id": "R2", "status": "PASS", "reason": ""},
        ],
        "summary": {"PASS": 1, "total": 2, "must_passed": 1, "must_total": 2},
    }
    b = {
        "rules": [
            {"id": "R1", "status": "PASS", "reason": ""},
            {"id": "R3", "status": "FAIL", "reason": "new gap"},
        ],
        "summary": {"PASS": 1, "total": 2, "must_passed": 1, "must_total": 2},
    }
    out = render.diff(a, b)
    assert "~ R1 FAIL → PASS" in out and "+ R3 new rule: FAIL" in out
    assert "- R2 removed (was PASS)" in out


def test_confirm_records_and_rejects_non_manual(tmp_path, monkeypatch):
    monkeypatch.setattr("conformance.cli.CONFIRM_FILE", tmp_path / "c.json")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    res = CliRunner().invoke(app, ["confirm", "R00", "--by", "rita", "--note", "read the PDF"])
    assert res.exit_code == 0, res.output
    assert json.loads((tmp_path / "c.json").read_text())["R00"]["by"] == "rita"
    assert CliRunner().invoke(app, ["confirm", "R01", "--by", "rita"]).exit_code == 2
