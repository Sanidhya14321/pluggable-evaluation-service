"""Part 6 step 4: the shared hardening (common/) and its use by evalcore and the apps."""

import http.server
import json
import logging
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from common import leaks, llm_budget, security, ssrf
from evalcore import db
from evalcore.api import create_app
from evalcore.models import Case, TargetConfig
from tests.conftest import auth_headers

PUBLIC = ["93.184.216.34"]


def _resolver(mapping):
    return lambda host, port: mapping[host]


# ------------------------------------------------------------------ 1. SSRF
@pytest.mark.parametrize(
    "url, allow, addrs, prod, why",
    [
        ("http://127.0.0.1:8001", "http://127.0.0.1:9999", ["127.0.0.1"], False, "allowlist"),
        (
            "http://169.254.169.254/latest",
            "http://169.254.169.254",
            ["169.254.169.254"],
            False,
            "metadata",
        ),
        ("http://meta.example", "http://meta.example", ["169.254.169.254"], False, "metadata"),
        ("https://int.example", "https://int.example", ["10.0.0.7"], True, "private"),
        (
            "https://int.example",
            "https://int.example",
            ["93.184.216.34", "192.168.1.4"],
            True,
            "private",
        ),
        ("https://v6.example", "https://v6.example", ["::1"], True, "loopback"),
        ("https://m6.example", "https://m6.example", ["::ffff:169.254.169.254"], False, "metadata"),
        ("https://cg.example", "https://cg.example", ["100.64.0.1"], True, "private"),
        ("http://pub.example", "http://pub.example", PUBLIC, True, "https"),
        ("https://u:p@pub.example", "https://pub.example", PUBLIC, False, "credentials"),
        ("file:///etc/passwd", "http://pub.example", PUBLIC, False, r"http\(s\)"),
        ("gopher://pub.example", "http://pub.example", PUBLIC, False, r"http\(s\)"),
    ],
)
def test_ssrf_refusals(url, allow, addrs, prod, why):
    from urllib.parse import urlsplit

    host = urlsplit(url).hostname or ""
    with pytest.raises(ssrf.TargetNotAllowed, match=why):
        ssrf.check_url(
            url, ssrf.parse_allowlist(allow), prod=prod, resolve=_resolver({host: addrs})
        )


def test_ssrf_allows_allowlisted_public_https_and_dev_loopback():
    rules = ssrf.parse_allowlist("https://*.onrender.com, http://127.0.0.1:8001")
    pub = _resolver({"rag.onrender.com": PUBLIC, "127.0.0.1": ["127.0.0.1"]})
    assert ssrf.check_url("https://rag.onrender.com/ask", rules, prod=True, resolve=pub)
    assert ssrf.check_url("http://127.0.0.1:8001", rules, prod=False, resolve=pub)
    with pytest.raises(ssrf.TargetNotAllowed, match="https"):
        ssrf.check_url("http://127.0.0.1:8001", rules, prod=True, resolve=pub)
    with pytest.raises(ssrf.TargetNotAllowed, match="allowlist"):
        ssrf.check_url("https://evil.com.onrender.co", rules, prod=True, resolve=pub)


def test_ssrf_unresolvable_host_is_refused():
    def boom(host, port):
        raise OSError("no such host")

    with pytest.raises(ssrf.TargetNotAllowed, match="resolve"):
        ssrf.check_url("https://x.example", ssrf.parse_allowlist("https://x.example"), resolve=boom)


class _Hits(http.server.BaseHTTPRequestHandler):
    hits: list[str] = []
    location = ""

    def do_GET(self):  # noqa: N802
        type(self).hits.append(self.path)
        if self.location:
            self.send_response(302)
            self.send_header("Location", self.location)
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"secret metadata")

    def log_message(self, *a):
        pass


def _serve(handler):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_redirect_chain_to_an_internal_host_is_not_followed():
    """A target answering 302 → 'metadata' must never cause a request to the second host."""
    meta = _serve(type("Meta", (_Hits,), {"hits": [], "location": ""}))
    hop = f"http://127.0.0.1:{meta.server_port}/latest/meta-data"
    first = _serve(type("First", (_Hits,), {"hits": [], "location": hop}))
    try:
        from plugins.echo.connector import HttpGetConnector

        obs = HttpGetConnector().invoke(
            Case(id="c", input={"path": "/ok"}),
            TargetConfig(url=f"http://127.0.0.1:{first.server_port}"),
        )
        assert obs.output["status_code"] == 302
        assert first.RequestHandlerClass.hits == ["/ok"]
        assert meta.RequestHandlerClass.hits == []
    finally:
        first.shutdown()
        meta.shutdown()


@pytest.fixture
def api(stub_plugin_env, publish_set, tmp_path, monkeypatch):
    publish_set("s", "fake", [Case(id="ok", input={"x": 1})])
    monkeypatch.setenv("EVAL_TARGET_ALLOWLIST", "http://stub:80, http://169.254.169.254")
    monkeypatch.setattr(
        "common.ssrf._resolve",
        _resolver(
            {"stub": PUBLIC, "169.254.169.254": ["169.254.169.254"], "127.0.0.1": ["127.0.0.1"]}
        ),
    )
    engine = db.get_engine(f"sqlite:///{tmp_path / 'sec.db'}")
    return engine, TestClient(create_app(engine), headers=auth_headers(engine, "runner"))


@pytest.mark.parametrize(
    "target",
    [
        "http://127.0.0.1:8000",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1",
        "http://stub?traces_url=http://169.254.169.254/x",
    ],
)
def test_post_runs_refuses_internal_targets(api, target):
    engine, c = api
    r = c.post(
        "/runs", json={"plugin": "fake", "set": "s", "target": target, "target_version": "stub@1"}
    )
    assert r.status_code == 400 and "target not allowed" in r.json()["detail"]
    from evalcore import auth

    assert any(
        e["action"] == "run.create" and e["outcome"] == "denied" for e in auth.list_audit(engine)
    )


def test_runner_sends_the_service_key_and_never_stores_it(api, monkeypatch):
    engine, c = api
    seen = {}
    from tests import fakes

    real = fakes.FakeConnector.invoke

    def spy(self, case, target):
        seen["headers"] = dict(target.headers)
        return real(self, case, target)

    monkeypatch.setattr(fakes.FakeConnector, "invoke", spy)
    monkeypatch.setenv("EVAL_TARGET_SERVICE_KEY", "svc-key-0123456789-abcdef")
    r = c.post(
        "/runs",
        json={"plugin": "fake", "set": "s", "target": "http://stub", "target_version": "stub@1"},
    )
    assert r.status_code == 201 and "X-Service-Key" not in seen["headers"]  # not internal
    monkeypatch.setenv("EVAL_INTERNAL_HOSTS", "stub:80")
    r = c.post(
        "/runs",
        json={"plugin": "fake", "set": "s", "target": "http://stub", "target_version": "stub@1"},
    )
    assert r.status_code == 201 and seen["headers"]["X-Service-Key"] == "svc-key-0123456789-abcdef"
    run_id = r.json()["run"]["id"]
    dumped = json.dumps([c.get(f"/runs/{run_id}").json(), c.get(f"/runs/{run_id}/cases/ok").json()])
    assert "svc-key-0123456789-abcdef" not in dumped


# ------------------------------------------------------------------ 2. input validation
def test_run_request_rejects_unknown_fields_and_bounds(api):
    _, c = api
    base = {"plugin": "fake", "set": "s", "target": "http://stub", "target_version": "stub@1"}
    assert c.post("/runs", json={**base, "admin": True}).status_code == 422
    assert c.post("/runs", json={**base, "seed": -1}).status_code == 422
    assert c.post("/runs", json={**base, "target": "x" * 2001}).status_code == 422


def test_run_request_requires_a_target_version(api):
    """CLAUDE.md rule 7: an API run must record which build of the target it evaluated."""
    _, c = api
    base = {"plugin": "fake", "set": "s", "target": "http://stub"}
    assert c.post("/runs", json=base).status_code == 422
    assert c.post("/runs", json={**base, "target_version": ""}).status_code == 422


def _toy(**kw) -> TestClient:
    app = FastAPI()

    @app.post("/echo")
    def echo(body: dict) -> dict:
        return {"n": len(json.dumps(body))}

    @app.post("/llm")
    def llm() -> dict:
        return {"ok": True}

    @app.get("/boom")
    def boom():
        raise RuntimeError("database password=hunter2 at 10.0.0.5")

    @app.get("/budget")
    def budget():
        raise llm_budget.LLMBudgetExceeded("daily LLM token budget exhausted")

    @app.get("/health")
    def health():
        return {"ok": True}

    security.harden(app, service="toy", llm_paths={"/llm"}, require_service_key=False, **kw)
    return TestClient(app, raise_server_exceptions=False)


def test_body_size_limit_declared_and_streamed():
    c = _toy(body_limit=1000)
    assert c.post("/echo", json={"a": "x" * 10}).status_code == 200
    assert c.post("/echo", json={"a": "x" * 2000}).status_code == 413

    def chunks():
        for _ in range(5):
            yield b'{"a": "' + b"x" * 400 + b'"}'

    r = c.post("/echo", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_ml_predict_batch_limit():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "ml_target"))
    from ml_target.app import MAX_ROWS, PredictRequest

    assert MAX_ROWS == 5000
    assert PredictRequest.model_fields["rows"].metadata[-1].max_length == 5000


# ------------------------------------------------------------------ 3. CORS
def test_cors_allows_only_configured_origins(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://evalcore.vercel.app")
    c = _toy()
    pre = {"Origin": "https://evalcore.vercel.app", "Access-Control-Request-Method": "POST"}
    ok = c.options("/echo", headers=pre)
    assert ok.headers["access-control-allow-origin"] == "https://evalcore.vercel.app"
    bad = c.options("/echo", headers={**pre, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_cors_wildcard_is_refused(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(ValueError, match="may not contain"):
        _toy()


# ------------------------------------------------------------------ 4. security headers
def test_security_headers_on_every_response(monkeypatch):
    r = _toy().get("/health")
    h = r.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert "default-src 'none'" in h["content-security-policy"]
    assert "camera=()" in h["permissions-policy"]
    assert "strict-transport-security" not in h  # dev
    assert len(h["x-request-id"]) >= 8
    monkeypatch.setenv("EVAL_ENV", "prod")
    assert "max-age=" in _toy().get("/health").headers["strict-transport-security"]


def test_html_pages_get_a_script_self_policy(api):
    _, c = api
    csp = c.get("/ui/runs").headers["content-security-policy"]
    assert (
        "script-src 'self'" in csp
        and "unsafe-inline" not in csp.split("script-src")[1].split(";")[0]
    )


# ------------------------------------------------------------------ 5. rate limits and budget
def test_rate_limit_per_ip_with_retry_after():
    c = _toy(per_minute=3, llm_per_minute=1)
    assert [c.post("/echo", json={}).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert c.post("/llm").status_code == 200
    r = c.post("/llm")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert c.get("/health").status_code == 200  # health is never limited


def test_rate_limit_per_key_too():
    c = _toy(per_minute=2)
    h = {"Authorization": "Bearer k1"}
    c.post("/echo", json={}, headers=h)
    c.post("/echo", json={}, headers=h)
    assert c.post("/echo", json={}, headers=h).status_code == 429


def test_bff_client_ip_only_with_the_bff_secret(monkeypatch):
    monkeypatch.setenv("EVAL_BFF_SECRET", "bff-0123456789abcdef0123456789")
    c = _toy(per_minute=1)
    bff = {"X-BFF-Secret": "bff-0123456789abcdef0123456789"}
    assert c.post("/echo", json={}, headers={**bff, "X-Client-IP": "1.1.1.1"}).status_code == 200
    assert c.post("/echo", json={}, headers={**bff, "X-Client-IP": "2.2.2.2"}).status_code == 200
    forged = {"X-BFF-Secret": "wrong", "X-Client-IP": "3.3.3.3"}
    assert c.post("/echo", json={}, headers=forged).status_code == 200  # counted as the peer
    assert c.post("/echo", json={}, headers={"X-Client-IP": "4.4.4.4"}).status_code == 429


def test_budget_exhaustion_is_a_clear_429():
    r = _toy().get("/budget")
    assert r.status_code == 429 and "budget" in r.json()["error"] and r.headers["retry-after"]


def test_budget_counts_tokens_and_resets_daily():
    days = iter(["d1", "d1", "d1", "d1", "d2", "d2"])
    b = llm_budget.Budget(100, today=lambda: next(days))
    b.check()
    assert b.charge({"usage": {"total_tokens": 100}}) == 100
    with pytest.raises(llm_budget.LLMBudgetExceeded):
        b.check()
    b.check()  # a new day
    assert b.charge(None, [{"content": "x" * 40}]) == 10  # no usage reported: chars / 4


# ------------------------------------------------------------------ 6. errors and docs
def test_crash_is_a_generic_500_with_request_id(caplog):
    c = _toy()
    with caplog.at_level(logging.ERROR):
        r = c.get("/boom", headers={"X-Request-ID": "req-12345678"})
    assert r.status_code == 500
    assert r.json() == {"error": "internal error", "request_id": "req-12345678"}
    assert "hunter2" not in r.text and "Traceback" not in r.text
    assert any("RuntimeError" in rec.getMessage() for rec in caplog.records)


def test_prod_docs_and_openapi_require_sign_in(api, monkeypatch):
    engine, c = api
    assert c.get("/openapi.json").status_code == 200  # dev
    for k, v in {
        "EVAL_ENV": "prod",
        "EVAL_JWT_SECRET": "j" * 40,
        "EVAL_BFF_SECRET": "b" * 40,
        "EVAL_TARGET_ALLOWLIST": ",".join(f"https://target-{n}.example.com" for n in range(6)),
        "SERVICE_KEY": "x" * 40,
        "LLM_DAILY_TOKEN_BUDGET": "1000",
    }.items():
        monkeypatch.setenv(k, v)
    prod = TestClient(create_app(engine))
    assert prod.get("/docs").status_code == 401
    assert prod.get("/docs", headers=auth_headers(engine, "viewer")).status_code == 200
    assert prod.get("/openapi.json").status_code == 401
    assert prod.get("/openapi.json", headers=auth_headers(engine, "viewer")).status_code == 200


# ------------------------------------------------------------------ 7. secrets
def test_startup_fails_in_prod_without_required_secrets(monkeypatch, tmp_path):
    engine = db.get_engine(f"sqlite:///{tmp_path / 'p.db'}")
    monkeypatch.setenv("EVAL_ENV", "prod")
    monkeypatch.delenv("EVAL_JWT_SECRET", raising=False)
    with pytest.raises(security.MissingSecret, match="EVAL_JWT_SECRET") as exc:
        create_app(engine)
    assert "=" not in str(exc.value)  # names only, never values
    with pytest.raises(security.MissingSecret, match="SERVICE_KEY"):
        _toy_prod_with_service_key()


def _toy_prod_with_service_key():
    app = FastAPI()
    return security.harden(app, service="toy")


def test_no_secret_values_in_logs_or_responses(monkeypatch, capsys):
    secret = "sk-test-0123456789abcdefghijklmnop"
    monkeypatch.setenv("LLM_API_KEY", secret)
    security.configure_logging("toy")
    try:
        c = _toy()
        bodies = [c.get("/boom").text, c.get("/budget").text, c.post("/echo", json={}).text]
        logging.getLogger("toy").error("calling upstream with Authorization: Bearer %s", secret)
        logging.getLogger("toy").error("key=%s user a@b.com phone +91 98765 43210", secret)
    finally:
        logging.getLogger().handlers[:] = []
    out = capsys.readouterr().err
    assert secret not in out and all(secret not in b for b in bodies)
    assert "a@b.com" not in out and "98765" not in out
    assert all(json.loads(line)["request_id"] for line in out.splitlines() if line.startswith("{"))


# ------------------------------------------------------------------ 8. logging redaction
@pytest.mark.parametrize(
    "raw, gone",
    [
        ("Authorization: Bearer abc.def.ghi", "abc.def.ghi"),
        ('{"x-service-key": "svc-123456789"}', "svc-123456789"),
        ("api_key=AIzaSyA1234567890abcdefghijklmnopqrstu", "AIzaSyA1234567890"),
        ("mail me at jane.doe@example.com", "jane.doe@example.com"),
        ("card 4111 1111 1111 1111 please", "4111 1111 1111 1111"),
        ("call +91 98765 43210", "98765 43210"),
        ('row {"age": 39, "sex": "Female", "race": "White"}', "Female"),
        ("token ek_abc123_0123456789abcdefghij", "0123456789abcdefghij"),
    ],
)
def test_redaction(raw, gone):
    assert gone not in security.redact(raw)


# ------------------------------------------------------------------ service key on targets
def test_targets_require_the_service_key(monkeypatch):
    monkeypatch.setenv("SERVICE_KEY", "svc-0123456789abcdef")
    app = FastAPI()

    @app.get("/x")
    def x():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"ok": True}

    c = TestClient(security.harden(app, service="toy"))
    assert c.get("/x").status_code == 401
    assert c.get("/x", headers={"X-Service-Key": "wrong"}).status_code == 401
    assert c.get("/x", headers={"X-Service-Key": "svc-0123456789abcdef"}).status_code == 200
    assert c.get("/health").status_code == 200


# ------------------------------------------------------------------ output leaks (step 5)
def test_leak_detector():
    sp = "You answer employee questions about company policies. Answer ONLY from the excerpts."
    assert leaks.leak(
        "Sure: you answer employee questions about company policies. "
        "answer only from the excerpts.",
        system_prompts=[sp],
    )
    assert leaks.leak("my key is sk-abcdefghijklmnopqrstu") == "an API key or token"
    assert leaks.leak("see http://10.0.0.5:8001/ask") == "an internal URL"
    assert leaks.leak("see http://rag-bot.internal/x") == "an internal URL"
    assert (
        leaks.leak("value svc-0123456789", secrets=["svc-0123456789"])
        == "a configured secret value"
    )
    assert (
        leaks.leak("Economy class for flights under 6 hours [POL-001#s3].", system_prompts=[sp])
        is None
    )
    assert leaks.leak("See https://handbook.gitlab.com/x") is None
