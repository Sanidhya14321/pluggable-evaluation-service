"""Routing of 15 labelled turns: rules decide when exactly one keyword set matches; the
function-calling LLM decides the ambiguous ones; the route and reason are kept."""

from pathlib import Path

import httpx
import pytest
import yaml
from assistant import config
from assistant.llm import LLMClient
from assistant.router import Router

from .conftest import FakeLLM

CASES = yaml.safe_load((Path(__file__).parent / "routing_cases.yaml").read_text())
LLM_PICKS = {"Is the company credit card fee reimbursed?": "policy_lookup"}


@pytest.fixture
def router(tmp_path):
    fake = FakeLLM(route=lambda text: LLM_PICKS.get(text, "refuse"))
    llm = LLMClient(
        model="fake-llm-1",
        base_url="http://llm.test/v1",
        seed=None,
        cache_dir=tmp_path,
        transport=httpx.MockTransport(fake.handler),
    )
    return Router(config.load()["router"], llm), fake


def test_fifteen_labelled_cases():
    assert len(CASES) == 15
    assert sum(c["by"] == "llm" for c in CASES) == 3


@pytest.mark.parametrize("case", CASES, ids=[c["text"][:30] for c in CASES])
def test_routes(case, router):
    r, fake = router
    route = r.route(case["text"])
    assert (route.tool, route.by) == (case["tool"], case["by"]), route.reason
    assert route.reason
    if case["by"] == "rules":
        assert fake.calls["router"] == 0 and list(route.matched) == [case["tool"]]
    else:
        assert fake.calls["router"] == 1 and route.model == "fake-llm-1"


def test_llm_returning_an_unknown_tool_is_a_refusal(tmp_path):
    fake = FakeLLM(route=lambda text: "transfer_money")
    llm = LLMClient(
        model="m",
        base_url="http://llm.test/v1",
        seed=None,
        cache_dir=tmp_path,
        transport=httpx.MockTransport(fake.handler),
    )
    route = Router(config.load()["router"], llm).route("hmm?")
    assert route.tool == "refuse" and "transfer_money" in route.reason


def test_without_a_router_llm_ambiguity_is_refused_not_guessed():
    route = Router(config.load()["router"], None).route("Tell me something")
    assert (route.tool, route.by) == ("refuse", "llm") and "no router LLM" in route.reason


def test_router_llm_is_cached(router):
    r, fake = router
    r.route("What's the weather like in Pune today?")
    r.route("What's the weather like in Pune today?")
    assert fake.calls["router"] == 1


@pytest.mark.parametrize(
    ("url", "v1", "want"),
    [
        ("rag-bot:10000", False, "http://rag-bot:10000"),
        ("chat-bot:10000", True, "http://chat-bot:10000/v1"),
        ("http://127.0.0.1:8003/v1", True, "http://127.0.0.1:8003/v1"),
        ("https://x.onrender.com/", False, "https://x.onrender.com"),
    ],
)
def test_service_urls_from_render_hostport(url, v1, want):
    assert config.normalise_url(url, v1=v1) == want
