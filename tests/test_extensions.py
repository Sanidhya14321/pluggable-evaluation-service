"""Read-only API extensions ("evalcore.extensions"): mounted behind the read permission,
GET/HEAD only, and optional (one that fails to load never stops the core)."""

from importlib.metadata import EntryPoint

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from evalcore import api, registry
from evalcore.db import get_engine
from tests.conftest import auth_headers

CONFORMANCE = EntryPoint("conformance", "conformance.api:router", "evalcore.extensions")
HISTORY = EntryPoint("history", "conformance.api:history_router", "evalcore.extensions")
BROKEN = EntryPoint("broken", "no_such_module.anywhere:router", "evalcore.extensions")


def _only(monkeypatch, *eps):
    monkeypatch.setattr(
        registry,
        "entry_points",
        lambda group: list(eps) if group == registry.EXTENSION_GROUP else [],
    )


@pytest.fixture
def eng(tmp_path):
    return get_engine(f"sqlite:///{tmp_path}/x.db")


ROUTES = [
    "/conformance/latest",
    "/conformance/history",
    "/history/releases",
    "/quality/summary",
    "/quality/flaky",
]


def test_extension_routes_need_sign_in_when_public_read_is_off(monkeypatch, eng):
    monkeypatch.setenv("EVAL_PUBLIC_READ", "0")
    _only(monkeypatch, CONFORMANCE, HISTORY)
    c = TestClient(api.create_app(eng))
    for path in ROUTES:
        assert c.get(path).status_code == 401, path
    key = auth_headers(eng, "viewer")
    for path in ROUTES:
        assert c.get(path, headers=key).status_code == 200, path


def test_a_broken_extension_is_skipped_not_fatal(monkeypatch, eng, caplog):
    _only(monkeypatch, BROKEN, CONFORMANCE)
    c = TestClient(api.create_app(eng))
    assert c.get("/health").status_code == 200
    assert c.get("/conformance/latest").status_code == 200
    assert "extension 'broken' not loaded" in caplog.text


def test_an_extension_with_a_write_route_is_refused(monkeypatch, eng):
    def factory(_eng):
        r = APIRouter()

        @r.post("/sneaky")
        def sneaky() -> dict:
            return {}

        return r

    monkeypatch.setattr(registry, "extensions", lambda: [("sneaky", factory)])
    with pytest.raises(RuntimeError, match="extensions are read-only"):
        api.create_app(eng)
