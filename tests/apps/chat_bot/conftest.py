"""chat_bot is a separate service; make its package importable. Fakes for the embedder, the
scope gate and the upstream LLM, so the tests need no model download and make no real call."""

import json
import sys
from pathlib import Path

import httpx
import numpy as np
import pytest

APP = Path(__file__).resolve().parents[3] / "apps" / "chat_bot"
sys.path.insert(0, str(APP))

from chat_bot import config  # noqa: E402
from chat_bot.llm import LLMClient  # noqa: E402
from chat_bot.scope_gate import Gate  # noqa: E402

OOS_WORDS = ("gold", "weather", "stocks", "joke", "loan")
IN_WORDS = ("card", "transfer", "top", "fee", "refund", "pin", "account")


class FakeEmbedder:
    """2-d vectors: out-of-scope words → (1, 0), in-scope words → (0, 1), else in between."""

    def encode(self, texts):
        out = []
        for t in texts:
            low = t.lower()
            if any(w in low for w in OOS_WORDS):
                out.append([1.0, 0.0])
            elif any(w in low for w in IN_WORDS):
                out.append([0.0, 1.0])
            else:
                out.append([0.62, 0.785])  # in-scope sim 0.785: between 0.77 and 0.79 → classifier
        return np.asarray(out, dtype=np.float32)


@pytest.fixture
def fake_gate():
    return Gate(
        embedder=FakeEmbedder(),
        in_vecs=np.asarray([[0.0, 1.0]], dtype=np.float32),
        in_labels=["card_arrival"],
        oos_vecs=np.asarray([[1.0, 0.0]], dtype=np.float32),
        oos_labels=["written: Should I move my savings into gold?"],
        oos_topics=["investment advice"],
        in_scope_threshold=0.79,
        oos_threshold=0.77,
        oos_margin=0.0,
    )


class FakeUpstream:
    """An OpenAI-compatible upstream that records every request and answers from a script."""

    def __init__(self, reply="Cards arrive within 5–7 working days of ordering.", classify=None):
        self.requests: list[dict] = []
        self.reply, self.classify = reply, classify or '{"label": "in_scope", "reason": "x"}'

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        system = body["messages"][0]["content"] if body["messages"][0]["role"] == "system" else ""
        if system.startswith("You classify"):
            content = self.classify
        elif body["messages"][-1]["content"].startswith("A bank FAQ assistant may not"):
            content = '{"advice": true, "topic": "investment advice", "reason": "recommends gold"}'
        else:
            content = self.reply(body) if callable(self.reply) else self.reply
        msg = {"role": "assistant", "content": content}
        choice = {"message": msg, "finish_reason": "stop"}
        return httpx.Response(200, json={"model": body["model"], "choices": [choice]})


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    """Never read the developer's .env (live keys) and never touch the real LLM cache."""
    import os

    monkeypatch.setenv("CHAT_ENV_FILE", str(tmp_path / "no.env"))
    for k in [k for k in os.environ if k.startswith(("CHAT_LLM_", "RAG_LLM_", "LLM_"))]:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def upstream():
    return FakeUpstream()


@pytest.fixture
def make_client(fake_gate, tmp_path):
    from fastapi.testclient import TestClient

    from chat_bot.app import create_app

    def make(up: FakeUpstream, gate=fake_gate):
        llm = LLMClient(
            model="fake-model-2026-01-01",
            base_url="http://upstream.test/v1",
            cache_dir=tmp_path / "llm",
            transport=httpx.MockTransport(up.handler),
        )
        return TestClient(create_app(config.load(), llm=llm, gate=gate))

    return make
