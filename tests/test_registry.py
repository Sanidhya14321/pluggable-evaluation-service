from importlib.metadata import EntryPoint

import pytest

from evalcore import registry
from evalcore.plugin_api import Plugin, check
from tests import fakes


@pytest.fixture
def fake_entry_points(monkeypatch):
    def install(*eps):
        def _entry_points(group):
            assert group == "evalcore.plugins"
            return list(eps)

        monkeypatch.setattr(registry, "entry_points", _entry_points)

    return install


def test_fake_plugin_is_discovered_via_entry_point(fake_entry_points):
    fake_entry_points(EntryPoint("fake", "tests.fakes:plugin", "evalcore.plugins"))
    plugins = registry.discover()
    assert list(plugins) == ["fake"]
    assert registry.get_plugin("fake") is fakes.plugin


def test_factory_entry_point(fake_entry_points):
    fake_entry_points(EntryPoint("fake", "tests.fakes:make", "evalcore.plugins"))
    assert isinstance(registry.get_plugin("fake"), Plugin)


def test_non_plugin_entry_point_rejected(fake_entry_points):
    fake_entry_points(EntryPoint("bad", "tests.fakes:x_positive", "evalcore.plugins"))
    with pytest.raises(TypeError):
        registry.discover()


def test_unknown_plugin(fake_entry_points):
    fake_entry_points()
    with pytest.raises(registry.PluginNotFound):
        registry.get_plugin("nope")


def test_plugin_rejects_duplicate_and_builtin_names():
    with pytest.raises(ValueError, match="duplicate"):
        fakes.make(fakes.x_positive, fakes.x_positive)

    @check(name="latency_p95_ms", level="run")
    def shadow(cases, obs, ctx): ...

    with pytest.raises(ValueError, match="built-in"):
        fakes.make(shadow)


def test_entry_point_name_must_match_plugin_name(fake_entry_points):
    fake_entry_points(EntryPoint("other", "tests.fakes:plugin", "evalcore.plugins"))
    with pytest.raises(TypeError, match="provides plugin named 'fake'"):
        registry.discover()
