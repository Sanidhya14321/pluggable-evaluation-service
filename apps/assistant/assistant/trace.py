"""Trace store: one row per assistant turn (route, every tool call with inputs, outputs,
latency and error, the composer decision, the guard). SQLite locally; DATABASE_URL (Postgres)
in production. A reviewer fetches GET /traces/{id} to see why the assistant said something."""

import json
import os
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Column, MetaData, String, Table, Text, create_engine, insert, select, text
from sqlalchemy.pool import StaticPool

META = MetaData()
TRACES = Table(
    "assistant_traces",
    META,
    Column("id", String(32), primary_key=True),
    Column("created_at", String(40), nullable=False),
    Column("session_id", String(128)),
    Column("body", Text, nullable=False),
)


def _url(url: str) -> str:
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def make_engine(url: str):
    url = _url(url)
    kw: dict = {}
    if url.startswith("sqlite"):  # FastAPI runs sync handlers in a threadpool
        kw["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):  # one shared in-memory database
            kw["poolclass"] = StaticPool
    engine = create_engine(url, pool_pre_ping=True, **kw)
    if os.getenv("TARGET_PRODUCTION") == "1":
        engine = engine.execution_options(schema_translate_map={None: "assistant"})
    return engine


def create_tables(engine, metadata):
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(420002)"))
        metadata.create_all(conn)


class TraceStore:
    def __init__(self, url: str | None = None, engine=None):
        self.engine = engine if engine is not None else make_engine(url or "sqlite://")
        create_tables(self.engine, META)

    def save(self, body: dict[str, Any], session_id: str | None) -> str:
        tid = uuid.uuid4().hex
        row = {
            "id": tid,
            "created_at": datetime.now(UTC).isoformat(),
            "session_id": session_id,
            "body": json.dumps({**body, "trace_id": tid}, ensure_ascii=False, default=str),
        }
        with self.engine.begin() as c:
            c.execute(insert(TRACES).values(**row))
        return tid

    def get(self, tid: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(select(TRACES).where(TRACES.c.id == tid)).first()
        if row is None:
            return None
        return {**json.loads(row.body), "created_at": row.created_at, "session_id": row.session_id}
