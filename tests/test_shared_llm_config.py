"""One LLM configuration for the whole application: LLM_MODEL, LLM_BASE_URL, LLM_API_KEY,
LLM_API_KEY_FALLBACK, LLM_SEED. Every client resolves them; a per-service variable overrides."""

import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
SHARED = {
    "LLM_MODEL": "gemini-3.5-flash-lite",
    "LLM_BASE_URL": GEMINI,
    "LLM_API_KEY": "k1",
    "LLM_API_KEY_FALLBACK": "k2",
    "LLM_SEED": "",
}


@pytest.fixture
def shared_env(monkeypatch):
    import os

    for k in [
        k
        for k in os.environ
        if k.startswith(
            ("RAG_LLM_", "CHAT_LLM_", "ASSISTANT_LLM_", "CHAT_SIM_", "CHAT_JUDGE_", "LLM_")
        )
    ]:
        monkeypatch.delenv(k)
    for k, v in SHARED.items():
        monkeypatch.setenv(k, v)


def _client(app: str):
    sys.path.insert(0, str(ROOT / "apps" / app))
    mod = __import__(f"{app}.llm", fromlist=["LLMClient"])
    return mod.LLMClient.from_env({})


@pytest.mark.parametrize("app", ["rag_bot", "chat_bot", "assistant"])
def test_every_bot_uses_the_shared_config(shared_env, app):
    c = _client(app)
    assert (c.model, c.base_url, c.api_key, c.fallback_api_key, c.seed) == (
        "gemini-3.5-flash-lite",
        GEMINI,
        "k1",
        "k2",
        None,
    )


def test_a_per_service_variable_still_overrides(shared_env, monkeypatch):
    monkeypatch.setenv("RAG_LLM_MODEL", "other-model")
    assert _client("rag_bot").model == "other-model"


@pytest.mark.parametrize("prefix", ["CHAT_SIM", "CHAT_JUDGE"])
def test_simulator_and_judge_use_the_shared_config(shared_env, prefix):
    from plugins.chat.llm import PinnedLLM

    c = PinnedLLM.from_env(prefix)
    assert (c.model, c.base_url, c.api_key, c.fallback_api_key, c.send_seed) == (
        "gemini-3.5-flash-lite",
        GEMINI,
        "k1",
        "k2",
        False,
    )


def test_evaluator_switches_to_the_fallback_on_a_daily_quota(shared_env, tmp_path):
    from plugins.chat.llm import PinnedLLM

    keys = []

    def handler(r):
        keys.append(r.headers["authorization"])
        if keys[-1] == "Bearer k1":
            return httpx.Response(
                429, text='{"quotaId": "GenerateRequestsPerDayPerProjectPerModel"}'
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    c = PinnedLLM.from_env("CHAT_SIM")
    c.cache_dir, c.transport = tmp_path, httpx.MockTransport(handler)
    assert c.complete([{"role": "user", "content": "q"}], 1)[0] == "ok"
    assert keys == ["Bearer k1", "Bearer k2"]


def test_core_client_uses_the_same_base_url_convention_and_omits_seed(
    shared_env, tmp_path, monkeypatch
):
    from evalcore import llm

    sent = []

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.append((url, json, headers))
        if headers["Authorization"] == "Bearer k1":
            return httpx.Response(
                429,
                text="GenerateRequestsPerDayPerProjectPerModel",
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "hi"}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    c = llm.LLMClient.from_env()
    c.cache_dir = tmp_path
    assert c.complete([{"role": "user", "content": "q"}]) == "hi"
    assert sent[0][0] == f"{GEMINI}/chat/completions" and "seed" not in sent[0][1]
    assert [h["Authorization"] for _, _, h in sent] == ["Bearer k1", "Bearer k2"]
    assert json.loads((next(tmp_path.iterdir())).read_text())["content"] == "hi"


def test_plugin_llm_models_are_recorded_on_the_run(shared_env, tmp_path):
    """R32: a plugin's judge/simulator model id reaches Run.llm_model (and the report header),
    also when the answer comes from the cache."""
    from evalcore import llm
    from plugins.chat.llm import PinnedLLM

    c = PinnedLLM.from_env("CHAT_JUDGE")
    c.cache_dir = tmp_path
    key = c.cache_key([{"role": "user", "content": "q"}], 1)
    (tmp_path / f"{key}.json").write_text(json.dumps({"content": "cached"}))
    llm.start_run(42)
    assert c.complete([{"role": "user", "content": "q"}], 1)[0] == "cached"
    assert llm.used_models() == ["gemini-3.5-flash-lite"]
    llm.end_run()
