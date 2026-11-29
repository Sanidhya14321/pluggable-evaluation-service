"""Release certification: one verdict over several component runs (generic, app-agnostic).

release.yaml:
    name: <release name>
    components:
      - {name: <label>, plugin: <plugin>, set: NAME[@VERSION], target: <url>,
         target_version: <label>, required: true, thresholds: <optional yaml path>}

Each component is evaluated with the normal runner, or REUSES a finished run that has the same
plugin, test-set checksum, target_version and config hash (thresholds + plugin version + seed),
so an unchanged component is not re-run. ${VAR} in the manifest is expanded from the
environment (target URLs and version labels differ per deployment); an unset variable is an
error, never an empty string. Reuse needs a target_version (it names the deployed
build); without one the component always runs. A component that cannot run is an error and
counts as not certified. The release is certified only if every required component is
certified (and there is at least one); optional components are shown and never block."""

import hashlib
import json
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import Engine
from sqlmodel import Session, select

from evalcore import decide, registry, runner, testsets
from evalcore.db import Release, Run
from evalcore.models import TargetConfig


class ReleaseError(ValueError):
    """The manifest cannot be used (missing, invalid YAML, bad fields)."""


class Component(BaseModel):
    name: str = Field(min_length=1)
    plugin: str = Field(min_length=1)
    set: str = Field(min_length=1)
    target: str = Field(min_length=1)
    target_version: str | None = None
    required: bool = True
    thresholds: str | None = None


class Manifest(BaseModel):
    name: str = Field(min_length=1)
    components: list[Component] = Field(min_length=1)

    @field_validator("components")
    @classmethod
    def _unique(cls, comps: list[Component]) -> list[Component]:
        names = [c.name for c in comps]
        if len(names) != len(set(names)):
            raise ValueError(f"component names must be unique, got {names}")
        return comps


def load_manifest(path: str | Path) -> Manifest:
    path = Path(path)
    if not path.exists():
        raise ReleaseError(f"release manifest not found: {path}")
    text = path.read_text()
    if missing := sorted({v for v in re.findall(r"\$\{(\w+)\}", text) if v not in os.environ}):
        raise ReleaseError(f"{path}: environment variable(s) not set: {', '.join(missing)}")
    try:
        return Manifest.model_validate(yaml.safe_load(os.path.expandvars(text)) or {})
    except (yaml.YAMLError, ValidationError) as exc:
        raise ReleaseError(f"{path}: invalid release manifest: {exc}") from exc


def manifest_hash(m: Manifest) -> str:
    return hashlib.sha256(testsets.canonical_json(m.model_dump()).encode()).hexdigest()


def expected_config_hash(plugin: str, thresholds: dict, seed: int) -> str:
    """The config hash runner.run would record (same inputs, same function)."""
    plug = registry.get_plugin(plugin)
    meta = {"plugin": plug.name, "plugin_version": plug.version, "seed": seed}
    return decide.config_hash(thresholds, meta)


def find_reusable(engine: Engine, c: Component, checksum: str, config_hash: str) -> Run | None:
    if not c.target_version:
        return None
    with Session(engine) as s:
        stmt = (
            select(Run)
            .where(
                Run.plugin == c.plugin,
                Run.testset_checksum == checksum,
                Run.target_version == c.target_version,
                Run.config_hash == config_hash,
                Run.finished_at.is_not(None),  # type: ignore[union-attr]
            )
            .order_by(Run.started_at.desc())  # type: ignore[attr-defined]
        )
        return s.exec(stmt).first()


def _component(engine: Engine, c: Component, seed: int, force: bool) -> dict[str, Any]:
    row: dict[str, Any] = {**c.model_dump(), "run_id": None, "reused": False, "certified": False}
    try:
        name, version = testsets.parse_ref(c.set)
        ts = testsets.load_published(name, version)
        th = decide.load_thresholds(c.thresholds or decide.default_path(c.plugin))
        cfg = expected_config_hash(c.plugin, th, seed)
    except (testsets.TestSetError, decide.ThresholdError, registry.PluginNotFound, ValueError) as e:
        return {**row, "error": f"cannot evaluate: {e}", "decision_reason": str(e)}
    row["set"] = f"{ts.name}@v{ts.version}"
    hit = None if force else find_reusable(engine, c, ts.checksum or "", cfg)
    if hit is not None:
        return {
            **row,
            "run_id": hit.id,
            "reused": True,
            "certified": bool(hit.certified),
            "decision_reason": json.loads(hit.decision_json or "{}").get("reason", ""),
        }
    try:
        out = runner.execute(
            engine,
            plugin=c.plugin,
            set_ref=row["set"],
            target=TargetConfig(url=c.target, version=c.target_version),
            thresholds_path=c.thresholds,
            seed=seed,
        )
    except runner.ConfigError as e:
        return {**row, "error": f"cannot evaluate: {e}", "decision_reason": str(e)}
    return {
        **row,
        "run_id": out.run.id,
        "certified": out.decision.certified,
        "decision_reason": out.decision.reason,
    }


def verdict(components: list[dict]) -> tuple[bool, str]:
    required = [c for c in components if c["required"]]
    if not required:
        return False, "no required component"
    if blocking := [c["name"] for c in required if not c["certified"]]:
        return False, f"required component(s) not certified: {', '.join(blocking)}"
    optional = [c["name"] for c in components if not c["required"] and not c["certified"]]
    note = f"; optional not certified (not blocking): {', '.join(optional)}" if optional else ""
    return True, f"all {len(required)} required component(s) certified{note}"


def run_release(
    engine: Engine, m: Manifest, *, seed: int | None = None, force: bool = False
) -> Release:
    seed = runner.default_seed() if seed is None else seed
    comps = [_component(engine, c, seed, force) for c in m.components]
    ok, reason = verdict(comps)
    rec = Release(
        id=uuid.uuid4().hex[:12],
        name=m.name,
        manifest_hash=manifest_hash(m),
        created_at=datetime.now(UTC),
        certified=ok,
        components_json=json.dumps({"reason": reason, "components": comps}),
    )
    with Session(engine, expire_on_commit=False) as s:
        s.add(rec)
        s.commit()
    return rec


def load_release(engine: Engine, release_id: str) -> Release | None:
    with Session(engine) as s:
        return s.get(Release, release_id)


def list_releases(engine: Engine, limit: int = 100) -> list[Release]:
    with Session(engine) as s:
        stmt = select(Release).order_by(Release.created_at.desc()).limit(limit)  # type: ignore[attr-defined]
        return list(s.exec(stmt))


def release_dict(r: Release) -> dict[str, Any]:
    body = json.loads(r.components_json)
    return {
        "id": r.id,
        "name": r.name,
        "certified": r.certified,
        "reason": body["reason"],
        "manifest_hash": r.manifest_hash,
        "created_at": r.created_at.isoformat(),
        "components": body["components"],
    }
