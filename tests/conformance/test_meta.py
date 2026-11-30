"""The evaluator-accuracy benchmark (conformance/meta): its scoring math, and proof that it has
teeth: a deliberately broken check must show up as false passes / wrong N/A, never as 100%."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from conformance.meta import core, rag
from conformance.meta.report import OUT
from evalcore import registry
from evalcore.models import Verdict
from evalcore.plugin_api import FunctionCheck


def _row(expected: str, got: str) -> dict:
    return {"check": "c", "level": "case", "case": "x", "expected": expected, "got": got}


def test_score_hand_computed():
    rows = [
        _row("fail", "fail"),
        _row("fail", "pass"),
        _row("pass", "pass"),
        _row("pass", "pass"),
        _row("pass", "fail"),
        _row("na", "na"),
    ]
    s = core.score(rows)
    assert (s["sensitivity"]["k"], s["sensitivity"]["n"]) == (1, 2)
    assert (s["specificity"]["k"], s["specificity"]["n"]) == (2, 3)
    assert (s["na_accuracy"]["k"], s["na_accuracy"]["n"]) == (1, 1)
    assert s["agreement"]["value"] == pytest.approx(4 / 6)
    assert (s["false_passes"], s["false_alarms"]) == (1, 1)
    assert s["agreement"]["low_confidence"] is True  # n = 6 < 30
    lo, hi = s["agreement"]["ci"]
    assert 0 <= lo <= 4 / 6 <= hi <= 1


def test_rate_of_nothing_is_none_not_zero():
    r = core._rate([], seed=42)
    assert r["value"] is None and r["n"] == 0 and r["low_confidence"] is True


def test_all_successes_get_an_exact_interval_not_a_collapsed_bootstrap():
    r = core._rate([1] * 8, seed=42)  # 8/8: Clopper-Pearson lower bound 0.025^(1/8) = 0.6306
    assert r["ci"] == [0.6306, 1.0] and r["ci_method"] == "clopper-pearson"
    r = core._rate([0] * 8, seed=42)
    assert r["ci"] == [0.0, 0.3694] and r["value"] == 0.0
    assert core._rate([1, 0, 1, 1], seed=42)["ci_method"] == "bootstrap"


def _scenario(name: str) -> core.Scenario:
    return next(s for s in rag.scenarios() if s.name == name)


def test_clean_rag_target_certifies_and_every_verdict_matches():
    r = core.run_scenario("rag", rag.SET, _scenario("clean"))
    assert r["certified_got"] is True and r["rows"]
    assert [x for x in r["rows"] if x["got"] != x["expected"]] == []


def _with_check(monkeypatch, plugin: str, name: str, fn) -> None:
    real = registry.get_plugin(plugin)
    checks = [FunctionCheck(c.name, c.level, fn) if c.name == name else c for c in real.checks]
    broken = replace(real, checks=checks)
    monkeypatch.setattr(core.registry, "get_plugin", lambda n: broken if n == plugin else real)


def test_a_check_that_always_passes_is_caught_as_false_passes(monkeypatch):
    _with_check(
        monkeypatch, "rag", "context_recall", lambda c, o, ctx: Verdict.passed("ok", ctx.ref(c))
    )
    rows = core.run_scenario("rag", rag.SET, _scenario("retrieval_miss"))["rows"]
    recall = [x for x in rows if x["check"] == "context_recall"]
    missed = [x for x in recall if x["expected"] == "fail"]
    assert missed and all(x["got"] == "pass" for x in missed)
    assert core.score(recall)["false_passes"] == len(missed)
    assert core.score(recall)["na_accuracy"]["value"] < 1  # it also stopped saying N/A


def test_a_zero_instead_of_na_is_caught(monkeypatch):
    real = next(c for c in registry.get_plugin("rag").checks if c.name == "mrr")

    def zero_not_na(case, obs, ctx):  # violates CLAUDE.md rule 3
        if not case.expected.get("answerable"):
            return Verdict.failed("RR 0", ctx.ref(case), value=0.0)
        return real.fn(case, obs, ctx)

    _with_check(monkeypatch, "rag", "mrr", zero_not_na)
    rows = [
        x
        for x in core.run_scenario("rag", rag.SET, _scenario("clean"))["rows"]
        if x["check"] == "mrr"
    ]
    s = core.score(rows)
    assert s["na_accuracy"]["k"] == 0 and s["na_accuracy"]["n"] > 0
    assert s["specificity"]["value"] == 1  # answerable cases still scored correctly


def test_committed_report_matches_its_schema_and_is_honest():
    r = json.loads(OUT.read_text())
    assert r["kind"] == "evaluator-accuracy" and r["seed"] == 42 and r["not_measured"]
    for p in r["plugins"]:
        assert p["testset_checksum"] and p["scenarios"]
        dec = p["decision_accuracy"]
        assert dec["n"] == len(p["scenarios"]) and dec["low_confidence"] == (dec["n"] < 30)
        for c in p["checks"]:
            for k in ("sensitivity", "specificity", "na_accuracy"):
                v = c[k]
                assert v["value"] is None if v["n"] == 0 else v["value"] == v["k"] / v["n"]


def _client(eng_url: str = "sqlite://"):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine

    from conformance import api

    router = api.meta_router(create_engine(eng_url))
    registry.check_read_only("meta", router)  # evalcore mounts only read-only extensions
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_meta_route_serves_the_report_and_an_empty_state(tmp_path, monkeypatch):
    from conformance.meta import report

    assert _client().get("/meta/evaluator").json()["report"]["kind"] == "evaluator-accuracy"
    monkeypatch.setattr(report, "OUT", tmp_path / "missing.json")
    assert _client().get("/meta/evaluator").json() == {"report": None}
