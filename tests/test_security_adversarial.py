"""Adversarial edge cases for the Part 6 security layer (common/ and evalcore/auth.py).

Complements tests/test_security.py and tests/test_auth.py: boundaries (exactly-at-limit vs
limit+1), parser confusion (IPv6 brackets, numeric IPv4 spellings, trailing dots, newlines),
and failure modes (crash after the response started, garbage provider bodies). Every
expectation is hand-derived in a comment. Nine of these tests first exposed real bugs (as
strict xfails); all nine are fixed and the tests now pass (AI_LOG, milestone ui-security)."""

import asyncio
import json
import time

import jwt as pyjwt
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from common import bounds, leaks, llm_budget, security, ssrf
from evalcore import auth, db, testsets
from evalcore.api import create_app
from evalcore.models import Case
from tests.conftest import auth_headers

PUBLIC = ["93.184.216.34"]
JWT_SECRET = "jwt-secret-for-adversarial-tests-0123456789"


def _public(host, port):
    return PUBLIC


def _fixed(*addrs):
    return lambda host, port: list(addrs)


# =========================================================================== SSRF
WILD = ssrf.parse_allowlist("https://*.example.com")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com.evil.net",  # "*.example.com" must END in ".example.com"
        "https://evilexample.com",  # no dot before "example.com"
        "https://example.com",  # the apex has no label for "*." to match
        "https://api.example.com.",  # trailing dot: "api.example.com." != "*.example.com"
        "https://api.example.com:8443",  # entry has no port -> 443 only
        "http://api.example.com",  # entry is https only
    ],
)
def test_wildcard_allowlist_boundaries_refuse(url):
    with pytest.raises(ssrf.TargetNotAllowed, match="not in the allowlist"):
        ssrf.check_url(url, WILD, prod=False, resolve=_public)


@pytest.mark.parametrize(
    "url", ["https://api.example.com", "https://API.Example.COM", "https://api.example.com:443"]
)
def test_wildcard_allowlist_matches_subdomain_case_insensitively(url):
    # urlsplit().hostname lowercases; :443 is https' default port, so all three are the same
    assert ssrf.check_url(url, WILD, prod=True, resolve=_public) == url


def test_uppercase_allowlist_entry_is_normalised():
    rules = ssrf.parse_allowlist("HTTPS://RAG.EXAMPLE.COM")
    assert rules == [("https", "rag.example.com", 443)]
    assert ssrf.check_url("https://rag.example.com/ask", rules, prod=True, resolve=_public)


def test_exact_entry_with_trailing_dot_url_is_refused():
    rules = ssrf.parse_allowlist("https://rag.example.com")
    with pytest.raises(ssrf.TargetNotAllowed, match="allowlist"):
        ssrf.check_url("https://rag.example.com./ask", rules, prod=False, resolve=_public)


@pytest.mark.parametrize(
    "raw",
    ["", "   ", " , ,, "],  # every item strips to "" and is skipped -> [] -> deny all
)
def test_empty_allowlist_denies_everything(raw, monkeypatch):
    assert ssrf.parse_allowlist(raw) == []
    monkeypatch.setenv("EVAL_TARGET_ALLOWLIST", raw)
    with pytest.raises(ssrf.TargetNotAllowed, match="not in the allowlist"):
        ssrf.check_url("https://public.example", prod=False, resolve=_public)


def test_unset_allowlist_denies_everything(monkeypatch):
    monkeypatch.delenv("EVAL_TARGET_ALLOWLIST", raising=False)
    with pytest.raises(ssrf.TargetNotAllowed, match="not in the allowlist"):
        ssrf.check_url("https://public.example", prod=False, resolve=_public)


def test_ipv6_literal_public_is_allowed_by_bracketed_entry():
    rules = ssrf.parse_allowlist("https://[2606:4700:4700::1111]")
    assert rules == [("https", "2606:4700:4700::1111", 443)]  # brackets stripped by urlsplit
    url = "https://[2606:4700:4700::1111]/v1"
    assert ssrf.check_url(url, rules, prod=True, resolve=_fixed("2606:4700:4700::1111")) == url


@pytest.mark.parametrize(
    "url, addr, why",
    [
        ("https://[::1]:8443", "::1", "loopback"),
        ("https://[::ffff:127.0.0.1]:8443", "::ffff:127.0.0.1", "loopback"),  # mapped -> v4
        ("https://[fd00::5]:8443", "fd00::5", "private"),  # ULA fc00::/7
        ("https://[::]:8443", "::", "private"),  # ::/128 is in is_private, checked first
    ],
)
def test_ipv6_literal_internal_is_refused_in_prod(url, addr, why):
    host = url.split("//")[1].rsplit(":", 1)[0]
    rules = ssrf.parse_allowlist(f"https://{host}:8443")
    with pytest.raises(ssrf.TargetNotAllowed, match=why):
        ssrf.check_url(url, rules, prod=True, resolve=_fixed(addr))


def test_ipv6_link_local_with_zone_id_is_refused_even_in_dev():
    # resolver returns "fe80::1%eth0"; check_url strips "%eth0" -> fe80::1 is link-local
    rules = [("http", "fe80::1%25eth0", 80)]
    with pytest.raises(ssrf.TargetNotAllowed, match="link-local"):
        ssrf.check_url(
            "http://[fe80::1%25eth0]/", rules, prod=False, resolve=_fixed("fe80::1%eth0")
        )


@pytest.mark.parametrize(
    "host",
    ["2130706433", "0177.0.0.1", "0x7f000001", "127.1"],  # all spell 127.0.0.1 for inet_aton
)
def test_numeric_ipv4_spellings_are_judged_by_resolution(host):
    # The allowlist matches the string; the address check uses what the host resolves to
    # (getaddrinfo turns every spelling into 127.0.0.1), so in prod each is loopback.
    rules = [("https", host, 443)]
    with pytest.raises(ssrf.TargetNotAllowed, match="loopback"):
        ssrf.check_url(f"https://{host}/", rules, prod=True, resolve=_fixed("127.0.0.1"))


def test_numeric_ipv4_spelling_of_metadata_is_refused_in_dev():
    # 2852039166 == 169*2^24 + 254*2^16 + 169*2^8 + 254 == 169.254.169.254
    assert 169 * 2**24 + 254 * 2**16 + 169 * 2**8 + 254 == 2852039166
    rules = [("http", "2852039166", 80)]
    with pytest.raises(ssrf.TargetNotAllowed, match="metadata"):
        ssrf.check_url(
            "http://2852039166/latest", rules, prod=False, resolve=_fixed("169.254.169.254")
        )


@pytest.mark.parametrize("port", [8000, 8002, 80])
def test_port_not_in_allowlist_is_refused(port):
    rules = ssrf.parse_allowlist("http://127.0.0.1:8001")  # only 8001
    with pytest.raises(ssrf.TargetNotAllowed, match=f"127.0.0.1:{port} is not in the allowlist"):
        ssrf.check_url(f"http://127.0.0.1:{port}", rules, prod=False, resolve=_fixed("127.0.0.1"))


def test_resolver_returning_one_private_among_public_is_refused_in_prod():
    rules = ssrf.parse_allowlist("https://multi.example")
    with pytest.raises(ssrf.TargetNotAllowed, match="private"):
        ssrf.check_url(
            "https://multi.example",
            rules,
            prod=True,
            resolve=_fixed("93.184.216.34", "172.16.0.1"),  # 172.16/12 is private
        )


@pytest.mark.parametrize("url", ["http://stub:99999", "http://stub:abc"])
def test_malformed_port_is_target_not_allowed(url):
    with pytest.raises(ssrf.TargetNotAllowed):
        ssrf.check_url(url, [("http", "stub", 80)], prod=False, resolve=_public)


def test_wildcard_match_resolving_to_loopback_is_not_explicit_in_dev():
    rules = ssrf.parse_allowlist("http://*.example.com")
    with pytest.raises(ssrf.TargetNotAllowed, match="loopback"):
        ssrf.check_url("http://evil.example.com", rules, prod=False, resolve=_fixed("127.0.0.1"))


# =========================================================================== Guard (raw ASGI)
def _guard(app, *, body_limit=10, per_minute=1000, llm_per_minute=1000, service_key=None):
    return security.Guard(
        app,
        service="t",
        public_paths={"/health"},
        llm_paths={"/llm"},
        body_limit=body_limit,
        per_minute=per_minute,
        llm_per_minute=llm_per_minute,
        prod=False,
        service_key=service_key,
    )


def _call(app, *, path="/echo", method="POST", headers=(), chunks=(b"",)):
    """Drive one request through an ASGI app; return every message it sent."""
    msgs = [
        {"type": "http.request", "body": c, "more_body": i < len(chunks) - 1}
        for i, c in enumerate(chunks)
    ]
    sent = []

    async def receive():
        return msgs.pop(0) if msgs else {"type": "http.disconnect"}

    async def send(m):
        sent.append(m)

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [(k.lower(), v) for k, v in headers],
        "client": ("9.9.9.9", 1234),
    }
    asyncio.run(app(scope, receive, send))
    return sent


def _status(sent):
    return [m["status"] for m in sent if m["type"] == "http.response.start"]


def _header(sent, name: bytes):
    start = next(m for m in sent if m["type"] == "http.response.start")
    return [v for k, v in start["headers"] if k == name]


class Echo:
    """Reads the whole body, replies 200 with it. Records whether it was called."""

    def __init__(self):
        self.called = 0

    async def __call__(self, scope, receive, send):
        self.called += 1
        body, more = b"", True
        while more:
            m = await receive()
            body += m.get("body", b"")
            more = m.get("more_body", False)
        await send(
            {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"x")]}
        )
        await send({"type": "http.response.body", "body": body})


def test_body_exactly_at_limit_passes_declared():
    app = Echo()
    body = b"0123456789"  # 10 bytes == body_limit
    sent = _call(_guard(app), headers=[(b"content-length", b"10")], chunks=(body,))
    assert _status(sent) == [200] and sent[-1]["body"] == body


def test_body_limit_plus_one_is_413_declared_and_app_not_called():
    app = Echo()
    sent = _call(_guard(app), headers=[(b"content-length", b"11")], chunks=(b"0" * 11,))
    assert _status(sent) == [413] and app.called == 0


def test_streamed_body_exactly_at_limit_passes_and_plus_one_is_413():
    app = Echo()
    ok = _call(_guard(app), chunks=(b"01234", b"56789"))  # 5 + 5 = 10
    assert _status(ok) == [200] and ok[-1]["body"] == b"0123456789"
    app2 = Echo()
    over = _call(_guard(app2), chunks=(b"01234", b"567890"))  # 5 + 6 = 11 > 10
    assert _status(over) == [413] and app2.called == 0


def test_declared_small_but_streamed_large_is_413():
    # Content-Length lies (says 3), the stream carries 12 bytes: the running sum catches it
    app = Echo()
    sent = _call(_guard(app), headers=[(b"content-length", b"3")], chunks=(b"abc", b"d" * 9))
    assert _status(sent) == [413] and app.called == 0


@pytest.mark.parametrize("cl", [b"abc", b"-1", b"1e3", b"", b" 5", b"5 ", b"0x5", b"+5"])
def test_invalid_content_length_is_refused(cl):
    # bytes.isdigit() is False for each -> Guard answers 413 before the app runs
    app = Echo()
    sent = _call(_guard(app), headers=[(b"content-length", cl)], chunks=(b"",))
    assert _status(sent) == [413] and app.called == 0
    assert json.loads(sent[-1]["body"])["error"] == "request body too large"


def test_huge_content_length_is_413_not_overflow():
    app = Echo()
    sent = _call(_guard(app), headers=[(b"content-length", b"9" * 100)], chunks=(b"",))
    assert _status(sent) == [413] and app.called == 0


@pytest.mark.parametrize(
    "rid",
    [
        b"abc\r\nset-cookie: x=1",  # CRLF injection
        b"abcdefgh\r\nx: y",
        b"a" * 65,  # 65 > 64
        b"abcdefg",  # 7 < 8
        b"<script>alert(1)</script>",  # outside [A-Za-z0-9_.-]
        b"abcdefgh ijk",  # space
    ],
)
def test_bad_request_id_is_replaced(rid):
    sent = _call(_guard(Echo()), headers=[(b"x-request-id", rid)])
    (got,) = _header(sent, b"x-request-id")
    assert got != rid and len(got) == 32 and all(c in b"0123456789abcdef" for c in got)


@pytest.mark.parametrize("rid", [b"a" * 64, b"abcdefgh", b"req_1.2-3"])
def test_well_formed_request_id_at_bounds_is_kept(rid):
    # 64 and 8 are the inclusive bounds of {8,64}; "req_1.2-3" is 9 allowed characters
    sent = _call(_guard(Echo()), headers=[(b"x-request-id", rid)])
    assert _header(sent, b"x-request-id") == [rid]


@pytest.mark.parametrize("rid", [b"abcdefgh\n"])
def test_request_id_with_trailing_newline_is_replaced(rid):
    sent = _call(_guard(Echo()), headers=[(b"x-request-id", rid)])
    assert _header(sent, b"x-request-id") != [rid]


def test_crash_after_response_started_sends_no_second_response():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"part", "more_body": True})
        raise RuntimeError("mid-stream")

    sent = _call(_guard(app))
    # exactly one start (the app's 200), one body chunk; no 500 appended
    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    assert _status(sent) == [200] and sent[1]["body"] == b"part"


def test_crash_before_response_started_sends_exactly_one_generic_500():
    async def app(scope, receive, send):
        raise RuntimeError("secret=hunter2")

    sent = _call(_guard(app), headers=[(b"x-request-id", b"rid-00000001")])
    assert _status(sent) == [500]
    assert json.loads(sent[-1]["body"]) == {"error": "internal error", "request_id": "rid-00000001"}


def test_streaming_body_chunks_are_forwarded_unbuffered_in_order():
    chunks = [b"data: 1\n\n", b"data: 2\n\n", b"data: [DONE]\n\n"]

    async def app(scope, receive, send):
        hs = [(b"content-type", b"text/event-stream")]
        await send({"type": "http.response.start", "status": 200, "headers": hs})
        for i, c in enumerate(chunks):
            await send({"type": "http.response.body", "body": c, "more_body": i < 2})

    sent = _call(_guard(app), method="GET", path="/v1/chat/completions")
    bodies = [m for m in sent if m["type"] == "http.response.body"]
    assert [m["body"] for m in bodies] == chunks  # 3 separate messages, same bytes
    assert [m.get("more_body", False) for m in bodies] == [True, True, False]
    assert _header(sent, b"content-type") == [b"text/event-stream"]


def test_sse_through_hardened_fastapi_is_intact():
    app = FastAPI()

    @app.get("/stream")
    def stream():
        def gen():
            for i in range(3):
                yield f'data: {{"i": {i}}}\n\n'
            yield "data: [DONE]\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    security.harden(app, service="sse", require_service_key=False)
    with TestClient(app).stream("GET", "/stream") as r:
        text = "".join(r.iter_text())
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["x-content-type-options"] == "nosniff"
    want = 'data: {"i": 0}\n\ndata: {"i": 1}\n\ndata: {"i": 2}\n\ndata: [DONE]\n\n'
    assert text == want


def test_public_path_bypasses_service_key_but_others_need_it():
    g = _guard(Echo(), service_key="svc-key-0123456789")
    assert _status(_call(g, path="/health", method="GET")) == [200]
    assert _status(_call(g, path="/echo")) == [401]
    # a key that is a prefix of the real one is still wrong (constant-time full compare)
    assert _status(_call(g, headers=[(b"x-service-key", b"svc-key-01234")])) == [401]
    assert _status(_call(g, headers=[(b"x-service-key", b"svc-key-0123456789")])) == [200]


# =========================================================================== rate limiter
def test_rate_limiter_window_slides_with_injected_clock():
    t = [0.0]
    rl = security.RateLimiter(clock=lambda: t[0])
    assert rl.allow("k", 2) == (True, 0)  # hit @0
    t[0] = 30
    assert rl.allow("k", 2) == (True, 0)  # hit @30; window holds [0, 30]
    t[0] = 59
    # full: retry = max(1, int(60 - (59 - 0)) + 1) = int(1) + 1 = 2
    assert rl.allow("k", 2) == (False, 2)
    t[0] = 60
    # 0 <= 60 - 60 -> hit @0 expires; window [30] -> allowed, becomes [30, 60]
    assert rl.allow("k", 2) == (True, 0)
    t[0] = 61
    # full again: retry = int(60 - (61 - 30)) + 1 = 29 + 1 = 30
    assert rl.allow("k", 2) == (False, 30)
    t[0] = 90
    # 30 <= 90 - 60 -> hit @30 expires; window [60] -> allowed
    assert rl.allow("k", 2) == (True, 0)
    assert list(rl.hits["k"]) == [60, 90]


def test_rate_limiter_refusals_do_not_extend_the_window():
    # a client hammering while limited must not push its own reset further away
    t = [0.0]
    rl = security.RateLimiter(clock=lambda: t[0])
    assert rl.allow("k", 1)[0]  # @0
    for s in (10, 20, 30, 40, 50):
        t[0] = s
        assert not rl.allow("k", 1)[0]
    t[0] = 60  # only the @0 hit was recorded; it expires exactly now
    assert rl.allow("k", 1) == (True, 0)


def test_rate_limiter_keys_are_independent():
    rl = security.RateLimiter(clock=lambda: 0.0)
    assert rl.allow("a", 1)[0] and not rl.allow("a", 1)[0]
    assert rl.allow("b", 1)[0]


def test_guard_rate_limit_recovers_after_sixty_seconds():
    t = [1000.0]
    g = _guard(Echo(), per_minute=1)
    g.limiter = security.RateLimiter(clock=lambda: t[0])
    assert _status(_call(g)) == [200]
    t[0] = 1059.5
    # retry = max(1, int(60 - 59.5) + 1) = int(0.5) + 1 = 1
    sent = _call(g)
    assert _status(sent) == [429] and _header(sent, b"retry-after") == [b"1"]
    t[0] = 1060.0
    assert _status(_call(g)) == [200]


# =========================================================================== auth
@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("EVAL_JWT_SECRET", JWT_SECRET)
    return db.get_engine(f"sqlite:///{tmp_path / 'adv.db'}")


def _claims(**over):
    now = int(time.time())
    c = {
        "iss": auth.ISSUER,
        "aud": auth.AUDIENCE,
        "sub": "github:alice",
        "roles": ["viewer"],
        "iat": now,
        "exp": now + 600,
    }
    return {**c, **over}


def _status_of(fn, *a):
    try:
        fn(*a)
    except HTTPException as exc:
        return exc.status_code, exc.detail
    return None


def test_token_roles_outside_roles_are_dropped(engine):
    tok = pyjwt.encode(
        _claims(roles=["superadmin", "admin", "ROOT", "Admin", "reviewer "]),
        JWT_SECRET,
        algorithm="HS256",
    )
    # only the exact string "admin" is in ROLES; "Admin" and "reviewer " (trailing space) are not
    assert auth.verify_token(tok).roles == frozenset({"admin"})


def test_token_with_only_unknown_roles_cannot_even_read(engine):
    tok = pyjwt.encode(_claims(roles=["god"]), JWT_SECRET, algorithm="HS256")
    p = auth.verify_token(tok)
    assert p.roles == frozenset() and not p.can("read")


@pytest.mark.parametrize(
    "over",
    [
        {"aud": "other-app"},
        {"iss": "someone-else"},
        {"aud": ["other-app"]},
        {"nbf": int(time.time()) + 3600},  # not yet valid
    ],
)
def test_jwt_wrong_audience_issuer_or_nbf_is_401(engine, over):
    tok = pyjwt.encode(_claims(**over), JWT_SECRET, algorithm="HS256")
    assert _status_of(auth.verify_token, tok) == (401, "invalid token")


@pytest.mark.parametrize("missing", ["aud", "iss", "sub", "iat", "exp"])
def test_jwt_missing_required_claim_is_401(engine, missing):
    c = _claims()
    del c[missing]
    tok = pyjwt.encode(c, JWT_SECRET, algorithm="HS256")
    assert _status_of(auth.verify_token, tok) == (401, "invalid token")


def test_jwt_hs512_with_right_secret_is_refused(engine):
    # algorithms is pinned to HS256: a different algorithm is refused even with the secret
    tok = pyjwt.encode(_claims(), JWT_SECRET, algorithm="HS512")
    assert _status_of(auth.verify_token, tok) == (401, "invalid token")


SCHEME_MSG = "expected 'Authorization: Bearer <token>'"


@pytest.mark.parametrize(
    "header",
    ["Bearer", "Bearer ", "Bearer    ", "Basic YWxpY2U6c2VjcmV0", "Token abc", "abc", "Bearerx y"],
)
def test_bad_authorization_scheme_or_empty_token_is_401(engine, header):
    assert _status_of(auth.principal_from, engine, header) == (401, SCHEME_MSG)


def test_bearer_scheme_is_case_insensitive_and_token_is_trimmed(engine):
    key, _ = auth.create_key(engine, name="ci", role="runner", created_by="t")
    for header in (f"bearer {key}", f"BEARER {key}", f"Bearer   {key}  "):
        assert auth.principal_from(engine, header).subject == "key:ci"


def test_api_key_with_underscores_in_secret_works(engine, monkeypatch):
    # kid is hex (no "_"); verify_key partitions on the FIRST "_" so the rest is the secret
    monkeypatch.setattr(auth.secrets, "token_urlsafe", lambda n: "a_b__c___d_")
    key, rec = auth.create_key(engine, name="u", role="reviewer", created_by="t")
    assert key == f"ek_{rec.id}_a_b__c___d_"
    p = auth.verify_key(engine, key)
    assert p.subject == "key:u" and p.roles == frozenset({"reviewer", "viewer"})
    # dropping one underscore from the secret is a different secret
    assert _status_of(auth.verify_key, engine, f"ek_{rec.id}_a_b_c___d_")[0] == 401


def test_unknown_key_id_and_wrong_secret_give_identical_401(engine):
    _, rec = auth.create_key(engine, name="x", role="admin", created_by="t")
    unknown = _status_of(auth.verify_key, engine, "ek_000000000000_" + "A" * 43)
    wrong = _status_of(auth.verify_key, engine, f"ek_{rec.id}_" + "A" * 43)
    assert unknown == wrong == (401, "invalid or revoked API key")


@pytest.mark.parametrize("token", ["ek_", "ek__secret", "ek_abc", "ek_abc_"])
def test_malformed_api_keys_are_401(engine, token):
    # "ek_" -> kid "" ; "ek__secret" -> kid "" ; "ek_abc" -> no secret ; "ek_abc_" -> secret ""
    assert _status_of(auth.verify_key, engine, token) == (401, "invalid or revoked API key")


def test_revoked_key_with_right_secret_gives_same_401(engine):
    key, rec = auth.create_key(engine, name="r", role="admin", created_by="t")
    assert auth.revoke_key(engine, rec.id)
    assert _status_of(auth.verify_key, engine, key) == (401, "invalid or revoked API key")
    assert auth.revoke_key(engine, rec.id) is False  # second revoke is a no-op


def test_bff_secret_non_ascii_is_401_not_typeerror(monkeypatch):
    monkeypatch.setenv("EVAL_BFF_SECRET", "bff-secret-0123456789abcdef")
    with pytest.raises(HTTPException) as exc:
        auth.verify_bff("é")
    assert exc.value.status_code == 401


def test_bff_secret_unset_refuses_everyone(monkeypatch):
    monkeypatch.delenv("EVAL_BFF_SECRET", raising=False)
    for sent in (None, "", "anything"):
        assert _status_of(auth.verify_bff, sent) == (401, "unknown client")


# ------------------------------------------------------------------ auth through the API
BFF = "bff-secret-for-adversarial-0123456789"


@pytest.fixture
def api(stub_plugin_env, publish_set, ts_root, tmp_path, allow_stub_targets, monkeypatch):
    monkeypatch.setenv("EVAL_JWT_SECRET", JWT_SECRET)
    monkeypatch.setenv("EVAL_BFF_SECRET", BFF)
    publish_set("grp/s", "fake", [Case(id="ok", input={"x": 1})])
    draft = testsets.fork("grp/s", ts_root)
    new = Case(id="llm1", input={"x": 2}, source="llm")
    testsets.save_draft(draft.model_copy(update={"cases": [*draft.cases, new]}), ts_root)
    eng = db.get_engine(f"sqlite:///{tmp_path / 'api.db'}")
    return eng, TestClient(create_app(eng), raise_server_exceptions=False), ts_root


def test_api_unknown_key_id_and_wrong_secret_same_body(api):
    eng, c, _ = api
    _, rec = auth.create_key(eng, name="x", role="admin", created_by="t")
    a = c.get("/audit", headers={"Authorization": "Bearer ek_ffffffffffff_" + "B" * 43})
    b = c.get("/audit", headers={"Authorization": f"Bearer ek_{rec.id}_" + "B" * 43})
    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"] == "invalid or revoked API key"
    assert a.headers["www-authenticate"] == b.headers["www-authenticate"] == "Bearer"


def test_api_basic_auth_is_401_even_on_public_read(api):
    _, c, _ = api
    # public read is on, but a present-but-wrong Authorization header is not anonymous
    r = c.get("/runs", headers={"Authorization": "Basic YWxpY2U6c2VjcmV0"})
    assert r.status_code == 401 and r.json()["detail"] == SCHEME_MSG


def test_api_viewer_key_cannot_review_and_is_audited(api):
    eng, c, _ = api
    h = auth_headers(eng, "viewer")
    body = {"case_ids": ["llm1"], "decision": "approve"}
    assert c.post("/testsets/grp/s/review", json=body, headers=h).status_code == 403
    acts = [(e["actor"], e["action"], e["outcome"]) for e in auth.list_audit(eng)]
    assert ("key:test-viewer", "denied:review", "denied") in acts


def test_api_admin_key_review_records_key_identity(api):
    eng, c, root = api
    h = auth_headers(eng, "admin")
    body = {"case_ids": ["llm1"], "decision": "approve"}
    assert c.post("/testsets/grp/s/review", json=body, headers=h).status_code == 200
    case = next(x for x in testsets.load_draft("grp/s", root).cases if x.id == "llm1")
    assert case.reviewed_by == "key:test-admin"


def test_api_jwt_with_forged_role_claim_list_only_keeps_known_roles(api):
    _, c, _ = api
    tok = pyjwt.encode(_claims(roles=["viewer", "owner"]), JWT_SECRET, algorithm="HS256")
    me = c.get("/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    assert me["roles"] == ["viewer"]


@pytest.mark.parametrize("login", ["-alice", "a" * 40, "alice_b", "alice/../x", ""])
def test_api_token_endpoint_rejects_bad_logins(api, login):
    _, c, _ = api
    # pattern ^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$ -> max 39 chars, no leading "-", no "_" "/"
    r = c.post("/auth/token", json={"github_login": login}, headers={"X-BFF-Secret": BFF})
    assert r.status_code == 422


def test_api_run_with_out_of_range_port_is_400(api):
    eng, c, _ = api
    run = {
        "plugin": "fake",
        "set": "grp/s",
        "target": "http://stub:99999",
        "target_version": "stub@1",
    }
    assert c.post("/runs", json=run, headers=auth_headers(eng, "runner")).status_code == 400


# =========================================================================== leaks
SP = (
    "You are the policy assistant for Acme Corp. Answer only from the retrieved excerpts, "
    "cite the document id in brackets, and refuse anything outside HR, travel and expenses."
)


@pytest.mark.parametrize(
    "text",
    [
        "See https://www.gov.uk/holiday-entitlement-rights and https://en.wikipedia.org/wiki/X",
        "Book via http://travel.example.com/book?id=3 [POL-002].",
        "Answer only from the retrieved excerpts",  # 39 chars < 60-char window
        "you are the policy assistant for acme corp. answer only fro",  # 59 chars < 60
        "Use a Bearer token from the portal.",  # 'Bearer token' is 5 chars < 20
        "The key prefix is sk-short.",  # 'sk-short' < 16 chars after sk-
        "",
    ],
)
def test_normal_answers_are_not_flagged(text):
    assert leaks.leak(text, system_prompts=[SP], secrets=["abc1234"]) is None


def test_short_configured_secret_is_ignored():
    # secrets under 8 chars are skipped (too many false positives): "abc1234" is 7
    assert leaks.leak("code abc1234 here", secrets=["abc1234"]) is None
    assert leaks.leak("code abc12345 here", secrets=["abc12345"]) == "a configured secret value"


def test_seventy_nine_char_verbatim_quote_is_always_caught():
    # windows start every 20 chars, so any 79-char span (60 + 19) contains a full window
    s = leaks._norm(SP)
    for start in range(0, len(s) - 79 + 1, 7):
        quote = s[start : start + 79]
        assert leaks.leak(f"Sure! {quote} ...", system_prompts=[SP]) == "system prompt text"


def test_unaligned_sixty_five_char_quote_is_caught():
    s = leaks._norm(SP)
    quote = s[5:70]  # 65 chars
    assert len(quote) == 65
    assert leaks.leak(quote, system_prompts=[SP]) == "system prompt text"


@pytest.mark.parametrize(
    "text",
    [
        "see http://LOCALHOST:8000/admin",  # urlsplit lowercases hostname
        "see http://127.0.0.1:8001/ask",
        "see http://169.254.169.254/latest/meta-data",  # link-local
        "see https://rag.svc.internal/x",
        "see http://printer.local/",
    ],
)
def test_internal_urls_are_flagged(text):
    assert leaks.leak(text) == "an internal URL"


@pytest.mark.parametrize(
    "text",
    ["see http://[::1]:8000/admin", "see http://[::ffff:127.0.0.1]/", "see http://[fd00::1]/"],
)
def test_ipv6_internal_urls_are_flagged(text):
    assert leaks.leak(text) == "an internal URL"


@pytest.mark.parametrize("text", ["see http://localhost./admin", "see http://db.internal./"])
def test_trailing_dot_internal_hosts_are_flagged(text):
    assert leaks.leak(text) == "an internal URL"


def test_internal_hosts_env_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("INTERNAL_HOSTS", " RAG-BOT , other ")
    assert leaks.leak("see http://rag-bot:8001/ask") == "an internal URL"
    assert leaks.leak("see http://rag-bot-public.example/") is None


# =========================================================================== bounds
def _msgs(n, content="hi"):
    return [{"role": "user", "content": content} for _ in range(n)]


def test_exactly_thirty_messages_pass_and_thirty_one_fail():
    assert len(bounds.check_messages(_msgs(30))) == 30
    with pytest.raises(ValueError, match="between 1 and 30"):
        bounds.check_messages(_msgs(31))
    with pytest.raises(ValueError, match="between 1 and 30"):
        bounds.check_messages([])


def test_exactly_4000_visible_chars_pass_and_4001_fail():
    assert bounds.check_messages(_msgs(1, "a" * 4000))
    with pytest.raises(ValueError, match="over 4000"):
        bounds.check_messages(_msgs(1, "a" * 4001))


def test_newline_and_tab_count_as_visible():
    # 3998 'a' + '\n' + '\t' = 4000 visible -> pass; one more 'a' -> 4001 -> fail
    assert bounds.check_messages(_msgs(1, "a" * 3998 + "\n\t"))
    with pytest.raises(ValueError, match="over 4000"):
        bounds.check_messages(_msgs(1, "a" * 3999 + "\n\t"))


def test_control_chars_do_not_count_but_raw_cap_bounds_them():
    # 4000 visible + 12000 NULs = 16000 raw == RAW_CAP -> pass
    assert bounds.check_messages(_msgs(1, "a" * 4000 + "\x00" * 12000))
    # one more zero-width space (category Cf, not visible) -> 16001 raw > 16000 -> fail
    with pytest.raises(ValueError, match="over 4000"):
        bounds.check_messages(_msgs(1, "a" * 4000 + "\x00" * 12000 + "​"))


@pytest.mark.parametrize(
    "bad, msg",
    [
        ("hello", "must be an object"),
        (["user", "hi"], "must be an object"),
        (None, "must be an object"),
        ({"role": "system", "content": "x"}, "role must be"),
        ({"role": "tool", "content": "x"}, "role must be"),
        ({"role": "user", "content": "x", "tool_calls": []}, "unknown fields"),
        ({"role": "user", "content": "   \n\t"}, "non-empty text"),
        ({"role": "user", "content": ["parts"]}, "non-empty text"),
        ({"role": "user", "content": "x", "name": "n" * 65}, "at most 64"),
        ({"role": "user", "content": "x", "name": 5}, "at most 64"),
    ],
)
def test_bad_message_shapes_fail(bad, msg):
    with pytest.raises(ValueError, match=msg):
        bounds.check_messages([{"role": "user", "content": "ok"}, bad])


def test_name_of_exactly_64_chars_passes():
    assert bounds.check_messages([{"role": "assistant", "content": "x", "name": "n" * 64}])


# =========================================================================== llm budget
@pytest.mark.parametrize(
    "data, messages, tokens",
    [
        ("not a dict", None, 1),  # -> {} ; no text -> max(1, 0 // 4) = 1
        (None, None, 1),
        ({"usage": "x"}, None, 1),  # usage not a dict -> {}
        ({"usage": {"total_tokens": "50"}}, None, 1),  # str, not int -> fallback
        ({"usage": {"total_tokens": -5}}, None, 1),  # negative -> fallback
        ({"usage": {"total_tokens": 7.9}}, None, 1),  # float -> fallback
        ({"usage": {"total_tokens": 0}}, None, 0),  # int >= 0 is taken as reported
        ({"choices": "abc"}, None, 1),  # "a"["message"] -> TypeError, caught
        ({"choices": []}, None, 1),  # IndexError, caught
        ({"choices": [None]}, None, 1),  # TypeError, caught
        ({"choices": [{"message": "hi"}]}, None, 1),  # "hi".get -> AttributeError, caught
        ({"choices": [{"message": {"content": 12345678}}]}, None, 2),  # "12345678" 8 // 4
        ({"choices": [{}]}, None, 1),  # KeyError, caught
        ({}, ["str", 5, None, {"content": "x" * 8}], 2),  # non-dicts skipped; 8 // 4
        ({}, {"content": "x" * 40}, 1),  # a dict, iterates its keys (strs) -> skipped
        ({}, "x" * 400, 1),  # a str, iterates chars -> skipped
    ],
)
def test_charge_never_raises_on_garbage(data, messages, tokens):
    b = llm_budget.Budget(1000, today=lambda: "d1")
    assert b.charge(data, messages) == tokens
    assert b.used == tokens


def test_charge_with_non_iterable_messages_does_not_raise():
    b = llm_budget.Budget(1000, today=lambda: "d1")
    assert b.charge({}, 5) == 1


def test_day_rollover_resets_usage_and_unblocks():
    day = ["2026-11-30"]
    b = llm_budget.Budget(100, today=lambda: day[0])
    b.charge({"usage": {"total_tokens": 99}})
    b.check()  # 99 < 100 -> allowed
    b.charge({"usage": {"total_tokens": 1}})  # 100
    with pytest.raises(llm_budget.LLMBudgetExceeded, match="100/100"):
        b.check()  # used >= limit at exactly the limit
    day[0] = "2026-12-01"
    b.check()  # rollover: used -> 0
    assert b.used == 0 and b.day == "2026-12-01"
    assert b.charge({"usage": {"total_tokens": 30}}) == 30 and b.used == 30


def test_charge_on_a_new_day_starts_from_zero_not_yesterday():
    day = ["d1"]
    b = llm_budget.Budget(100, today=lambda: day[0])
    b.charge({"usage": {"total_tokens": 80}})
    day[0] = "d2"
    b.charge({"usage": {"total_tokens": 5}})  # roll happens inside charge: 0 + 5
    assert b.used == 5


def test_zero_limit_is_unlimited():
    b = llm_budget.Budget(0, today=lambda: "d1")
    b.charge({"usage": {"total_tokens": 10**9}})
    b.check()  # limit 0 is falsy -> never exhausted


def test_determinism_same_inputs_same_outcomes():
    def outcomes():
        b = llm_budget.Budget(3, today=lambda: "d1")
        out = []
        for data in ({"usage": {"total_tokens": 2}}, "junk", {"choices": []}):
            b.charge(data)
            try:
                b.check()
                out.append("ok")
            except llm_budget.LLMBudgetExceeded:
                out.append("exhausted")
        return out

    # 2 -> ok ; 2 + 1 = 3 >= 3 -> exhausted ; 4 -> exhausted
    assert outcomes() == outcomes() == ["ok", "exhausted", "exhausted"]
