"""apps/assistant is its own service: make its package importable. Every tool is mocked
(httpx MockTransport) and the LLM is a fake function-calling endpoint: no network, no keys."""

import json
import os
import sys
from pathlib import Path

import httpx
import pytest

APP = Path(__file__).resolve().parents[3] / "apps" / "assistant"
sys.path.insert(0, str(APP))
os.environ["ASSISTANT_ENV_FILE"] = "/nonexistent"  # never read the developer's .env (live keys)
os.environ.setdefault("ASSISTANT_DATABASE_URL", "sqlite://")  # module-level app: in-memory

from assistant import config  # noqa: E402
from assistant.llm import LLMClient  # noqa: E402
from assistant.tools import Tools  # noqa: E402
from assistant.trace import TraceStore  # noqa: E402

RAG_ANSWER = "Hotel stays are capped at INR 7,500 a night in Tier-1 cities [POL-001#s4]."
FEATURES = [
    "age",
    "workclass",
    "education-num",
    "marital-status",
    "occupation",
    "relationship",
    "capital-gain",
    "capital-loss",
    "hours-per-week",
    "native-country",
]
# ml_target's real metadata shape (categories copied from models/gbm/metadata.json, which is
# gitignored; native-country trimmed to a few values)
CATEGORICAL = ["workclass", "marital-status", "occupation", "relationship", "native-country"]
CATEGORIES = {
    "workclass": [
        "Federal-gov",
        "Local-gov",
        "Never-worked",
        "Private",
        "Self-emp-inc",
        "Self-emp-not-inc",
        "State-gov",
        "Without-pay",
        "missing",
    ],
    "marital-status": [
        "Divorced",
        "Married-AF-spouse",
        "Married-civ-spouse",
        "Married-spouse-absent",
        "Never-married",
        "Separated",
        "Widowed",
        "missing",
    ],
    "occupation": [
        "Adm-clerical",
        "Armed-Forces",
        "Craft-repair",
        "Exec-managerial",
        "Farming-fishing",
        "Handlers-cleaners",
        "Machine-op-inspct",
        "Other-service",
        "Priv-house-serv",
        "Prof-specialty",
        "Protective-serv",
        "Sales",
        "Tech-support",
        "Transport-moving",
        "missing",
    ],
    "relationship": [
        "Husband",
        "Not-in-family",
        "Other-relative",
        "Own-child",
        "Unmarried",
        "Wife",
        "missing",
    ],
    "native-country": [
        "Canada",
        "England",
        "Germany",
        "India",
        "Mexico",
        "Philippines",
        "United-States",
        "missing",
    ],
}
PROFILE = {
    "age": 41,
    "workclass": "Private",
    "education-num": 13,
    "marital-status": "Married-civ-spouse",
    "occupation": "Exec-managerial",
    "relationship": "Husband",
    "capital-gain": 0,
    "capital-loss": 0,
    "hours-per-week": 45,
    "native-country": "United-States",
}


class FakeServices:
    """rag_bot, chat_bot and ml_target behind one MockTransport; records every request."""

    def __init__(self):
        self.requests: list[tuple[str, dict | None]] = []
        self.fail: dict[str, list[Exception | int]] = {}  # host → queued failures

    def handler(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        body = json.loads(request.content) if request.content else None
        self.requests.append((f"{host}{request.url.path}", body))
        if self.fail.get(host):
            f = self.fail[host].pop(0)
            if isinstance(f, Exception):
                raise f
            return httpx.Response(f, text="boom")
        if host == "rag.test":
            return httpx.Response(
                200,
                json={
                    "answer": RAG_ANSWER,
                    "refused": False,
                    "citations": ["POL-001#s4"],
                    "retrieved": [
                        {
                            "doc_id": "POL-001",
                            "chunk_id": "POL-001#s4",
                            "doc_title": "Travel Policy",
                        }
                    ],
                },
            )
        if host == "chat.test":
            msg = {"role": "assistant", "content": "Cards arrive within 5–7 working days."}
            return httpx.Response(
                200, json={"choices": [{"message": msg}], "x_guardrail": {"decision": "answer"}}
            )
        if request.url.path == "/models":
            meta = {
                "features": FEATURES + ["sex", "race"],
                "categorical": CATEGORICAL,
                "categories": CATEGORIES,
                "threshold": 0.4375,
            }
            return httpx.Response(200, json={"gbm": meta})
        return httpx.Response(
            200,
            json={
                "model": "gbm",
                "model_sha256": "f74014ce7c6aacc8bbd1",
                "threshold": 0.4375,
                "predictions": [{"proba": 0.7312, "label": 1}],
            },
        )


class FakeLLM:
    """OpenAI-compatible upstream: tool calls for the router, text for the composer."""

    def __init__(self, route=None, compose=None):
        self.route = route or (lambda text: "refuse")
        self.compose = compose or (lambda answer: answer)
        self.calls = {"router": 0, "composer": 0}

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        last = body["messages"][-1]["content"]
        if "tools" in body:
            self.calls["router"] += 1
            name = self.route(last)
            call = {
                "id": "c1",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps({"reason": "fake"})},
            }
            msg = {"role": "assistant", "content": None, "tool_calls": [call]}
        else:
            self.calls["composer"] += 1
            msg = {"role": "assistant", "content": self.compose(last.split("POLICY ANSWER:\n")[-1])}
        return httpx.Response(
            200,
            json={"model": "fake-llm-1", "choices": [{"message": msg, "finish_reason": "stop"}]},
        )


@pytest.fixture
def services():
    return FakeServices()


@pytest.fixture
def make_app(tmp_path):
    from assistant.app import create_app
    from fastapi.testclient import TestClient

    def make(services: FakeServices, llm: FakeLLM | None = None):
        cfg = config.load()
        t = httpx.MockTransport(services.handler)
        tools = Tools(
            "http://rag.test", "http://chat.test/v1", "http://ml.test", transport=t, timeout_s=1
        )
        client = None
        if llm is not None:
            client = LLMClient(
                model="fake-llm-1",
                base_url="http://llm.test/v1",
                seed=None,
                cache_dir=tmp_path / "llm",
                transport=httpx.MockTransport(llm.handler),
            )
        app = create_app(cfg, llm=client, tools=tools, traces=TraceStore("sqlite://"))
        return TestClient(app)

    return make
