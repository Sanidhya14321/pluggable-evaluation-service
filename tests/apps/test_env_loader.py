"""Every .env loader (rag_bot, chat_bot, assistant, scripts/eval) reads values the same way:
inline " #" comments are dropped from unquoted values; quoted values are kept verbatim."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def loaders():
    out = {}
    for app in ("rag_bot", "chat_bot", "assistant"):
        sys.path.insert(0, str(ROOT / "apps" / app))
        out[app] = __import__(f"{app}.config", fromlist=["load_env_file"]).load_env_file
    spec = importlib.util.spec_from_file_location("ce", ROOT / "scripts" / "eval" / "chat_eval.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out["eval"] = mod.load_env_file
    return out


@pytest.mark.parametrize("name", ["rag_bot", "chat_bot", "assistant", "eval"])
def test_inline_comments_and_quotes(name, tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        "LLM_SEED=          # empty: the seed is not sent\n"
        "LLM_BASE_URL=https://x.test/v1beta/openai   # includes the version path\n"
        'LLM_API_KEY="abc#123"\n'
        "LLM_MODEL=gemini-3.5-flash-lite\n"
        "# LLM_MIN_INTERVAL_S=4.2\n"
    )
    for k in ("LLM_SEED", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_MIN_INTERVAL_S"):
        monkeypatch.setenv(k, "x")  # registers the variable so teardown restores its absence
        monkeypatch.delenv(k)
    loaders()[name](env)
    import os

    assert os.environ["LLM_SEED"] == ""
    assert os.environ["LLM_BASE_URL"] == "https://x.test/v1beta/openai"
    assert os.environ["LLM_API_KEY"] == "abc#123"
    assert os.environ["LLM_MODEL"] == "gemini-3.5-flash-lite"
    assert "LLM_MIN_INTERVAL_S" not in os.environ
