"""The production policy on user-supplied target URLs: fixed paths and query options only.
min_interval_s (a bounded pause) is allowed so the live release can pace free-tier LLM calls;
credential-shaped or unknown options stay refused."""

import pytest

from common import ssrf
from evalcore import api


@pytest.fixture
def prod(monkeypatch):
    monkeypatch.setenv("EVAL_ENV", "prod")
    monkeypatch.setattr(api.ssrf, "check_url", lambda url: None)  # host checks tested elsewhere


@pytest.mark.parametrize(
    "url",
    [
        "https://rag.example?profile=baseline&min_interval_s=4.5",
        "https://chat.example/v1?model=m&seed=none&timeout_s=300&min_interval_s=8",
    ],
)
def test_pacing_and_known_options_are_allowed(prod, url):
    api.check_target(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://chat.example/v1?model=m&api_key_env=GEMINI_API_KEY",
        "https://chat.example/v1?model=m&traces_url=https://evil.example",
        "https://rag.example/admin?profile=baseline",
    ],
)
def test_other_options_and_paths_are_refused(prod, url):
    with pytest.raises(ssrf.TargetNotAllowed):
        api.check_target(url)
