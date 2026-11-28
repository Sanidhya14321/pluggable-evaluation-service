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
        reviewed = [
            c.model_copy(update={"reviewed": True, "reviewed_by": "fixture"}) for c in cases
        ]
        testsets.save_draft(TestSet(name=name, plugin=plugin, cases=reviewed), ts_root)
        return testsets.publish(name, ts_root)

    return _make


@pytest.fixture
def stub_plugin_env(monkeypatch, tmp_path, ts_root):
    """Register tests.fakes:plugin as the only installed plugin and give it thresholds."""
    from importlib.metadata import EntryPoint

    from evalcore import registry

    ep = EntryPoint("fake", "tests.fakes:plugin", "evalcore.plugins")
    monkeypatch.setattr(registry, "entry_points", lambda group: [ep])
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "fake.yaml").write_text("checks:\n  x_positive:\n    min_pass_rate: 1.0\n")
    monkeypatch.setenv("EVAL_CONFIGS_DIR", str(configs))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'eval.db'}")
    return ts_root
