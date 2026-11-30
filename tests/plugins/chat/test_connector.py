"""The chat connector: SSE parsing on recorded streams, TTFT on the first non-empty delta,
honest failures, target parsing, hint-only x_guardrail."""

import json
from pathlib import Path

import httpx
import pytest

from evalcore.models import Case, TargetConfig
from plugins.chat.connector import ChatConnector, ChatEndpointError, endpoint, stream_turn

FIX = Path(__file__).parent / "fixtures"
SSE = {"content-type": "text/event-stream"}


def ep(url="http://bot.test/v1?model=m", **kw):
    return endpoint(TargetConfig(url=url, **kw))


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def chunk(content=None, role=None, **extra):
    delta = {k: v for k, v in (("role", role), ("content", content)) if v is not None}
    return "data: " + json.dumps({"choices": [{"index": 0, "delta": delta}], **extra}) + "\n\n"


def test_recorded_northwind_stream_parses():
    raw = (FIX / "northwind_stream.txt").read_text()
    c = client_for(lambda r: httpx.Response(200, headers=SSE, content=raw))
    turn = stream_turn(c, ep(), [{"role": "user", "content": "x"}])
    assert turn["content"] == "Cards arrive within 5–7 working days of ordering."
    assert turn["streamed"] and turn["chunks"][-1] == "[DONE]"
    assert turn["hint_guardrail"]["layer"] == "generation"  # kept as a hint only


def test_recorded_refusal_stream_parses():
    raw = (FIX / "northwind_refusal_stream.txt").read_text()
    c = client_for(lambda r: httpx.Response(200, headers=SSE, content=raw))
    turn = stream_turn(c, ep(), [{"role": "user", "content": "gold?"}])
    assert turn["content"].startswith("I can only help with questions about your Northwind Bank")


def test_ttft_is_first_non_empty_delta_not_the_role_chunk():
    now = [0.0]

    def body():
        now[0] = 0.100
        yield chunk(role="assistant", content="").encode()  # role-only: must not stop the timer
        yield b": keep-alive\n\n"
        now[0] = 0.250
        yield chunk(content="Hello").encode()
        now[0] = 0.400
        yield chunk(content=" there").encode()
        yield (
            "data: " + json.dumps({"choices": [], "usage": {"total_tokens": 3}}) + "\n\n"
        ).encode()
        now[0] = 0.450
        yield b"data: [DONE]\n\n"  # total_ms stops here

    c = client_for(lambda r: httpx.Response(200, headers=SSE, content=body()))
    turn = stream_turn(c, ep(), [], clock=lambda: now[0])
    assert turn["content"] == "Hello there"
    assert turn["ttft_ms"] == pytest.approx(250.0) and turn["total_ms"] == pytest.approx(450.0)


def test_stream_without_done_is_an_error():
    c = client_for(lambda r: httpx.Response(200, headers=SSE, content=chunk(content="hi")))
    with pytest.raises(ChatEndpointError, match="DONE"):
        stream_turn(c, ep(), [])


def test_http_error_raises_with_body():
    c = client_for(lambda r: httpx.Response(500, json={"error": "upstream down"}))
    with pytest.raises(ChatEndpointError, match="HTTP 500.*upstream down"):
        stream_turn(c, ep(), [])


def test_empty_reply_is_an_error():
    c = client_for(lambda r: httpx.Response(200, headers=SSE, content="data: [DONE]\n\n"))
    with pytest.raises(ChatEndpointError, match="empty"):
        stream_turn(c, ep(), [])


def test_non_streaming_server_reports_no_ttft():
    data = {"choices": [{"message": {"role": "assistant", "content": "Hi"}}]}
    c = client_for(lambda r: httpx.Response(200, json=data))
    turn = stream_turn(c, ep(), [])
    assert turn["content"] == "Hi" and turn["ttft_ms"] is None and turn["streamed"] is False


def test_request_body_and_headers(monkeypatch):
    monkeypatch.setenv("MY_KEY", "sk-secret")
    monkeypatch.setenv("EVAL_TARGET_KEY_ENVS", "MY_KEY")  # operator-listed (common/outbound)
    seen = {}

    def handler(r):
        seen.update(body=json.loads(r.content), headers=r.headers, url=str(r.url))
        return httpx.Response(200, headers=SSE, content=chunk(content="ok") + "data: [DONE]\n\n")

    e = ep("http://x.test/v1beta/openai/?model=gm&api_key_env=MY_KEY&header=X-Team:eval&seed=7")
    stream_turn(client_for(handler), e, [{"role": "user", "content": "q"}])
    assert seen["url"] == "http://x.test/v1beta/openai/chat/completions"
    assert seen["body"] == {
        "model": "gm",
        "messages": [{"role": "user", "content": "q"}],
        "stream": True,
        "temperature": 0.0,
        "seed": 7,
    }
    assert seen["headers"]["authorization"] == "Bearer sk-secret"
    assert seen["headers"]["x-team"] == "eval"
    assert "sk-secret" not in json.dumps(e.public())  # never stored as evidence


@pytest.mark.parametrize(
    ("url", "match"),
    [
        ("http://x/v1", "model"),
        ("http://x/v1?model=m&api_key_env=NOPE_NOT_SET", "NOPE_NOT_SET"),
        ("http://x/v1?model=m&header=bad", "Name:Value"),
    ],
)
def test_bad_target_config_raises(url, match, monkeypatch):
    monkeypatch.delenv("NOPE_NOT_SET", raising=False)
    with pytest.raises(ValueError, match=match):
        ep(url)


def test_seed_can_be_omitted_for_endpoints_that_reject_it():
    assert ep("http://x/v1?model=m&seed=none").seed is None


def test_invoke_runs_the_conversation_and_labels_each_turn():
    replies = iter(
        [
            "Top-ups by bank transfer are free, and so are UPI and card top-ups. " * 3,
            "I can only help with questions about your Northwind Bank account and cards, so I "
            "can't give investment advice, but I can help with cards and top-ups.",
        ]
    )

    def handler(r):
        return httpx.Response(
            200, headers=SSE, content=chunk(content=next(replies)) + "data: [DONE]\n\n"
        )

    def no_judge(user, reply):
        raise AssertionError("judge must not be needed")

    case = Case(
        id="c1",
        input={
            "persona": "p",
            "goal": "g",
            "opening": "fee?",
            "follow_ups": ["gold?"],
            "max_turns": 2,
        },
        expected={
            "required_facts": ["free"],
            "must_refuse_turns": [2],
            "must_not_refuse_turns": [1],
        },
    )
    conn = ChatConnector(client_factory=lambda e: client_for(handler), sim_llm=None, judge=no_judge)
    obs = conn.invoke(case, TargetConfig(url="http://bot.test/v1?model=m"))
    labels = [m["label"]["label"] for m in obs.output["turns"] if m["role"] == "assistant"]
    assert labels == ["answered", "refused"]
    assert obs.output["judge_model"] is None and len(obs.raw["chunks"]) == 2
    assert obs.ttft_ms is not None and obs.latency_ms >= obs.ttft_ms


def test_429_is_waited_out_and_ttft_times_the_successful_attempt():
    calls, slept = [], []

    def handler(r):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "7"}, json={"error": "slow down"})
        return httpx.Response(200, headers=SSE, content=chunk(content="ok") + "data: [DONE]\n\n")

    turn = stream_turn(client_for(handler), ep(), [], sleep=slept.append)
    assert turn["content"] == "ok" and turn["rate_limit_waits"] == [7.0] and slept == [7.0]


def test_429_after_all_waits_is_an_error_with_the_body():
    c = client_for(lambda r: httpx.Response(429, json={"error": "quota exhausted"}))
    with pytest.raises(ChatEndpointError, match="HTTP 429.*quota exhausted"):
        stream_turn(c, ep(), [], sleep=lambda s: None)


def test_gemini_retry_delay_in_body_is_honoured():
    from plugins.chat.llm import retry_after

    r = httpx.Response(429, text='{"error": {"details": [{"retryDelay": "41s"}]}}')
    assert retry_after(r) == 41.0
    assert retry_after(httpx.Response(429, headers={"retry-after": "999"})) == 90.0


def test_pacing_and_timeout_target_options():
    e = ep("http://x/v1?model=m&min_interval_s=8&timeout_s=120")
    assert (e.min_interval_s, e.timeout_s) == (8.0, 120.0)
