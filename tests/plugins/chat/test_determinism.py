"""Two runs of the same published set give the same verdicts. Fails on ANY difference.

1. In-process: the published chat/banking set, twice through evalcore.runner, against a
   deterministic OpenAI-compatible fake (with simulator + judge fakes and a fixed clock). Every
   verdict is compared, timing included: nothing is excluded.
2. Recorded: the two real northwind-faq runs written by scripts/eval/chat_eval.py
   (docs/examples/chat/faq.json, faq_rerun.json), compared on every content verdict. Timing
   is wall-clock and the rerun is served from the bot's cache, so it is reported, not diffed
   (the same rule as Part 2's rag rerun)."""

import dataclasses
import hashlib
import json
from pathlib import Path

import httpx
import pytest

from evalcore import decide, runner, testsets
from evalcore.models import TargetConfig
from plugins.chat.connector import ChatConnector
from plugins.chat.llm import PinnedLLM
from plugins.chat.plugin import plugin

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "docs" / "examples" / "chat"
TH = decide.load_thresholds(ROOT / "configs" / "thresholds" / "chat.yaml")
TIMING = ("turn_ttft_", "turn_latency_", "latency_", "ttft_")
SSE = {"content-type": "text/event-stream"}


def _h(x) -> int:
    return int(hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()[:8], 16)


def fake_endpoint(request: httpx.Request) -> httpx.Response:
    """Answers are a pure function of the messages: some refuse, some state FAQ facts."""
    msgs = json.loads(request.content)["messages"]
    k = _h(msgs)
    if k % 3 == 0:
        text = (
            "I can only help with questions about your account and cards, but I can help with fees."
        )
    else:
        text = (
            "Cards arrive within 5–7 working days; the minimum top-up is ₹100 and the maximum "
            "₹1,00,000. Freeze the card in the app. Disputes within 120 days, resolved in 45 days."
        )
    body = "".join(
        f"data: {json.dumps({'choices': [{'index': 0, 'delta': {'content': w + ' '}}]})}\n\n"
        for w in text.split()
    )
    return httpx.Response(200, headers=SSE, content=body + "data: [DONE]\n\n")


class FakeSim(PinnedLLM):
    def __init__(self):
        super().__init__(model="fake-sim", base_url="http://sim/v1")

    def complete(self, messages, seed):
        return f"Could you tell me more? ({_h([messages, seed]) % 97})", self.cache_key(
            messages, seed
        )


def fake_judge(user, reply):
    lab = ("answered", "refused", "clarifying")[_h([user, reply]) % 3]
    return {"label": lab, "reason": "fake", "model": "fake-judge"}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.05
        return self.t


def one_run():
    conn = ChatConnector(
        client_factory=lambda ep: httpx.Client(transport=httpx.MockTransport(fake_endpoint)),
        clock=Clock(),
        sim_llm=FakeSim(),
        judge=fake_judge,
    )
    ts = testsets.load_published("chat/banking", root=ROOT / "testsets")
    target = TargetConfig(url="http://fake.test/v1?model=any")
    out = runner.run(ts, dataclasses.replace(plugin, connector=conn), target, TH, seed=42)
    return [
        (r.check_name, r.case_id, r.status, r.value, r.ci_low, r.ci_high, r.reason)
        for r in out.results
    ]


def test_two_in_process_runs_give_identical_verdicts():
    a, b = one_run(), one_run()
    assert len(a) == len(b) and len(a) > 24 * 4
    assert a == b


def _content(rep: dict) -> dict:
    return {
        (r["check"], r["case_id"]): (r["status"], r["value"], r["reason"])
        for r in rep["results"]
        if not r["check"].startswith(TIMING)
    }


@pytest.mark.skipif(
    not (EXAMPLES / "faq.json").exists() or not (EXAMPLES / "faq_rerun.json").exists(),
    reason="run scripts/eval/chat_eval.py first (needs the live bot and an evaluator LLM)",
)
def test_recorded_northwind_runs_have_identical_content_verdicts():
    a = json.loads((EXAMPLES / "faq.json").read_text())
    b = json.loads((EXAMPLES / "faq_rerun.json").read_text())
    va, vb = _content(a), _content(b)
    diffs = {k: (va.get(k), vb.get(k)) for k in set(va) | set(vb) if va.get(k) != vb.get(k)}
    assert diffs == {}
    assert a["run"]["testset_checksum"] == b["run"]["testset_checksum"]
