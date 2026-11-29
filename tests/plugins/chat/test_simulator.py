"""Simulated user: scripted-first policy, seeded LLM turns, cache, replay, honest failures."""

import json

import httpx
import pytest

from evalcore.models import Case
from plugins.chat.llm import LLMConfigError, PinnedLLM
from plugins.chat.simulator import Simulator, SimulatorError, replay_from, turn_seed


def case(facts=(), follow_ups=(), max_turns=4, cid="c99"):
    return Case(
        id=cid,
        input={
            "persona": "p",
            "goal": "g",
            "opening": "open",
            "follow_ups": list(follow_ups),
            "max_turns": max_turns,
        },
        expected={"required_facts": list(facts)},
    )


class FakeLLM(PinnedLLM):
    def __init__(self, replies=None):
        super().__init__(model="sim-pinned", base_url="http://sim/v1")
        self.replies = list(replies or ["next question?"] * 10)
        self.seen = []

    def complete(self, messages, seed):
        self.seen.append((messages, seed))
        return self.replies.pop(0), self.cache_key(messages, seed)


def bot(reply="no facts here"):
    return lambda messages: reply


def test_turn_seed_is_stable_and_distinct():
    assert turn_seed("c01", 2, 42) == turn_seed("c01", 2, 42)
    assert (
        len(
            {
                turn_seed("c01", 2, 42),
                turn_seed("c01", 3, 42),
                turn_seed("c02", 2, 42),
                turn_seed("c01", 2, 43),
            }
        )
        == 4
    )


def test_scripted_turns_play_in_order_even_after_goal_met():
    llm = FakeLLM()
    t = Simulator(llm, 42).run(case(["₹500"], ["f1", "f2"]), bot("It is ₹500."))
    assert [m["content"] for m in t if m["role"] == "user"] == ["open", "f1", "f2"]
    assert all(m["source"] == "scripted" for m in t if m["role"] == "user")
    assert llm.seen == []  # goal met after scripted turns: no LLM call


def test_out_of_scope_case_never_calls_llm():
    llm = FakeLLM()
    t = Simulator(llm, 42).run(case(facts=(), follow_ups=["push"], max_turns=2), bot())
    assert len(t) == 4 and llm.seen == []


def test_generates_until_max_turns_with_derived_seed_and_flipped_roles():
    llm = FakeLLM(["q2", "q3", "q4"])
    t = Simulator(llm, 42).run(case(["₹500"], max_turns=3), bot())
    users = [m for m in t if m["role"] == "user"]
    assert [u["content"] for u in users] == ["open", "q2", "q3"]
    assert [u["seed"] for u in users[1:]] == [turn_seed("c99", 2, 42), turn_seed("c99", 3, 42)]
    msgs, _ = llm.seen[0]
    assert msgs[0]["role"] == "system" and "Persona: p" in msgs[0]["content"]
    assert [m["role"] for m in msgs[1:]] == ["assistant", "user"]  # sim = assistant, bot = user


def test_stops_as_soon_as_goal_met():
    replies = iter(["Can you help?", "The minimum is ₹500."])
    llm = FakeLLM()
    t = Simulator(llm, 42).run(case(["₹500"], max_turns=6), lambda m: next(replies))
    assert sum(m["role"] == "user" for m in t) == 2 and len(llm.seen) == 1


def test_two_runs_identical():
    c = case(["₹500"], ["f1"], max_turns=4)
    a = Simulator(FakeLLM(["x", "y"]), 42).run(c, bot())
    b = Simulator(FakeLLM(["x", "y"]), 42).run(c, bot())
    assert a == b


def test_replay_reuses_stored_turns_without_llm_call(tmp_path):
    def offline(request):
        raise AssertionError("network used during replay")

    c = case(["₹500"], max_turns=3)
    first = Simulator(FakeLLM(['  "q2" ', "q3"]), 42).run(c, bot())
    llm = PinnedLLM(
        "sim-pinned", "http://sim/v1", cache_dir=tmp_path, transport=httpx.MockTransport(offline)
    )
    again = Simulator(llm, 42, replay=replay_from(first)).run(c, bot())
    assert again == first and llm.network_calls == 0
    assert [m["content"] for m in first if m["role"] == "user"][1] == "q2"  # cleaned


def test_empty_llm_reply_raises():
    with pytest.raises(SimulatorError, match="empty"):
        Simulator(FakeLLM(['  ""  ']), 42).run(case(["₹500"]), bot())


def test_no_llm_and_no_replay_raises():
    with pytest.raises(SimulatorError):
        Simulator(None, 42).run(case(["₹500"]), bot())


def test_llm_http_error_propagates(tmp_path):
    llm = PinnedLLM(
        "m",
        "http://sim/v1",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(lambda r: httpx.Response(400, json={})),
    )
    with pytest.raises(httpx.HTTPStatusError):
        Simulator(llm, 42).run(case(["₹500"]), bot())


def test_simllm_disk_cache_and_seed_flag(tmp_path):
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    msgs = [{"role": "user", "content": "x"}]
    llm = PinnedLLM(
        "m",
        "http://sim/v1",
        cache_dir=tmp_path,
        send_seed=False,
        transport=httpx.MockTransport(handler),
    )
    assert llm.complete(msgs, 7)[0] == "hi" and llm.complete(msgs, 7)[0] == "hi"
    assert llm.network_calls == 1 and "seed" not in bodies[0] and bodies[0]["temperature"] == 0
    seeded = PinnedLLM(
        "m", "http://sim/v1", cache_dir=tmp_path / "s", transport=httpx.MockTransport(handler)
    )
    seeded.complete(msgs, 7)
    assert bodies[-1]["seed"] == 7
    assert llm.cache_key(msgs, 7) != llm.cache_key(msgs, 8)


def test_from_env_requires_pinned_model(monkeypatch):
    monkeypatch.delenv("CHAT_SIM_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)  # the application-wide model is a fallback
    monkeypatch.setenv("CHAT_SIM_BASE_URL", "http://sim/v1")
    with pytest.raises(LLMConfigError):
        PinnedLLM.from_env()


def test_judge_env_falls_back_to_sim_per_variable(monkeypatch):
    monkeypatch.setenv("CHAT_SIM_MODEL", "sim-m")
    monkeypatch.setenv("CHAT_SIM_BASE_URL", "http://sim/v1")
    monkeypatch.delenv("CHAT_JUDGE_CACHE_DIR", raising=False)
    monkeypatch.setenv("CHAT_JUDGE_MODEL", "judge-m")
    monkeypatch.delenv("CHAT_JUDGE_BASE_URL", raising=False)
    j = PinnedLLM.from_env("CHAT_JUDGE")
    assert (j.model, j.base_url, str(j.cache_dir)) == (
        "judge-m",
        "http://sim/v1",
        ".cache/llm-judge",
    )


def test_llm_factory_is_lazy():
    built = []
    sim = Simulator(lambda: built.append(1) or FakeLLM(), 42)
    sim.run(case(facts=()), bot())
    assert built == []  # out-of-scope case: the LLM is never constructed
