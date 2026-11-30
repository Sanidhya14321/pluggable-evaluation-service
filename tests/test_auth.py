"""Part 6 step 3: roles, JWT sign-in via the BFF, API keys, review endpoints, audit trail."""

import time

import jwt as pyjwt
import pytest
from fastapi.testclient import TestClient

from evalcore import auth, db, testsets
from evalcore.api import create_app
from evalcore.models import Case, TestSet
from tests.conftest import auth_headers

BFF = "bff-secret-for-tests-0123456789abcdef"


@pytest.fixture
def env(stub_plugin_env, publish_set, ts_root, tmp_path, allow_stub_targets, monkeypatch):
    monkeypatch.setenv("EVAL_JWT_SECRET", "jwt-secret-for-tests-0123456789abcdef-xyz")
    monkeypatch.setenv("EVAL_BFF_SECRET", BFF)
    monkeypatch.setenv("EVAL_REVIEWERS", "Alice")
    monkeypatch.setenv("EVAL_RUNNERS", "rob")
    publish_set("grp/s", "fake", [Case(id="ok", input={"x": 1})])
    draft = testsets.fork("grp/s", ts_root)
    new = Case(id="llm1", input={"x": 2}, source="llm")
    testsets.save_draft(draft.model_copy(update={"cases": [*draft.cases, new]}), ts_root)
    engine = db.get_engine(f"sqlite:///{tmp_path / 'auth.db'}")
    return engine, TestClient(create_app(engine)), ts_root


def _login(c: TestClient, login: str) -> dict[str, str]:
    r = c.post("/auth/token", json={"github_login": login}, headers={"X-BFF-Secret": BFF})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _actions(engine) -> list[tuple[str, str, str]]:
    return [(e["actor"], e["action"], e["outcome"]) for e in auth.list_audit(engine)]


# ------------------------------------------------------------------ sign-in and tokens
def test_token_needs_the_bff_secret(env):
    _, c, _ = env
    assert c.post("/auth/token", json={"github_login": "alice"}).status_code == 401
    bad = c.post("/auth/token", json={"github_login": "alice"}, headers={"X-BFF-Secret": "nope"})
    assert bad.status_code == 401


def test_roles_come_from_config_not_the_request(env):
    _, c, _ = env
    r = c.post("/auth/token", json={"github_login": "alice"}, headers={"X-BFF-Secret": BFF})
    assert r.json()["roles"] == ["reviewer", "viewer"] and r.json()["expires_in"] == 900
    assert c.post("/auth/token", json={"github_login": "alice", "roles": ["admin"]},
                  headers={"X-BFF-Secret": BFF}).status_code == 422  # fmt: skip
    assert c.get("/auth/me", headers=_login(c, "mallory")).json()["roles"] == ["viewer"]


def test_expired_token_is_401(env):
    engine, c, _ = env
    tok, _ = auth.issue_token("alice", now=time.time() - auth.TOKEN_TTL_S - 5)
    r = c.post("/testsets/grp/s/publish", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 401 and r.json()["detail"] == "token expired"


@pytest.mark.parametrize("forge", ["wrong-key", "none-alg", "garbage"])
def test_forged_tokens_are_401(env, forge):
    _, c, _ = env
    claims = {"iss": auth.ISSUER, "aud": auth.AUDIENCE, "sub": "github:alice", "roles": ["admin"],
              "iat": int(time.time()), "exp": int(time.time()) + 600}  # fmt: skip
    tok = {
        "wrong-key": pyjwt.encode(claims, "x" * 40, algorithm="HS256"),
        "none-alg": pyjwt.encode(claims, None, algorithm="none"),
        "garbage": "not.a.token",
    }[forge]
    assert c.get("/audit", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


# ------------------------------------------------------------------ roles on writes
def test_viewer_cannot_publish(env):
    engine, c, _ = env
    r = c.post("/testsets/grp/s/publish", headers=_login(c, "mallory"))
    assert r.status_code == 403
    assert ("github:mallory", "denied:review", "denied") in _actions(engine)


def test_anonymous_cannot_write_and_runner_cannot_review(env):
    engine, c, _ = env
    assert c.post("/testsets/grp/s/publish").status_code == 401
    body = {"case_ids": ["llm1"], "decision": "approve"}
    assert c.post("/testsets/grp/s/review", json=body, headers=_login(c, "rob")).status_code == 403
    run = {"plugin": "fake", "set": "grp/s", "target": "http://stub", "target_version": "stub@1"}
    assert c.post("/runs", json=run, headers=_login(c, "alice")).status_code == 403


def test_review_sets_reviewed_by_from_the_token(env):
    engine, c, root = env
    h = _login(c, "Alice")
    sneaky = {"case_ids": ["llm1"], "decision": "approve", "reviewed_by": "someone-else"}
    assert c.post("/testsets/grp/s/review", json=sneaky, headers=h).status_code == 422
    r = c.post(
        "/testsets/grp/s/review", json={"case_ids": ["llm1"], "decision": "approve"}, headers=h
    )
    assert r.status_code == 200
    case = next(x for x in testsets.load_draft("grp/s", root).cases if x.id == "llm1")
    assert case.reviewed_by == "github:alice" and testsets.is_reviewed(case)
    assert ("github:alice", "review.approve", "ok") in _actions(engine)


def test_publish_refused_until_reviewed_then_audited(env):
    engine, c, root = env
    h = _login(c, "alice")
    refused = c.post("/testsets/grp/s/publish", headers=h)
    assert refused.status_code == 409 and "unreviewed" in refused.json()["detail"]
    c.post("/testsets/grp/s/review", json={"case_ids": ["llm1"], "decision": "approve"}, headers=h)
    done = c.post("/testsets/grp/s/publish", headers=h)
    assert done.status_code == 201 and done.json()["version"] == 2
    acts = _actions(engine)
    assert ("github:alice", "testset.publish", "refused") in acts
    assert ("github:alice", "testset.published", "ok") in acts
    assert [v["version"] for v in c.get("/testsets/catalog").json()[0]["versions"]] == [2, 1]


def test_edit_unreviews_and_reject_removes(env):
    engine, c, root = env
    h = _login(c, "alice")
    c.post(
        "/testsets/grp/s/review",
        json={"case_ids": ["ok", "llm1"], "decision": "approve"},
        headers=h,
    )
    r = c.post("/testsets/grp/s/cases/ok", json={"input": {"x": 9}}, headers=h)
    case = next(x for x in r.json()["cases"] if x["id"] == "ok")
    assert case["input"] == {"x": 9} and not case["is_reviewed"] and case["reviewed_by"] is None
    assert c.post("/testsets/grp/s/cases/ok", json={"id": "x"}, headers=h).status_code == 422
    r = c.post(
        "/testsets/grp/s/review", json={"case_ids": ["llm1"], "decision": "reject"}, headers=h
    )
    assert [x["id"] for x in r.json()["cases"]] == ["ok"]
    assert ("github:alice", "case.edit", "ok") in _actions(engine)


def test_edit_without_a_draft_forks_first(env):
    engine, c, root = env
    (root / "grp" / "s" / "draft.json").unlink()
    r = c.post("/testsets/grp/s/cases/ok", json={"tags": ["x"]}, headers=_login(c, "alice"))
    assert r.status_code == 200 and r.json()["parent_version"] == 1


# ------------------------------------------------------------------ API keys
def test_api_key_lifecycle_and_revocation(env):
    engine, c, _ = env
    admin = auth_headers(engine, "admin")
    made = c.post("/auth/keys", json={"name": "ci", "role": "runner"}, headers=admin).json()
    assert made["key"].startswith("ek_") and made["role"] == "runner"
    listed = c.get("/auth/keys", headers=admin).json()
    assert all("hash" not in k and "salt" not in k for k in listed)
    assert made["key"] not in str(listed)
    ci = {"Authorization": f"Bearer {made['key']}"}
    run = {"plugin": "fake", "set": "grp/s", "target": "http://stub", "target_version": "stub@1"}
    assert c.post("/runs", json=run, headers=ci).status_code == 201
    assert c.delete(f"/auth/keys/{made['id']}", headers=admin).status_code == 204
    assert c.post("/runs", json=run, headers=ci).status_code == 401
    acts = {a for _, a, _ in _actions(engine)}
    assert {"key.create", "key.revoke", "run.create"} <= acts


def test_wrong_secret_for_a_real_key_id_is_401(env):
    engine, c, _ = env
    key, rec = auth.create_key(engine, name="x", role="admin", created_by="t")
    forged = f"ek_{rec.id}_{'A' * 43}"
    assert c.get("/audit", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert c.get("/audit", headers={"Authorization": f"Bearer {key}"}).status_code == 200


def test_only_admins_manage_keys(env):
    engine, c, _ = env
    for role in ("viewer", "reviewer", "runner"):
        h = auth_headers(engine, role)
        assert (
            c.post("/auth/keys", json={"name": "x", "role": "admin"}, headers=h).status_code == 403
        )


# ------------------------------------------------------------------ read access
def test_public_read_is_configurable(env, monkeypatch):
    _, c, _ = env
    assert c.get("/runs").status_code == 200
    monkeypatch.setenv("EVAL_PUBLIC_READ", "0")
    assert c.get("/runs").status_code == 401
    assert c.get("/runs", headers=_login(c, "mallory")).status_code == 200
    assert c.get("/health").status_code == 200


def test_testset_dir_writes_stay_in_root(env):
    _, c, _ = env
    r = c.post("/testsets/..%2F..%2Fetc/fork", headers=_login(c, "alice"))
    assert r.status_code == 409 and "invalid test set name" in r.json()["detail"]


def test_review_unknown_draft_is_409_not_500(env):
    _, c, _ = env
    testsets.save_draft(TestSet(name="other", plugin="fake", cases=[]), env[2])
    body = {"case_ids": ["zz"], "decision": "approve"}
    assert (
        c.post("/testsets/other/review", json=body, headers=_login(c, "alice")).status_code == 409
    )
