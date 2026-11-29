"""Release certification: one verdict over several component runs (generic, app-agnostic).

release.yaml:
    name: <release name>
    components:
      - {name: <label>, plugin: <plugin>, set: NAME[@VERSION], target: <url>,
         target_version: <label>, required: true, thresholds: <optional yaml path>}

Each component is evaluated with the normal runner, or REUSES a finished run that has the same
plugin, target URL, test-set checksum, target_version and config hash (thresholds + plugin
version + seed) and no error results, so an unchanged component is not re-run. Limits: plugin
check code and decide.py are not hashed; bump the plugin version (or use --force-rerun) when
they change. ${VAR} in string values is expanded from the environment AFTER the YAML is
parsed (a value can never add keys); an unset or empty variable is an error. Unknown keys are
an error. Reuse needs a target_version (it names the deployed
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
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import Engine
from sqlmodel import Session, select

from evalcore import decide, registry, runner, testsets
from evalcore.db import Release, Result, Run
from evalcore.models import TargetConfig


class ReleaseError(ValueError):
    """The manifest cannot be used (missing, invalid YAML, bad fields)."""


class Component(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a typo ("threshold:") must not be dropped

    name: str = Field(min_length=1)
    plugin: str = Field(min_length=1)
    set: str = Field(min_length=1)
    target: str = Field(min_length=1)
    target_version: str | None = None
    required: bool = True
    thresholds: str | None = None


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    components: list[Component] = Field(min_length=1)

    @field_validator("components")
    @classmethod
    def _unique(cls, comps: list[Component]) -> list[Component]:
        names = [c.name for c in comps]
        if len(names) != len(set(names)):
            raise ValueError(f"component names must be unique, got {names}")
        return comps


_VAR = re.compile(r"\$\{(\w+)\}")


def _expand(value: Any, missing: set[str]) -> Any:
    """${VAR} → os.environ[VAR] inside string values only; nothing else is touched."""
    if isinstance(value, str):

        def sub(m: re.Match) -> str:
            v = os.environ.get(m.group(1), "")
            if not v:
                missing.add(m.group(1))
            return v

        return _VAR.sub(sub, value)
    if isinstance(value, list):
        return [_expand(v, missing) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v, missing) for k, v in value.items()}
    return value


def load_manifest(path: str | Path) -> Manifest:
    path = Path(path)
    if not path.exists():
        raise ReleaseError(f"release manifest not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        raise ReleaseError(f"{path}: invalid YAML: {exc}") from exc
    missing: set[str] = set()
    data = _expand(raw, missing)  # after parsing: an env value can never add or change keys
    if missing:
        raise ReleaseError(
            f"{path}: environment variable(s) not set or empty: {', '.join(sorted(missing))}"
        )
    try:
        return Manifest.model_validate(data)
    except ValidationError as exc:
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
                Run.target_url == c.target,  # the URL carries settings (profile, model, …)
                Run.testset_checksum == checksum,
                Run.target_version == c.target_version,
                Run.config_hash == config_hash,
                Run.finished_at.is_not(None),  # type: ignore[union-attr]
            )
            .order_by(Run.started_at.desc(), Run.id.desc())  # type: ignore[attr-defined]
        )
        latest = s.exec(stmt).first()  # only the LATEST matching run is a candidate:
        if latest is None:  # falling back to an older one could revive a run made under
            return None  # settings that the latest run has since replaced
        errored = s.exec(
            select(Result.id).where(Result.run_id == latest.id, Result.status == "error")
        ).first()
        return None if errored is not None else latest  # a spoiled run is rerun, never reused


def _component(engine: Engine, c: Component, seed: int, force: bool) -> dict[str, Any]:
    """One component's row. Any failure is recorded as an error row (never aborts the release)."""
    row: dict[str, Any] = {**c.model_dump(), "run_id": None, "reused": False, "certified": False}
    try:
        return _evaluate_component(engine, c, seed, force, row)
    except Exception as exc:  # recorded and counted as not certified, never swallowed silently
        why = f"cannot evaluate: {type(exc).__name__}: {exc}"
        return {**row, "error": why, "decision_reason": why}


def _evaluate_component(engine: Engine, c: Component, seed: int, force: bool, row: dict) -> dict:
    try:
        name, version = testsets.parse_ref(c.set)
        ts = testsets.load_published(name, version)
        th = decide.load_thresholds(c.thresholds or decide.default_path(c.plugin))
        cfg = expected_config_hash(c.plugin, th, seed)
    except (testsets.TestSetError, decide.ThresholdError, registry.PluginNotFound, ValueError) as e:
        return {**row, "error": f"cannot evaluate: {e}", "decision_reason": str(e)}
    row["set"] = f"{ts.name}@v{ts.version}"
    if ts.plugin != c.plugin:  # checked before reuse too: checksums cover cases only
        why = f"cannot evaluate: test set {ts.name} is for plugin {ts.plugin!r}, not {c.plugin!r}"
        return {**row, "error": why, "decision_reason": why}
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


def release_view(engine: Engine, r: Release) -> dict[str, Any]:
    """release_dict plus, per component, facts stored on its run: test-set checksum, run times,
    and the failing checks (so a release page links straight to them: two clicks to a case)."""
    out = release_dict(r)
    ids = [c["run_id"] for c in out["components"] if c.get("run_id")]
    with Session(engine) as s:
        runs = {x.id: x for x in s.exec(select(Run).where(Run.id.in_(ids)))} if ids else {}
    for c in out["components"]:
        run = runs.get(c.get("run_id"))
        if run is None:
            c["run"], c["failing_checks"] = None, []
            continue
        checks = (
            decide.Decision.model_validate_json(run.decision_json).checks
            if run.decision_json
            else []  # a run row with no decision yet (unfinished): no failing checks to name
        )
        c["run"] = {
            "testset_checksum": run.testset_checksum,
            "started_at": run.started_at.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "llm_model": run.llm_model,
        }
        c["failing_checks"] = [
            {"name": k.name, "status": k.status, "required": k.required}
            for k in checks
            if k.status in ("fail", "error")
        ]
    return out
