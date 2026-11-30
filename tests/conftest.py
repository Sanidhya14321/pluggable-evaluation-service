"""Shared fixtures. Fixtures mark cases reviewed directly: that is test data, not the
project's published sets (which only a human reviews)."""

from pathlib import Path

import pytest

from evalcore import testsets
from evalcore.models import Case, TestSet


@pytest.fixture
def ts_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "testsets"
    monkeypatch.setenv("EVAL_TESTSETS_DIR", str(root))
    return root


@pytest.fixture
def publish_set(ts_root):
    def _make(name: str, plugin: str, cases: list[Case]) -> TestSet:
        testsets.save_draft(TestSet(name=name, plugin=plugin, cases=cases), ts_root)
        testsets.review(name, all_cases=True, by="fixture", root=ts_root)
        return testsets.publish(name, ts_root)

    return _make


@pytest.fixture
def allow_stub_targets(monkeypatch):
    """Allowlist the fake target http://stub and resolve it to a public address (no DNS)."""
    monkeypatch.setenv("EVAL_TARGET_ALLOWLIST", "http://stub:80")
    monkeypatch.setattr("common.ssrf._resolve", lambda host, port: ["93.184.216.34"])


def auth_headers(engine, role: str = "runner") -> dict[str, str]:
    """A real API key for `role` (stored hashed, as in production)."""
    from evalcore import auth

    key, _ = auth.create_key(engine, name=f"test-{role}", role=role, created_by="test")
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture
def stub_plugin_env(monkeypatch, tmp_path, ts_root):
    """Register tests.fakes:plugin as the only installed plugin and give it thresholds."""
    from importlib.metadata import EntryPoint

    from evalcore import registry

    ep = EntryPoint("fake", "tests.fakes:plugin", "evalcore.plugins")
    monkeypatch.setattr(registry, "entry_points", lambda group: [ep] if group == ep.group else [])
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "fake.yaml").write_text("checks:\n  x_positive:\n    min_pass_rate: 1.0\n")
    monkeypatch.setenv("EVAL_CONFIGS_DIR", str(configs))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'eval.db'}")
    return ts_root
