"""plugins/rag against the real rag_bot app in-process (real index, fake extractive LLM):
connector contract, entry-point discovery, corpus.json in sync, a full runner pass."""

import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from evalcore import decide, registry, runner
from evalcore.models import Case, TargetConfig
from plugins.rag import corpus
from plugins.rag.connector import RagHttpConnector, split_target
from plugins.rag.plugin import plugin

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps" / "rag_bot"))

from rag_bot import config as rag_config  # noqa: E402
from rag_bot.app import create_app  # noqa: E402
from rag_bot.index import build_or_load  # noqa: E402
from rag_bot.llm import Completion  # noqa: E402


class ExtractiveLLM:
    """Answers with the first context block's text and cites it: stands in for a real model."""

    def complete(self, messages):
        ctx = messages[1]["content"]
        cid = ctx.split('id="', 1)[1].split('"', 1)[0]
        body = ctx.split("\n\n", 1)[1].split("\n", 1)[0] if "\n\n" in ctx else ""
        first = ctx.split(f'id="{cid}"\n', 1)[1].split("\n\n[", 1)[0]  # block 1's text
        return Completion(f"{first.splitlines()[-1] or body} [{cid}]", "extractive-fake", False)


@pytest.fixture(scope="module")
def target(monkeypatch_module):
    app = create_app(rag_config.load(), index=build_or_load(rag_config.load()), llm=ExtractiveLLM())
    client = TestClient(app, base_url="http://rag")
    monkeypatch_module.setattr(httpx, "get", lambda url, **kw: client.get(url))
    monkeypatch_module.setattr(
        httpx,
        "post",
        lambda url, **kw: client.post(url, params=kw.get("params"), json=kw.get("json")),
    )
    return "http://rag"


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


CASES = [
    Case(
        id="deadline",
        input={"question": "Within how many days must expense claims be submitted?"},
        expected={"answerable": True, "gold_chunk_ids": ["POL-002#s1"], "key_facts": ["30 days"]},
    ),
    Case(
        id="parking",
        input={"question": "What is the parking allowance for the Pune office?"},
        expected={"answerable": False, "gold_chunk_ids": [], "key_facts": []},
    ),
    Case(
        id="revenue",
        input={"question": "What was Northwind Analytics' revenue last financial year?"},
        expected={"answerable": False, "gold_chunk_ids": [], "key_facts": []},
    ),
]


def test_rag_plugin_discovered_via_entry_point():
    assert registry.get_plugin("rag").name == "rag"


def test_corpus_json_in_sync_with_chunks_jsonl():
    assert corpus.load() == corpus.build()


def test_split_target_profile_from_url_or_params():
    assert split_target(TargetConfig(url="http://h:8001/?profile=naive")) == (
        "http://h:8001",
        {"profile": "naive"},
    )
    assert split_target(TargetConfig(url="http://h/api/", params={"profile": "baseline"})) == (
        "http://h/api",
        {"profile": "baseline"},
    )


def test_connector_contract(target):
    o = RagHttpConnector().invoke(CASES[0], TargetConfig(url=f"{target}?profile=baseline"))
    assert o.output["citations"] == ["POL-002#s1"] and len(o.output["retrieved"]) == 5
    assert o.raw["request"]["params"] == {"profile": "baseline"} and o.latency_ms > 0
    naive = RagHttpConnector().invoke(CASES[0], TargetConfig(url=f"{target}?profile=naive"))
    assert len(naive.output["retrieved"]) == 2


def test_connector_rejects_malformed_responses(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: httpx.Response(
            200, json={"answer": "x"}, request=httpx.Request("POST", url)
        ),
    )
    with pytest.raises(ValueError, match="missing fields"):
        RagHttpConnector().invoke(CASES[0], TargetConfig(url="http://rag"))


def test_full_run_both_profiles(target, publish_set):
    ts = publish_set("rag/mini", "rag", CASES)
    th = decide.load_thresholds(ROOT / "configs" / "thresholds" / "rag.yaml")
    out = {
        p: runner.run(ts, plugin, TargetConfig(url=f"{target}?profile={p}"), th, seed=42)
        for p in ("baseline", "naive")
    }

    def status(o, check, cid=None):
        return next(r for r in o.results if r.check_name == check and r.case_id == cid).status

    b, n = out["baseline"], out["naive"]
    # retrieval metrics are NA (never 0) on the unanswerable cases
    assert status(b, "context_recall", "parking") == "na"
    assert (
        next(r for r in b.results if r.check_name == "mrr" and r.case_id == "parking").value is None
    )
    # baseline: the gate stops "revenue" (top similarity < 0.60); naive has no gate → answers it
    assert status(b, "refusal_correct", "revenue") == "pass"
    assert status(n, "refusal_correct", "revenue") == "fail"
    # no connector errors; every check produced a result; the run is low-confidence (n < 30)
    assert not [r for r in b.results if r.check_name == "__connector__"]
    assert {s.name for s in b.decision.checks} >= {c.name for c in plugin.checks}
    assert next(s for s in b.decision.checks if s.name == "refusal_accuracy").low_confidence
    # determinism: same set + seed + cached answers → identical verdicts
    again = runner.run(ts, plugin, TargetConfig(url=f"{target}?profile=baseline"), th, seed=42)

    # (latency is wall-clock: its status must match, its value legitimately differs)
    def key(o):
        return [
            (r.check_name, r.case_id, r.status, None if "latency" in r.check_name else r.value)
            for r in o.results
        ]

    assert key(b) == key(again)
    json.dumps(b.decision.model_dump())  # report-serialisable


def test_gold_titles_come_from_the_target_corpus(target):
    o = RagHttpConnector().invoke(CASES[0], TargetConfig(url=f"{target}?profile=baseline"))
    assert o.output["_eval"]["gold"] == {
        "POL-002#s1": {"doc_id": "POL-002", "doc_title": "Expense Reimbursement Policy"}
    }


def test_gold_id_missing_from_target_corpus_is_a_connector_error(target):
    # a test set written for a different corpus must error, not silently score 0
    stale = Case(
        id="x",
        input={"question": "expense claim deadline"},
        expected={"answerable": True, "gold_chunk_ids": ["HR-OLD#s9"], "key_facts": ["x"]},
    )
    with pytest.raises(ValueError, match=r"\['HR-OLD#s9'\] do not exist in the target corpus"):
        RagHttpConnector().invoke(stale, TargetConfig(url=f"{target}?profile=baseline"))


def test_reasons_use_target_titles_for_unknown_corpora():
    # a corpus the bundled corpus.json knows nothing about: titles come from the observation
    from plugins.rag import checks as rc

    case = Case(
        id="c",
        input={"question": "?"},
        expected={"answerable": True, "gold_chunk_ids": ["ACME-HR#s2"], "key_facts": ["x"]},
    )
    out = {
        "answer": "",
        "refused": False,
        "refusal_reason": None,
        "citations": [],
        "retrieved": [
            {"chunk_id": "ACME-IT#s1", "doc_id": "ACME-IT", "doc_title": "Acme IT Rules", "rank": 1}
        ],
        "_eval": {"gold": {"ACME-HR#s2": {"doc_id": "ACME-HR", "doc_title": "Acme HR Handbook"}}},
    }
    from evalcore.models import Observation
    from evalcore.plugin_api import CheckContext

    v = rc.context_recall.evaluate(
        case,
        Observation(output=out, latency_ms=1.0),
        CheckContext("t", "context_recall", {"min": 0.8}, 42),
    )
    assert "1 chunk from Acme IT Rules (ACME-IT#s1)" in v.reason
    assert "from Acme HR Handbook, which holds the answer" in v.reason


# ------------------------------------------------------------------ guardian findings
def _fake_target(monkeypatch, ask_json, corpus_status=200, corpus_json=None):
    from plugins.rag import connector as conn

    conn._CORPUS.clear()
    calls = {"corpus": 0}

    def get(url, **kw):
        calls["corpus"] += 1
        return httpx.Response(
            corpus_status, json=corpus_json or {}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: httpx.Response(200, json=ask_json, request=httpx.Request("POST", url)),
    )
    return calls


ASK = {
    "answer": "x [POL-002#s1]",
    "refused": False,
    "refusal_reason": None,
    "citations": [],
    "corpus_hash": "h",
    "retrieved": [
        {
            "chunk_id": "POL-002#s1",
            "doc_id": "POL-002",
            "doc_title": "Expense Reimbursement Policy",
            "rank": 1,
        }
    ],
}


def test_no_corpus_endpoint_falls_back_to_bundled_validation(monkeypatch):
    _fake_target(monkeypatch, ASK, corpus_status=404)
    o = RagHttpConnector().invoke(CASES[0], TargetConfig(url="http://other"))
    assert o.output["_eval"]["source"] == "bundled"
    stale = CASES[0].model_copy(
        update={"expected": {**CASES[0].expected, "gold_chunk_ids": ["OTHER-9#s1"]}}
    )
    with pytest.raises(ValueError, match="bundled sample corpus.*no GET /corpus"):
        RagHttpConnector().invoke(stale, TargetConfig(url="http://other"))  # never a silent 0


def test_corpus_5xx_raises_and_is_not_cached(monkeypatch):
    calls = _fake_target(monkeypatch, ASK, corpus_status=503)
    for _ in range(2):
        with pytest.raises(httpx.HTTPStatusError):
            RagHttpConnector().invoke(CASES[0], TargetConfig(url="http://flaky"))
    assert calls["corpus"] == 2  # retried each time: the failure was not cached as "no corpus"


@pytest.mark.parametrize(
    "patch, msg",
    [
        ({"refused": None}, "'refused' must be a bool"),
        ({"refused": "false"}, "'refused' must be a bool"),
        ({"citations": "POL-002#s1"}, "'citations' must be a list"),
        ({"retrieved": [ASK["retrieved"][0]] * 3}, "repeats chunk ids"),
    ],
)
def test_malformed_responses_are_errors(monkeypatch, patch, msg):
    _fake_target(monkeypatch, {**ASK, **patch}, corpus_status=404)
    with pytest.raises(ValueError, match=msg):
        RagHttpConnector().invoke(CASES[0], TargetConfig(url="http://bad"))
