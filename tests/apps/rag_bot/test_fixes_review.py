"""Fixes from the fresh-context review (2026-11-29): quota protection in the LLM client,
source labels on chunks, prompt rules, truncation detection, provenance in /config."""

import json

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from rag_bot.app import create_app
from rag_bot.index import Index, build_or_load
from rag_bot.ingest import parse_doc
from rag_bot.llm import LLMClient, LLMError
from rag_bot.prompt import REFUSAL, build_messages, system_prompt
from tuning.retrieval_eval import first_rank

MSG = [{"role": "user", "content": "q"}]
OK = {"choices": [{"message": {"content": "A [D#s1]."}, "finish_reason": "stop"}], "model": "m"}


def _client(tmp_path, handler, **kw) -> tuple[LLMClient, list]:
    calls = []

    def h(request):
        calls.append(1)
        return handler(request)

    c = LLMClient("m", "http://llm/v1", cache_dir=tmp_path, transport=httpx.MockTransport(h), **kw)
    c.sleep = lambda s: None
    return c, calls


# ---- LLM client: never spend quota on a call that cannot succeed


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_client_errors_are_not_retried(tmp_path, code):
    c, calls = _client(tmp_path, lambda r: httpx.Response(code, text="bad key"))
    with pytest.raises(LLMError, match=f"HTTP {code}"):
        c.complete(MSG)
    assert len(calls) == 1  # was 2: raise_for_status() raised an httpx.HTTPError → retried


def test_server_error_is_still_retried_once(tmp_path):
    seq = iter([httpx.Response(503, text="busy"), httpx.Response(200, json=OK)])
    c, calls = _client(tmp_path, lambda r: next(seq))
    assert c.complete(MSG).content == "A [D#s1]."
    assert len(calls) == 2


@pytest.mark.parametrize(
    "resp",
    [
        httpx.Response(200, text="<html>proxy error</html>"),  # not JSON
        httpx.Response(200, json={"error": "x"}),  # no choices
        httpx.Response(200, json={"choices": []}),  # empty choices
        httpx.Response(200, json={"choices": [None]}),
    ],
)
def test_malformed_body_is_an_llm_error_not_a_crash(tmp_path, resp):
    c, _ = _client(tmp_path, lambda r: resp)
    with pytest.raises(LLMError):
        c.complete(MSG)
    assert not list(tmp_path.glob("*.json"))  # nothing cached


def test_circuit_breaker_stops_calling_a_dead_provider(tmp_path):
    now = [0.0]
    c, calls = _client(tmp_path, lambda r: httpx.Response(401, text="invalid key"))
    c.clock = lambda: now[0]
    for _ in range(3):
        with pytest.raises(LLMError, match="HTTP 401"):
            c.complete(MSG)
    assert len(calls) == 3
    for _ in range(27):  # the rest of a 30-question run costs no API calls
        with pytest.raises(LLMError, match="circuit open"):
            c.complete(MSG)
    assert len(calls) == 3
    now[0] = 61.0  # after the cooldown it tries again
    with pytest.raises(LLMError, match="HTTP 401"):
        c.complete(MSG)
    assert len(calls) == 4


def test_breaker_counts_consecutive_failures_only(tmp_path):
    seq = iter(
        [httpx.Response(401), httpx.Response(401), httpx.Response(200, json=OK)]
        + [httpx.Response(401)] * 2
    )
    c, calls = _client(tmp_path, lambda r: next(seq))
    for i in range(5):
        msg = [{"role": "user", "content": str(i)}]
        if i == 2:
            c.complete(msg)
        else:
            with pytest.raises(LLMError, match="HTTP 401"):  # never "circuit open"
                c.complete(msg)
    assert len(calls) == 5


def test_truncated_answer_does_not_open_the_breaker(tmp_path):
    cut = {"choices": [{"message": {"content": "A"}, "finish_reason": "length"}]}
    c, calls = _client(tmp_path, lambda r: httpx.Response(200, json=cut))
    for _ in range(5):
        with pytest.raises(LLMError, match="truncated"):
            c.complete(MSG)
    assert len(calls) == 5  # the provider works; the breaker is for a failing provider


def test_cache_write_is_atomic_and_leaves_no_temp_files(tmp_path):
    c, _ = _client(tmp_path, lambda r: httpx.Response(200, json=OK))
    c.complete(MSG)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert len(files) == 1 and files[0].endswith(".json")
    assert json.loads((tmp_path / files[0]).read_text())["content"] == "A [D#s1]."


def test_public_settings_never_include_the_key():
    c = LLMClient("m", "http://llm/v1", api_key="secret-key", seed=None, reasoning_effort="minimal")
    assert c.public() == {
        "model": "m",
        "temperature": 0,
        "max_tokens": 400,
        "reasoning_effort": "minimal",
    }
    assert "secret-key" not in json.dumps(c.public())


# ---- ingest: source label


def _doc(tmp_path, source: str | None):
    fm = (
        f'---\ntitle: "Travel"\nsource: "{source}"\n---\n'
        if source
        else "---\ntitle: Travel\n---\n"
    )
    p = tmp_path / "corpus" / "T-1.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text(fm + "\n## Hotels\n\nUp to 200 USD per night for hotels on business trips.\n")
    return p


def test_source_label_prefixes_chunks_and_keeps_ids(tmp_path):
    p = _doc(tmp_path, "gitlab")
    plain = parse_doc(p, p.parent)
    labelled = parse_doc(p, p.parent, source_labels={"gitlab": "GitLab"})
    assert [c.chunk_id for c in plain] == [c.chunk_id for c in labelled]  # gold labels survive
    assert labelled[0].text.startswith("GitLab: Travel > Hotels")
    assert plain[0].text.startswith("Travel > Hotels")
    assert labelled[0].content_sha256 != plain[0].content_sha256  # so the index re-embeds


def test_unknown_or_missing_source_is_unlabelled(tmp_path):
    for src in (None, "other"):
        p = _doc(tmp_path, src)
        assert parse_doc(p, p.parent, source_labels={"gitlab": "GitLab"})[0].text.startswith(
            "Travel > Hotels"
        )


# ---- prompt


def test_prompt_allows_partial_answers_and_forbids_claimed_absence():
    s = system_prompt()
    assert "answer only part of it" in s and "do not cover" in s
    assert "Never say a policy does not specify" in s
    assert REFUSAL in s


def test_context_block_does_not_repeat_the_title(real_index):
    from rag_bot.retrieve import search

    hits = search(real_index, "hotel limit", top_k=2)
    user = build_messages("hotel limit", hits)[1]["content"]
    for h in hits:
        assert f'id="{h.chunk_id}"\n{h.text}' in user
        assert user.count(h.text.split("\n", 1)[0]) == 1  # title line once, inside the text


# ---- index: truncation detection


class _Fake:
    model_id, revision, query_instruction = "fake", "0", ""

    def encode(self, texts, *, query=False):
        return np.ones((len(texts), 3), dtype=np.float32) / np.sqrt(3)

    def over_limit(self, texts):
        return [i for i, t in enumerate(texts) if "LONG" in t]


def test_chunks_over_the_embedder_limit_are_reported(tmp_path):
    corpus = tmp_path / "c"
    corpus.mkdir()
    (corpus / "A-1.md").write_text(
        "# A\n\n## 1. Short\n\nfine text here.\n\n## 2. Long\n\nLONG text.\n"
    )
    cfg = {
        "embedding": {"model": "fake", "revision": "0"},
        "corpus_dir": corpus,
        "cache_dir": tmp_path / "idx",
        "retrieval": {"split_tokens": 350},
    }
    idx: Index = build_or_load(cfg, embedder=_Fake())
    assert idx.truncated == ["A-1#s2"]
    assert build_or_load(cfg, embedder=_Fake()).truncated == ["A-1#s2"]  # from the cache too


# ---- app: provenance


def test_config_reports_llm_settings_without_key(real_index, monkeypatch):
    monkeypatch.setenv("RAG_LLM_MODEL", "pinned-model")
    monkeypatch.setenv("RAG_LLM_BASE_URL", "http://llm/v1")
    monkeypatch.setenv("RAG_LLM_API_KEY", "secret-key")
    monkeypatch.setenv("RAG_LLM_SEED", "")
    app = create_app(index=real_index, llm=None)
    body = TestClient(app).get("/config").json()
    assert body["llm"]["model"] == "pinned-model" and "seed" not in body["llm"]
    assert "secret-key" not in json.dumps(body)


# ---- offline retrieval eval


def test_first_rank_wildcards():
    ids = ["A#s1", "B#x/y-p1", "B#x/y-p2"]
    assert first_rank(ids, ["B#x/y*"]) == 2
    assert first_rank(ids, ["B#x"]) is None  # exact unless "*"
    assert first_rank(ids, ["C#*", "A#s1"]) == 1


def test_citation_example_is_a_real_id_from_the_context(real_index):
    from rag_bot.retrieve import search

    hits = search(real_index, "hotel limit", top_k=3)
    sys_msg = build_messages("hotel limit", hits)[0]["content"]
    assert f"e.g. [{hits[0].chunk_id}]" in sys_msg
    assert "POL-002#s1" not in system_prompt()  # no corpus-specific id baked into the prompt


def test_rate_limit_error_names_the_quota(tmp_path):
    body = '{"error": {"details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerModel"}]},'
    body += ' {"retryDelay": "3600s"}]}}'
    c, calls = _client(tmp_path, lambda r: httpx.Response(429, text=body))
    with pytest.raises(LLMError, match="quota GenerateRequestsPerDayPerModel"):
        c.complete(MSG)
    assert len(calls) == 1
