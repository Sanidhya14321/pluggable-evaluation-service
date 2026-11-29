"""Session store: everything the assistant remembers about one conversation.

state = {turns:[{role, content, route, trace_id}], summary, summarised_upto,
         slots:{field: value}, pending:{tool, stage}|None,
         tool_results:[{trace_id, tool, turn, inputs, outputs}], last:{tool, question}|None}

Two ways to address a session, one store:
- X-Session-Id: an explicit id (playground, real clients).
- no header (e.g. the chat plugin, which keeps no state): the session is addressed by the
  conversation itself. After each turn the state is saved under conv_id(history + reply); the
  next request, whose history ends with that reply, finds it. Same history → same state, so
  reruns are deterministic and two conversations never share a session.
TTL: 24 h since the last update; an expired session is deleted on read."""

import copy
import hashlib
import json
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import Column, Float, MetaData, String, Table, Text, delete, insert, select, update

from assistant.trace import create_tables

TTL_S = 24 * 3600
META = MetaData()
SESSIONS = Table(
    "assistant_sessions",
    META,
    Column("id", String(80), primary_key=True),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
    Column("state", Text, nullable=False),
)


def new_state() -> dict[str, Any]:
    return {
        "turns": [],
        "summary": "",
        "summarised_upto": 0,
        "slots": {},
        "pending": None,
        "tool_results": [],
        "last": None,
    }


def conv_id(messages: list[dict]) -> str:
    """Id of the session whose turns are exactly `messages` (role + stripped content)."""
    canon = [[m["role"], str(m.get("content") or "").strip()] for m in messages]
    blob = json.dumps(canon, ensure_ascii=False, separators=(",", ":"))
    return "conv-" + hashlib.sha256(blob.encode()).hexdigest()[:32]


class SessionStore:
    def __init__(self, engine, clock: Callable[[], float] = time.time):
        self.engine, self.clock = engine, clock
        create_tables(engine, META)

    def load(self, sid: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(select(SESSIONS).where(SESSIONS.c.id == sid)).first()
        if row is None:
            return None
        if self.clock() - row.updated_at > TTL_S:
            self.delete(sid)
            return None
        return {**json.loads(row.state), "created_at": row.created_at, "updated_at": row.updated_at}

    def save(self, sid: str, state: dict) -> None:
        now = self.clock()
        body = {k: v for k, v in state.items() if k not in ("created_at", "updated_at")}
        blob = json.dumps(body, ensure_ascii=False, default=str)
        with self.engine.begin() as c:
            hit = c.execute(select(SESSIONS.c.id).where(SESSIONS.c.id == sid)).first()
            if hit:
                c.execute(
                    update(SESSIONS).where(SESSIONS.c.id == sid).values(updated_at=now, state=blob)
                )
            else:
                c.execute(
                    insert(SESSIONS).values(id=sid, created_at=now, updated_at=now, state=blob)
                )

    def delete(self, sid: str) -> bool:
        with self.engine.begin() as c:
            return c.execute(delete(SESSIONS).where(SESSIONS.c.id == sid)).rowcount > 0

    def resolve(self, messages: list[dict], header_id: str | None) -> tuple[str | None, dict]:
        """(explicit id or None, state to continue from) for this request."""
        if header_id:
            return header_id, self.load(header_id) or new_state()
        history = messages[:-1]
        found = self.load(conv_id(history)) if history else None
        return None, copy.deepcopy(found) if found else new_state()
