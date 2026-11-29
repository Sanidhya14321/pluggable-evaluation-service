"""Persistence: SQLModel tables for published test sets, runs and results.

SQLite locally; Postgres when DATABASE_URL points at one (postgres:// URLs are normalised)."""

import json
import os
from datetime import datetime

from sqlalchemy import DDL, Engine, UniqueConstraint, inspect, text
from sqlalchemy.engine import make_url
from sqlmodel import Field, Session, SQLModel, create_engine, select

from common.ssrf import is_prod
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


class Release(SQLModel, table=True):
    """One release certification: a set of component runs and one verdict over them."""

    id: str = Field(primary_key=True)
    name: str
    manifest_hash: str
    created_at: datetime
    certified: bool
    components_json: str  # [{name, plugin, set, target, required, run_id, reused, ...}]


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
    data_json: str | None = None  # Verdict.data: structured evidence for the report UI


class ApiKey(SQLModel, table=True):
    """A machine credential. Only sha256(salt + secret) is stored; the key is shown once."""

    __tablename__ = "api_key"
    id: str = Field(primary_key=True)
    name: str
    role: str
    salt: str
    hash: str
    created_by: str
    created_at: datetime
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None


class AuditEvent(SQLModel, table=True):
    """Who did what, when, from where: reviews, publishes, forks, runs, releases, keys,
    sign-ins and denied attempts. Never holds secrets or case content."""

    __tablename__ = "audit_event"
    id: int | None = Field(default=None, primary_key=True)
    at: datetime = Field(index=True)
    actor: str = Field(index=True)
    actor_kind: str
    action: str = Field(index=True)
    target: str
    outcome: str = "ok"
    ip: str | None = None
    detail_json: str = "{}"


def normalize_url(url: str) -> str:
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def get_engine(url: str | None = None, *, migrate: bool = False) -> Engine:
    """Engine for DATABASE_URL (default local SQLite); creates tables if missing."""
    url = normalize_url(url or os.environ.get("DATABASE_URL", DEFAULT_URL))
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    engine = create_engine(url, **kwargs)
    if not (migrate or is_prod()):
        SQLModel.metadata.create_all(engine)
        add_missing_columns(engine)
        return engine
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or parsed.query.get("sslmode") not in {
        "require",
        "verify-ca",
        "verify-full",
    }:
        raise RuntimeError("Evalcore production storage requires Postgres with TLS")
    engine = engine.execution_options(schema_translate_map={None: "evalcore"})
    with engine.begin() as conn:
        if migrate:
            conn.execute(text("SELECT pg_advisory_xact_lock(420001)"))
            SQLModel.metadata.create_all(conn)
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS evalcore.deployment_schema_version "
                    "(version integer PRIMARY KEY)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO evalcore.deployment_schema_version VALUES (1) "
                    "ON CONFLICT DO NOTHING"
                )
            )
        elif (
            conn.scalar(
                text("SELECT version FROM evalcore.deployment_schema_version WHERE version = 1")
            )
            != 1
        ):
            raise RuntimeError("Run the production schema migration before deploying evalcore")
    if migrate:
        add_missing_columns(engine, schema="evalcore")
    return engine


def add_missing_columns(engine: Engine, schema: str | None = None) -> list[str]:
    """Additive migration: create_all never alters an existing table, so nullable columns
    added to a model later are added here. Never drops, renames or retypes anything."""
    insp, added = inspect(engine), []
    for table in SQLModel.metadata.sorted_tables:
        if not insp.has_table(table.name, schema=schema):
            continue
        have = {c["name"] for c in insp.get_columns(table.name, schema=schema)}
        for col in table.columns:
            if col.name in have:
                continue
            if not col.nullable:
                raise RuntimeError(f"{table.name}.{col.name} is NOT NULL: needs a real migration")
            # identifiers and type come from our own model metadata, never from input
            ddl = col.type.compile(dialect=engine.dialect)
            prefix = f'"{schema}".' if schema else ""
            stmt = f'ALTER TABLE {prefix}"{table.name}" ADD COLUMN "{col.name}" {ddl}'
            try:
                with engine.begin() as conn:
                    conn.execute(DDL(stmt))
            except Exception:  # another replica may have added it first: re-check, else raise
                if col.name not in {
                    c["name"] for c in inspect(engine).get_columns(table.name, schema=schema)
                }:
                    raise
                continue
            added.append(f"{table.name}.{col.name}")
    return added


class ChecksumConflict(RuntimeError):
    pass


def _existing(s: Session, ts: TestSet) -> TestSetRecord | None:
    """The stored record for ts.name@ts.version; raises if it disagrees with `ts`."""
    if ts.status != "published" or ts.version is None or not ts.checksum:
        raise ValueError("only published test sets are stored")
    stmt = select(TestSetRecord).where(
        TestSetRecord.name == ts.name, TestSetRecord.version == ts.version
    )
    existing = s.exec(stmt).first()
    if existing and existing.plugin != ts.plugin:
        raise ChecksumConflict(
            f"{ts.name}@v{ts.version} is recorded for plugin {existing.plugin!r}, "
            f"but the file now says {ts.plugin!r} — published sets are immutable"
        )
    if existing and existing.checksum != ts.checksum:
        raise ChecksumConflict(
            f"{ts.name}@v{ts.version} is recorded with checksum {existing.checksum[:12]}…, "
            f"but the file now hashes to {ts.checksum[:12]}… — published sets are immutable"
        )
    return existing


def check_testset(engine: Engine, ts: TestSet) -> None:
    """Raise ChecksumConflict if the DB already holds a different name@version."""
    with Session(engine) as s:
        _existing(s, ts)


def add_testset(s: Session, ts: TestSet) -> TestSetRecord:
    """Insert a published set into an open session once (no-op if already stored)."""
    if existing := _existing(s, ts):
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
    return rec


def save_testset(engine: Engine, ts: TestSet) -> TestSetRecord:
    """Insert a published set once. Re-saving the same version is a no-op; a different
    checksum under an existing name@version is refused (published sets are immutable)."""
    with Session(engine, expire_on_commit=False) as s:
        rec = add_testset(s, ts)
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
