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
