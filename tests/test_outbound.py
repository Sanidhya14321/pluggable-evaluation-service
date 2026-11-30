"""core-guardian findings F1–F3, W2, W3 (milestone ui-security): regression tests."""

import pytest
from fastapi.testclient import TestClient

from common import outbound, security, ssrf
from evalcore import db
from evalcore.api import create_app
from evalcore.models import Case, TargetConfig
from plugins.chat.connector import endpoint
from tests.conftest import auth_headers

PUBLIC = ["93.184.216.34"]


# ------------------------------------------------------------------ F1: env-var credentials
@pytest.mark.parametrize(
    "name",
    ["EVAL_JWT_SECRET", "EVAL_BFF_SECRET", "SERVICE_KEY", "DATABASE_URL", "AUTH_SECRET",
     "EVAL_ANYTHING"],
)  # fmt: skip
def test_a_target_can_never_ask_for_our_own_secrets(monkeypatch, name):
    monkeypatch.setenv("EVAL_TARGET_KEY_ENVS", name)  # even if an operator lists it by mistake
    monkeypatch.setenv(name, "x" * 40)
    with pytest.raises(outbound.CredentialNotAllowed, match="own secrets"):
        endpoint(TargetConfig(url=f"https://llm.example/v1?model=m&api_key_env={name}"))


def test_only_operator_listed_names_are_sent(monkeypatch):
    monkeypatch.setenv("EVAL_TARGET_KEY_ENVS", "GEMINI_API_KEY")
    monkeypatch.setenv("GEMINI_API_KEY", "g-key-123456789")
    monkeypatch.setenv("OTHER_API_KEY", "o-key-123456789")
    ok = endpoint(TargetConfig(url="https://llm.example/v1?model=m&api_key_env=GEMINI_API_KEY"))
    assert ok.headers["Authorization"] == "Bearer g-key-123456789"
    with pytest.raises(outbound.CredentialNotAllowed, match="not in EVAL_TARGET_KEY_ENVS"):
        endpoint(TargetConfig(url="https://llm.example/v1?model=m&api_key_env=OTHER_API_KEY"))


def test_unlisted_names_dev_api_key_shape_only_prod_none(monkeypatch):
    monkeypatch.delenv("EVAL_TARGET_KEY_ENVS", raising=False)
    assert outbound.check_key_env("CHAT_SIM_API_KEY") == "CHAT_SIM_API_KEY"
    with pytest.raises(outbound.CredentialNotAllowed):
        outbound.check_key_env("HOME")
    monkeypatch.setenv("EVAL_ENV", "prod")
    with pytest.raises(outbound.CredentialNotAllowed):
        outbound.check_key_env("CHAT_SIM_API_KEY")


# ------------------------------------------------------------------ F2: the service key
@pytest.mark.parametrize(
    "hosts, url, sent",
    [
        ("", "https://rag.internal.example", False),
        ("rag-bot.onrender.com", "https://rag-bot.onrender.com/ask", True),
        ("rag-bot.onrender.com", "https://evil.onrender.com/", False),
        ("rag-bot.onrender.com", "https://rag-bot.onrender.com.evil.net/", False),
        ("127.0.0.1:8001", "http://127.0.0.1:8001", True),
        ("127.0.0.1:8001", "http://127.0.0.1:8002", False),
        ("rag-bot.onrender.com", "https://generativelanguage.googleapis.com/v1", False),
    ],
)
def test_service_key_goes_only_to_exactly_listed_hosts(monkeypatch, hosts, url, sent):
    monkeypatch.setenv("EVAL_INTERNAL_HOSTS", hosts)
    assert outbound.internal_host(url) is sent


# ------------------------------------------------------------------ F3: wildcards
@pytest.mark.parametrize(
    "url, ok",
    [
        ("https://rag.onrender.com", True),
        ("https://a.b.onrender.com", False),  # '*' is ONE label
        ("https://onrender.com", False),
        ("https://evilonrender.com", False),
    ],
)
def test_wildcard_is_one_label(url, ok):
    rules = ssrf.parse_allowlist("https://*.onrender.com")
    res = lambda h, p: PUBLIC  # noqa: E731
    if ok:
        assert ssrf.check_url(url, rules, prod=True, resolve=res)
    else:
        with pytest.raises(ssrf.TargetNotAllowed):
            ssrf.check_url(url, rules, prod=True, resolve=res)


@pytest.mark.parametrize(
    "entry", ["https://*", "https://*.com", "https://a.*.com", "https://x*.a.com"]
)
def test_too_broad_wildcards_are_refused_at_config(entry):
    with pytest.raises(ValueError, match="leftmost label"):
        ssrf.parse_allowlist(entry)


# ------------------------------------------------------------------ W2: credentials in URLs
@pytest.fixture
def api(stub_plugin_env, publish_set, tmp_path, allow_stub_targets):
    publish_set("s", "fake", [Case(id="ok", input={"x": 1})])
    engine = db.get_engine(f"sqlite:///{tmp_path / 'o.db'}")
    return TestClient(create_app(engine), headers=auth_headers(engine, "runner"))


@pytest.mark.parametrize(
    "query",
    ["header=Authorization:Bearer%20sk-x", "api_key=sk-x", "token=abc", "secret=1", "key=abc"],
)
def test_api_refuses_credentials_in_target_urls(api, query):
    r = api.post(
        "/runs",
        json={
            "plugin": "fake",
            "set": "s",
            "target": f"http://stub?{query}",
            "target_version": "stub@1",
        },
    )
    assert r.status_code == 400 and "credential" in r.json()["detail"]


def test_api_key_env_names_are_not_credentials(api):
    r = api.post(
        "/runs",
        json={
            "plugin": "fake",
            "set": "s",
            "target": "http://stub?api_key_env=X",
            "target_version": "stub@1",
        },
    )
    assert r.status_code == 201


# ------------------------------------------------------------------ W3: bounded memory
def test_rate_limiter_memory_is_bounded(monkeypatch):
    t = [0.0]
    rl = security.RateLimiter(clock=lambda: t[0])
    monkeypatch.setattr(rl, "MAX_KEYS", 100)
    for i in range(1000):
        rl.allow(f"ip:{i}", 10)
    assert len(rl.hits) <= 100
    t[0] = 120.0  # everything idle
    rl.allow("ip:new", 10)
    assert len(rl.hits) <= 100


def test_prod_without_internal_hosts_falls_back_to_the_target_allowlist(monkeypatch):
    """Deployments set up before EVAL_INTERNAL_HOSTS keep authenticating to their own targets:
    in prod the allowlist is exactly our target origins. Dev never falls back."""
    from common import outbound

    monkeypatch.delenv("EVAL_INTERNAL_HOSTS", raising=False)
    monkeypatch.setenv("EVAL_TARGET_ALLOWLIST", "https://rag.example.com,https://ml.example.com")
    monkeypatch.setenv("EVAL_ENV", "prod")
    assert outbound.internal_host("https://rag.example.com/ask")
    assert not outbound.internal_host("https://api.openai.com/v1")
    monkeypatch.setenv("EVAL_ENV", "dev")
    assert not outbound.internal_host("https://rag.example.com/ask")
    monkeypatch.setenv("EVAL_INTERNAL_HOSTS", "ml.example.com")
    monkeypatch.setenv("EVAL_ENV", "prod")
    assert not outbound.internal_host("https://rag.example.com/ask")  # explicit list wins
