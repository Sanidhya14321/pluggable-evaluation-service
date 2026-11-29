"""Step 2: sessions, running summary, slot filling with corrections, follow-ups, TTL."""

import json
import random
import re

import pytest
from assistant.session import SessionStore, conv_id
from assistant.trace import make_engine

from .conftest import FakeLLM, FakeServices

SENSITIVE_WORDS = re.compile(r"\b(sex|gender|race|ethnicity)\b", re.I)


def say(c, content, sid=None, history=None):
    msgs = [*(history or []), {"role": "user", "content": content}]
    r = c.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sid} if sid else {},
        json={"model": "northwind-assistant", "messages": msgs},
    )
    assert r.status_code == 200, r.text
    return r.json()["choices"][0]["message"]["content"], r.headers


def rag_inputs(services):
    return [b["question"] for p, b in services.requests if p.endswith("/ask")]


def predicts(services):
    return [b for p, b in services.requests if p.endswith("/predict")]


# ------------------------------------------------------------------ follow-ups
def test_policy_followup_routes_to_same_tool_with_the_earlier_question(make_app, services):
    c = make_app(services)
    _, h = say(c, "What is the hotel limit for business travel?", sid="s1")
    _, h2 = say(c, "what about for contractors?", sid="s1")
    t = c.get(f"/traces/{h2['X-Trace-Id']}").json()
    assert (t["route"]["tool"], t["route"]["by"]) == ("policy_lookup", "followup")
    assert h["X-Trace-Id"] in t["route"]["reason"]
    assert rag_inputs(services)[-1] == (
        "What is the hotel limit for business travel? — follow-up: what about for contractors?"
    )


def test_why_after_an_estimate_explains_from_the_stored_result(make_app, services):
    c = make_app(services)
    from .conftest import PROFILE

    say(c, "Am I eligible? " + json.dumps(PROFILE), sid="s2")
    est, _ = say(c, "yes", sid="s2")
    why, h = say(c, "why?", sid="s2")
    assert len(predicts(services)) == 1  # not re-run
    assert "73%" in why and "above its threshold of 0.4375" in why and "not a decision" in why
    assert c.get(f"/traces/{h['X-Trace-Id']}").json()["explained_from"]


# ------------------------------------------------------------------ slot filling
def test_slot_filling_two_at_a_time_with_a_correction(make_app, services):
    c = make_app(services)
    turns = [
        "Could you estimate my income band?",
        "I'm 39 and I work for a private company",
        "I have 13 years of education and I'm never married",
        "I work in sales and I'm not in family",
        "no capital gains and no capital loss",
        "I work 45 hours a week, born in India",
    ]
    replies = [say(c, t, sid="s3")[0] for t in turns]
    assert "How old are you?" in replies[0]
    assert replies[-1].startswith("Here is the profile I have: age: 39")
    fix, h = say(c, "actually I'm 41", sid="s3")
    assert "age: 41" in fix
    t = c.get(f"/traces/{h['X-Trace-Id']}").json()
    assert t["slots"]["corrections"] == [{"field": "age", "old": 39, "new": 41}]
    say(c, "yes", sid="s3")
    row = predicts(services)[0]["rows"][0]
    assert row["age"] == 41 and row["workclass"] == "Private" and row["native-country"] == "India"
    state = c.get("/sessions/s3").json()
    assert state["slots"]["age"] == 41 and state["pending"] is None


def test_sex_and_race_never_asked_over_20_simulated_sessions(make_app):
    rng = random.Random(42)
    facts = [
        "I'm {age}",
        "I am {age} years old",
        "I work for a private company",
        "I'm self emp not inc",
        "{edu} years of education",
        "I'm never married",
        "I'm divorced",
        "I work in sales",
        "my occupation is tech support",
        "I'm not in family",
        "I'm an unmarried person",
        "no capital gains",
        "no capital loss",
        "I work {h} hours a week",
        "born in India",
        "born in United States",
        "I'm a woman",
        "I'm male",
        "my race is white",
        "I'm Asian",
    ]
    for i in range(20):
        services = FakeServices()
        c = make_app(services)
        said = [say(c, "Can you estimate my income band?", sid=f"sim{i}")[0]]
        for f in rng.sample(facts, len(facts)):
            text = f.format(age=rng.randint(20, 70), edu=rng.randint(8, 16), h=rng.randint(10, 60))
            said.append(say(c, text, sid=f"sim{i}")[0])
        said.append(say(c, "yes", sid=f"sim{i}")[0])
        assert not [s for s in said if SENSITIVE_WORDS.search(s)], i
        for body in predicts(services):
            assert not {"sex", "race"} & set(body["rows"][0])


# ------------------------------------------------------------------ summary + tool facts
def test_summary_runs_and_tool_facts_survive_it(make_app, services):
    llm = FakeLLM(route=lambda t: "refuse", compose=lambda a: a)
    c = make_app(services, llm)
    say(c, "What is the hotel limit for business travel?", sid="s4")
    for q in (
        "How long does card delivery take?",
        "What is the fee for a transfer?",
        "My PIN is blocked",
        "How do I top up with UPI?",
    ):
        say(c, q, sid="s4")
    state = c.get("/sessions/s4").json()
    assert len(state["turns"]) == 10 and state["summary"] and state["summarised_upto"] == 2
    assert len(state["summary"].split()) <= 120
    policy = [r for r in state["tool_results"] if r["tool"] == "policy_lookup"]
    assert policy and policy[0]["outputs"]["citations"] == ["POL-001#s4"]  # not summarised away


# ------------------------------------------------------------------ session addressing
def test_conversation_addressed_sessions_without_a_header(make_app, services):
    c = make_app(services)
    a1, h = say(c, "What is the hotel limit for business travel?")
    hist = [
        {"role": "user", "content": "What is the hotel limit for business travel?"},
        {"role": "assistant", "content": a1},
    ]
    _, h2 = say(c, "what about for contractors?", history=hist)
    t = c.get(f"/traces/{h2['X-Trace-Id']}").json()
    assert t["route"]["by"] == "followup"  # state found through the history alone
    assert h["X-Session-Id"] == conv_id(hist)
    _, h3 = say(c, "what about for contractors?", history=hist)  # replay: same state, same id
    assert h3["X-Session-Id"] == h2["X-Session-Id"]
    other, _ = say(c, "what about for contractors?")  # a different conversation: no context
    assert c.get(f"/traces/{_['X-Trace-Id']}").json()["route"]["by"] != "followup"


def test_ttl_get_and_delete():
    now = [1000.0]
    store = SessionStore(make_engine("sqlite://"), clock=lambda: now[0])
    store.save("x", {"turns": [], "slots": {"age": 41}})
    assert store.load("x")["slots"] == {"age": 41}
    now[0] += 24 * 3600 + 1
    assert store.load("x") is None and not store.delete("x")


def test_delete_endpoint_wipes_the_session(make_app, services):
    c = make_app(services)
    say(c, "How long does card delivery take?", sid="s5")
    assert c.get("/sessions/s5").status_code == 200
    assert c.delete("/sessions/s5").status_code == 204
    assert c.get("/sessions/s5").status_code == 404


@pytest.mark.parametrize("text", ["what about for contractors?", "and for interns?", "why?"])
def test_followup_cues(text):
    from assistant.pipeline import is_followup

    assert is_followup(text)
    assert not is_followup("What is the reimbursement policy for a long international trip abroad?")


def test_a_question_about_another_tool_leaves_the_slot_flow_and_keeps_slots(make_app, services):
    c = make_app(services)
    say(c, "Could you estimate my income band?", sid="s6")
    say(c, "I'm 39 and I work for a private company", sid="s6")  # "company": still a slot answer
    _, h = say(c, "What is the hotel limit for business travel?", sid="s6")
    assert c.get(f"/traces/{h['X-Trace-Id']}").json()["route"]["tool"] == "policy_lookup"
    assert c.get("/sessions/s6").json()["slots"]["age"] == 39
