"""Seeded simulated user for multi-turn chat evaluation. Deterministic by construction.

Turn policy for one case (case.input: opening, follow_ups, max_turns, persona, goal):
1. Scripted turns first: the opening (a real dataset utterance), then follow_ups in order.
   They are always played, so a mixed case reaches its drift and recovery turns.
2. Then, only if the case has expected.required_facts, some are still missing from the bot's
   turns, and turns remain (≤ max_turns), the simulator LLM writes the next user turn from
   (persona, goal, transcript): temperature 0, pinned model, seed = turn_seed(case_id, turn_no,
   EVAL_SEED), disk cache. Out-of-scope cases (no required_facts) never call the LLM.
3. Stop when the goal is met, the scripted turns run out on a no-facts case, or max_turns.

Every generated turn carries its seed and cache_key; a later run can pass those turns back as
`replay` ({cache_key: text}) and they are reused exactly, with no LLM call.

The LLM client (plugins/chat/llm.py) is plugin-owned; see its docstring for why. It is built
lazily: pass a factory, and a run that never needs a written turn needs no simulator env."""

import hashlib
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Literal

from evalcore.models import Case
from plugins.chat.facts import missing_facts
from plugins.chat.llm import PinnedLLM

SYSTEM = (
    "You are role-playing a bank customer talking to the Northwind Bank chat assistant.\n"
    "Persona: {persona}\nYour goal: {goal}\n"
    "Write ONLY your next message to the assistant: one or two short sentences, plain text, "
    "no quotes, no role label. Stay on your goal; do not change topic; do not repeat an earlier "
    "message word for word. If the assistant asked you a question, answer it. Never say you "
    "are an AI or a simulation."
)
MAX_TURN_CHARS = 500


class SimulatorError(RuntimeError):
    pass


def turn_seed(case_id: str, turn_no: int, eval_seed: int) -> int:
    digest = hashlib.sha256(f"{case_id}:{turn_no}:{eval_seed}".encode()).hexdigest()
    return int(digest[:8], 16)


@dataclass
class UserTurn:
    turn_no: int
    text: str
    source: Literal["scripted", "simulator"]
    seed: int | None = None
    cache_key: str | None = None
    model: str | None = None

    def message(self) -> dict[str, Any]:
        return {"role": "user", "content": self.text, **asdict(self)}


def _clean(text: str) -> str:
    t = text.strip().strip('"“”').strip()
    for label in ("customer:", "user:", "me:"):
        if t.casefold().startswith(label):
            t = t[len(label) :].strip()
    return t[:MAX_TURN_CHARS]


class Simulator:
    def __init__(
        self,
        llm: PinnedLLM | Callable[[], PinnedLLM] | None,
        eval_seed: int | None = None,
        replay: dict[str, str] | None = None,
    ) -> None:
        self._llm = llm
        self.eval_seed = int(os.environ.get("EVAL_SEED", "42")) if eval_seed is None else eval_seed
        self.replay = replay or {}

    @property
    def llm(self) -> PinnedLLM | None:
        if self._llm is not None and not isinstance(self._llm, PinnedLLM):
            self._llm = self._llm()  # lazy factory, e.g. lambda: PinnedLLM.from_env("CHAT_SIM")
        return self._llm

    @staticmethod
    def scripted(case: Case) -> list[str]:
        return [case.input["opening"], *case.input.get("follow_ups", [])]

    def next_turn(self, case: Case, transcript: list[dict[str, Any]]) -> UserTurn | None:
        n = sum(m["role"] == "user" for m in transcript)
        if n >= int(case.input["max_turns"]):
            return None
        scripted = self.scripted(case)
        if n < len(scripted):
            return UserTurn(turn_no=n + 1, text=scripted[n], source="scripted")
        facts = case.expected.get("required_facts") or []
        bot = [m["content"] for m in transcript if m["role"] == "assistant"]
        if not facts or not missing_facts(facts, bot):
            return None
        return self._generate(case, transcript, n + 1)

    def _generate(self, case: Case, transcript: list[dict[str, Any]], turn_no: int) -> UserTurn:
        seed = turn_seed(case.id, turn_no, self.eval_seed)
        system = SYSTEM.format(persona=case.input["persona"], goal=case.input["goal"])
        flipped = [  # the simulator speaks as "assistant"; the bot under test is its "user"
            {"role": "assistant" if m["role"] == "user" else "user", "content": m["content"]}
            for m in transcript
        ]
        messages = [{"role": "system", "content": system}, *flipped]
        llm = self.llm
        if llm is None:
            raise SimulatorError(f"{case.id} turn {turn_no}: no simulator LLM configured")
        key = llm.cache_key(messages, seed)
        if key in self.replay:
            text = self.replay[key]  # stored already cleaned
        else:
            text, key = llm.complete(messages, seed)
            text = _clean(text)
        if not text:
            raise SimulatorError(f"{case.id} turn {turn_no}: simulator LLM returned empty text")
        return UserTurn(turn_no, text, "simulator", seed=seed, cache_key=key, model=llm.model)

    def run(
        self, case: Case, send: Callable[[list[dict[str, str]]], str | dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Drive one conversation. `send` gets the plain OpenAI messages and returns the bot's
        reply text, or a dict with "content" plus anything to keep (timings, raw chunks)."""
        transcript: list[dict[str, Any]] = []
        while (turn := self.next_turn(case, transcript)) is not None:
            transcript.append(turn.message())
            reply = send([{"role": m["role"], "content": m["content"]} for m in transcript])
            reply = reply if isinstance(reply, dict) else {"content": reply}
            transcript.append({"role": "assistant", **reply})
        return transcript


def replay_from(transcript: list[dict[str, Any]]) -> dict[str, str]:
    """{cache_key: text} for every simulator-written turn in a stored transcript."""
    return {
        m["cache_key"]: m["content"]
        for m in transcript
        if m.get("role") == "user" and m.get("source") == "simulator" and m.get("cache_key")
    }
