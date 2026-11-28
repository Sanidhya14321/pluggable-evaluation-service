"""Persistence: SQLModel tables for published test sets, runs and results.

SQLite locally; Postgres when DATABASE_URL points at one (postgres:// URLs are normalised)."""

import json
import os
from datetime import datetime

from sqlalchemy import Engine, UniqueConstraint
from sqlmodel import Field, Session, SQLModel, create_engine, select

from evalcore.models import TestSet

DEFAULT_URL = "sqlite:///evalcore.db"


class TestSetRecord(SQLModel, table=True):
    """Mirror of a published v<N>.json (the file stays the source of truth)."""

    __tablename__ = "testset"
    __table_args__ = (UniqueConstraint("name", "version"),)
    __test__ = False

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    version: int
    plugin: str
    checksum: str
    published_at: str | None = None
    body_json: str  # the full published TestSet as JSON


class Run(SQLModel, table=True):
    id: str = Field(primary_key=True)
    plugin: str
    plugin_version: str
    testset_name: str
    testset_version: int
    testset_checksum: str
    target_url: str
    target_version: str | None = None
    config_hash: str
    seed: int
    llm_model: str | None = None  # set when the run used the pinned LLM
    started_at: datetime
    finished_at: datetime | None = None
    certified: bool | None = None
    decision_json: str | None = None  # the decision as made at run time
    metrics_json: str | None = None  # automatic run metrics (p50/p95 latency, ttft)


class Result(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(foreign_key="run.id", index=True)
    check_name: str
    level: str  # case | run
    case_id: str | None = None
    status: str  # pass | fail | na | error
    reason: str
    evidence: str
    value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    low_confidence: bool = False
    raw_json: str | None = None  # the full Observation this verdict was made from (case level)


def normalize_url(url: str) -> str:
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def get_engine(url: str | None = None) -> Engine:
    """Engine for DATABASE_URL (default local SQLite); creates tables if missing."""
    url = normalize_url(url or os.environ.get("DATABASE_URL", DEFAULT_URL))
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    engine = create_engine(url, **kwargs)
    SQLModel.metadata.create_all(engine)
    return engine


class ChecksumConflict(RuntimeError):
    pass


def save_testset(engine: Engine, ts: TestSet) -> TestSetRecord:
    """Insert a published set once. Re-saving the same version is a no-op; a different
    checksum under an existing name@version is refused (published sets are immutable)."""
    if ts.status != "published" or ts.version is None or not ts.checksum:
        raise ValueError("only published test sets are stored")
    with Session(engine, expire_on_commit=False) as s:
        stmt = select(TestSetRecord).where(
            TestSetRecord.name == ts.name, TestSetRecord.version == ts.version
        )
        existing = s.exec(stmt).first()
        if existing:
            if existing.checksum != ts.checksum:
                raise ChecksumConflict(
                    f"{ts.name}@v{ts.version} already stored with checksum "
                    f"{existing.checksum[:12]}…, refusing {ts.checksum[:12]}…"
                )
            return existing
        rec = TestSetRecord(
            name=ts.name,
            version=ts.version,
            plugin=ts.plugin,
            checksum=ts.checksum,
            published_at=ts.published_at,
            body_json=ts.model_dump_json(),
        )
        s.add(rec)
        s.commit()
        return rec


def load_testset(engine: Engine, name: str, version: int) -> TestSet | None:
    with Session(engine) as s:
        stmt = select(TestSetRecord).where(
            TestSetRecord.name == name, TestSetRecord.version == version
        )
        rec = s.exec(stmt).first()
        return TestSet.model_validate(json.loads(rec.body_json)) if rec else None


def list_testsets(engine: Engine) -> list[TestSetRecord]:
    with Session(engine) as s:
        stmt = select(TestSetRecord).order_by(TestSetRecord.name, TestSetRecord.version)
        return list(s.exec(stmt))
