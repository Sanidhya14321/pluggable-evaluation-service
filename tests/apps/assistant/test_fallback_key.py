"""A daily-quota 429 switches the client to the fallback key once; a per-minute 429 does not."""

import json

import httpx
from assistant.llm import LLMClient

DAILY = (
    '[{"error": {"code": 429, "details": '
    '[{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}]'
)


def client(handler, tmp_path, fallback="key-2"):
    return LLMClient(
        model="m",
        base_url="http://llm.test/v1",
        api_key="key-1",
        fallback_api_key=fallback,
        seed=None,
        cache_dir=tmp_path,
        transport=httpx.MockTransport(handler),
    )


def ok(content="hi"):
    return httpx.Response(
        200,
        json={
            "model": "m",
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        },
    )


def test_daily_quota_switches_to_the_fallback_key(tmp_path):
    keys = []

    def handler(r):
        keys.append(r.headers["authorization"])
        return httpx.Response(429, text=DAILY) if keys[-1] == "Bearer key-1" else ok()

    c = client(handler, tmp_path)
    assert c.complete([{"role": "user", "content": "q"}]).content == "hi"
    assert keys == ["Bearer key-1", "Bearer key-2"] and c.api_key == "key-2"


def test_without_a_fallback_the_daily_quota_still_fails(tmp_path):
    import pytest

    c = client(
        lambda r: httpx.Response(429, headers={"retry-after": "999"}, text=DAILY),
        tmp_path,
        fallback="",
    )
    with pytest.raises(Exception, match="429|rate limited"):
        c.complete([{"role": "user", "content": "q"}])


def test_a_per_minute_429_does_not_switch_keys(tmp_path):
    keys = []

    def handler(r):
        keys.append(r.headers["authorization"])
        return (
            httpx.Response(429, headers={"retry-after": "0.5"}, text="{}")
            if len(keys) == 1
            else ok()
        )

    c = client(handler, tmp_path)
    c.sleep = lambda s: None
    c.complete([{"role": "user", "content": json.dumps("q")}])
    assert keys == ["Bearer key-1", "Bearer key-1"]
