"""API endpoints and the two-click report path."""

import re

import pytest
from fastapi.testclient import TestClient

from evalcore import db
from evalcore.api import create_app
from evalcore.models import Case
from tests.conftest import auth_headers


@pytest.fixture
def client(stub_plugin_env, publish_set, tmp_path, allow_stub_targets):
    publish_set("s", "fake", [Case(id="ok", input={"x": 1}), Case(id="bad", input={"x": -5}),
                              Case(id="skip", input={})])  # fmt: skip
    engine = db.get_engine(f"sqlite:///{tmp_path / 'api.db'}")
    return TestClient(create_app(engine), headers=auth_headers(engine, "runner"))


def _links(html: str) -> list[str]:
    return re.findall(r'href="([^"]+)"', html)


def test_json_endpoints(client):
    assert client.get("/health").json() == {"ok": True}
    assert client.get("/plugins").json()[0]["name"] == "fake"
    sets = client.get("/testsets").json()  # published files mirrored into the DB at startup
    assert sets[0]["name"] == "s" and sets[0]["version"] == 1 and len(sets[0]["checksum"]) == 64

    created = client.post(
        "/runs",
        json={"plugin": "fake", "set": "s@1", "target": "http://stub", "target_version": "stub@1"},
    )
    assert created.status_code == 201
    rep = created.json()
    run_id = rep["run"]["id"]
    assert rep["certified"] is False
    assert [r["id"] for r in client.get("/runs").json()] == [run_id]
    assert client.get(f"/runs/{run_id}").json()["run"]["id"] == run_id
    chk = client.get(f"/runs/{run_id}/checks/x_positive").json()
    assert [f["case_id"] for f in chk["failing"]] == ["bad"]
    assert [n["case_id"] for n in chk["na"]] == ["skip"]
    case = client.get(f"/runs/{run_id}/cases/bad").json()
    assert case["input"] == {"x": -5} and case["observation"]["raw"]["x"] == -5


def test_post_runs_config_error_is_400(client):
    res = client.post(
        "/runs",
        json={"plugin": "nope", "set": "s", "target": "http://stub", "target_version": "stub@1"},
    )
    assert res.status_code == 400 and "not registered" in res.json()["detail"]


def test_404s(client):
    assert client.get("/runs/missing").status_code == 404
    assert client.get("/ui/runs/missing").status_code == 404


def test_failing_case_reachable_in_exactly_two_links(client):
    run_id = client.post(
        "/runs",
        json={"plugin": "fake", "set": "s", "target": "http://stub", "target_version": "stub@1"},
    ).json()["run"]["id"]

    run_page = client.get(f"/ui/runs/{run_id}").text
    assert "NOT CERTIFIED" in run_page and "p50" in run_page and "p95" in run_page
    assert "no LLM used" in run_page
    assert "case has no x" in run_page  # NA reason visible on the run page

    click1 = [h for h in _links(run_page) if "/checks/" in h]
    assert click1 == [f"/ui/runs/{run_id}/checks/x_positive"]
    check_page = client.get(click1[0]).text
    assert "x=-5 is not &gt; 0" in check_page

    click2 = [h for h in _links(check_page) if "/cases/" in h]
    assert click2 == [f"/ui/runs/{run_id}/cases/bad"]
    case_page = client.get(click2[0]).text
    assert "x=-5 is not &gt; 0" in case_page  # reason
    assert '"x": -5' in case_page  # input + raw evidence
    assert "http://stub" in case_page  # raw observation from the connector


def test_runs_list_and_root_redirect(client):
    assert "No runs yet" in client.get("/ui/runs").text
    assert client.get("/", follow_redirects=False).status_code in (302, 307)
