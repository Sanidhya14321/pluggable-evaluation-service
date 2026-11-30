"""Test set lifecycle: draft → human review → publish (frozen v<N>.json) → fork → v<N+1>.

Layout: <root>/<name>/draft.json and <root>/<name>/v<N>.json (published, read-only).
The checksum covers what is tested, not who reviewed it (REVIEW_FIELDS are excluded)."""

import hashlib
import json
import os
import re
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evalcore.models import REVIEW_FIELDS, Case, TestSet

_VERSION_RE = re.compile(r"^v(\d+)\.json$")


class TestSetError(Exception):
    __test__ = False


class UnreviewedCasesError(TestSetError):
    pass


class TamperedTestSetError(TestSetError):
    pass


def default_root() -> Path:
    return Path(os.environ.get("EVAL_TESTSETS_DIR", "testsets"))


# --------------------------------------------------------------------------- checksum
def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def case_hash(case: Case) -> str:
    """sha256 of one case's tested content (reviewer metadata excluded)."""
    payload = canonical_json(case.model_dump(mode="json", exclude=set(REVIEW_FIELDS)))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_reviewed(case: Case) -> bool:
    """Reviewed, and not edited since: the reviewed content hash still matches."""
    return case.reviewed and case.reviewed_hash == case_hash(case)


def checksum(cases: list[Case]) -> str:
    """sha256 of canonical JSON of the cases, reviewer metadata excluded. Case order counts."""
    payload = [c.model_dump(mode="json", exclude=set(REVIEW_FIELDS)) for c in cases]
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def verify(ts: TestSet) -> None:
    """Raise unless `ts` is published and its cases still hash to the stored checksum."""
    if ts.status != "published" or not ts.checksum:
        raise TestSetError(f"test set {ts.name} is not published")
    actual = checksum(ts.cases)
    if actual != ts.checksum:
        raise TamperedTestSetError(
            f"{ts.name}@v{ts.version}: checksum mismatch (stored {ts.checksum[:12]}…, "
            f"actual {actual[:12]}…) — published sets are immutable; fork instead"
        )


# --------------------------------------------------------------------------- io
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$")


def _dir(name: str, root: Path | None) -> Path:
    """The set's directory, confined to root: names come from users (CLI, API paths), so
    absolute paths, '..' segments and anything resolving outside root are refused."""
    base = root or default_root()
    if not _NAME.match(name) or ".." in name.split("/"):
        raise TestSetError(f"invalid test set name {name!r}")
    path = base / name
    if not path.resolve().is_relative_to(base.resolve()):
        raise TestSetError(f"invalid test set name {name!r}: outside the test-set root")
    return path


def _write(path: Path, ts: TestSet) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ts.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n")


_SET_FILE = re.compile(r"^(v\d+|draft)\.json$")


def names(root: Path | None = None) -> list[str]:
    """Every test set under root, nested ones included ("rag/policies"): a set is a directory
    holding a v<N>.json or a draft.json."""
    r = root or default_root()
    if not r.exists():
        return []
    dirs = {p.parent for p in r.rglob("*.json") if _SET_FILE.match(p.name)}
    return sorted(d.relative_to(r).as_posix() for d in dirs if d != r)


def published_versions(name: str, root: Path | None = None) -> list[int]:
    d = _dir(name, root)
    if not d.exists():
        return []
    return sorted(int(m.group(1)) for p in d.iterdir() if (m := _VERSION_RE.match(p.name)))


def has_draft(name: str, root: Path | None = None) -> bool:
    return (_dir(name, root) / "draft.json").exists()


def load_draft(name: str, root: Path | None = None) -> TestSet:
    path = _dir(name, root) / "draft.json"
    if not path.exists():
        raise TestSetError(f"no draft for {name} at {path}")
    return TestSet.model_validate_json(path.read_text())


def save_draft(ts: TestSet, root: Path | None = None) -> Path:
    if ts.status != "draft":
        raise TestSetError("only drafts can be saved; published sets are immutable")
    path = _dir(ts.name, root) / "draft.json"
    _write(path, ts)
    return path


def load_published(name: str, version: int | str = "latest", root: Path | None = None) -> TestSet:
    """Load v<N> (or the latest) and verify its checksum."""
    versions = published_versions(name, root)
    if not versions:
        raise TestSetError(f"{name} has no published versions")
    if version == "latest":
        v = versions[-1]
    else:
        try:
            v = int(str(version).lstrip("v"))
        except ValueError as exc:
            raise TestSetError(f"bad version {version!r}; use N, vN or latest") from exc
    path = _dir(name, root) / f"v{v}.json"
    if not path.exists():
        raise TestSetError(f"{name}@v{v} does not exist (have {versions})")
    ts = TestSet.model_validate_json(path.read_text())
    if ts.name != name or ts.version != v:
        raise TamperedTestSetError(
            f"{path} claims to be {ts.name}@v{ts.version}; expected {name}@v{v}"
        )
    verify(ts)
    return ts


def parse_ref(ref: str) -> tuple[str, str]:
    """'name@3' | 'name@v3' | 'name@latest' | 'name' → (name, version)."""
    name, _, version = ref.partition("@")
    return name, (version or "latest")


# --------------------------------------------------------------------------- lifecycle
def review(
    name: str,
    case_ids: list[str] | None = None,
    *,
    all_cases: bool = False,
    by: str,
    root: Path | None = None,
) -> TestSet:
    """Mark cases reviewed by `by`. Intended to be run by a human only."""
    if not by:
        raise TestSetError("a reviewer name is required")
    ts = load_draft(name, root)
    known = {c.id for c in ts.cases}
    wanted = known if all_cases else set(case_ids or [])
    if unknown := wanted - known:
        raise TestSetError(f"unknown case ids: {sorted(unknown)}")
    cases = [
        c.model_copy(update={"reviewed": True, "reviewed_by": by, "reviewed_hash": case_hash(c)})
        if c.id in wanted
        else c
        for c in ts.cases
    ]
    ts = ts.model_copy(update={"cases": cases})
    save_draft(ts, root)
    return ts


def reject(name: str, case_ids: list[str], root: Path | None = None) -> TestSet:
    """Drop cases from the draft (a reviewer's 'reject'). The published versions are untouched."""
    ts = load_draft(name, root)
    known = {c.id for c in ts.cases}
    if unknown := set(case_ids) - known:
        raise TestSetError(f"unknown case ids: {sorted(unknown)}")
    ts = ts.model_copy(update={"cases": [c for c in ts.cases if c.id not in set(case_ids)]})
    save_draft(ts, root)
    return ts


EDITABLE = ("input", "expected", "tags")


def edit_case(
    name: str, case_id: str, changes: dict[str, Any], root: Path | None = None
) -> TestSet:
    """Change one case in the draft, forking the latest published version first when there is
    no draft (published sets never change). The edited case is unreviewed again."""
    if bad := set(changes) - set(EDITABLE):
        raise TestSetError(f"only {EDITABLE} can be edited, not {sorted(bad)}")
    if not has_draft(name, root):
        if case_id not in {c.id for c in load_published(name, "latest", root).cases}:
            raise TestSetError(f"unknown case id: {case_id}")
        fork(name, root)
    ts = load_draft(name, root)
    if case_id not in {c.id for c in ts.cases}:
        raise TestSetError(f"unknown case id: {case_id}")
    cases = [
        c.model_copy(
            update={**changes, "reviewed": False, "reviewed_by": None, "reviewed_hash": None}
        )
        if c.id == case_id
        else c
        for c in ts.cases
    ]
    ts = TestSet.model_validate(ts.model_copy(update={"cases": cases}).model_dump())
    save_draft(ts, root)
    return ts


def _refuse_unpublishable(name: str, draft: TestSet, root: Path | None) -> str:
    """Raise the reason `draft` cannot be published; else return its checksum."""
    if not draft.cases:
        raise TestSetError(f"{name}: refusing to publish an empty test set")
    ids = [c.id for c in draft.cases]
    if len(ids) != len(set(ids)):
        raise TestSetError(f"{name}: duplicate case ids")
    if unreviewed := [c.id for c in draft.cases if not is_reviewed(c)]:
        edited = [c.id for c in draft.cases if c.reviewed and not is_reviewed(c)]
        note = f" ({edited} edited after review)" if edited else ""
        raise UnreviewedCasesError(
            f"{name}: refusing to publish, {len(unreviewed)} unreviewed case(s): {unreviewed}{note}"
        )
    digest = checksum(draft.cases)
    versions = published_versions(name, root)
    if versions and load_published(name, versions[-1], root).checksum == digest:
        raise TestSetError(f"{name}: identical to v{versions[-1]}; nothing to publish")
    return digest


def publish_blocker(name: str, root: Path | None = None) -> str | None:
    """Why the draft cannot be published right now (the error publish() would raise), or None."""
    try:
        _refuse_unpublishable(name, load_draft(name, root), root)
    except TestSetError as exc:
        return str(exc)
    return None


def draft_view(name: str, root: Path | None = None) -> dict[str, Any]:
    """The review queue for a draft: every case with its review state, and the blocker."""
    draft = load_draft(name, root)
    cases = [
        {
            **c.model_dump(mode="json"),
            "is_reviewed": is_reviewed(c),
            "edited_after_review": c.reviewed and not is_reviewed(c),
        }
        for c in draft.cases
    ]
    done = sum(c["is_reviewed"] for c in cases)
    return {
        "name": draft.name,
        "plugin": draft.plugin,
        "description": draft.description,
        "parent_version": draft.parent_version,
        "counts": {"cases": len(cases), "reviewed": done, "unreviewed": len(cases) - done},
        "publish_blocker": publish_blocker(name, root),
        "cases": cases,
    }


def publish(name: str, root: Path | None = None) -> TestSet:
    """Freeze the draft as v<N+1>. Refuses empty sets, unreviewed cases and no-op versions."""
    draft = load_draft(name, root)
    digest = _refuse_unpublishable(name, draft, root)
    versions = published_versions(name, root)
    version = (versions[-1] if versions else 0) + 1
    ts = draft.model_copy(
        update={
            "status": "published",
            "version": version,
            "checksum": digest,
            "published_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    )
    path = _dir(name, root) / f"v{version}.json"
    _write(path, ts)
    path.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # read-only on disk
    (_dir(name, root) / "draft.json").unlink()
    return ts


def fork(name: str, root: Path | None = None) -> TestSet:
    """Start a new draft from the latest published version (the only way to 'edit' one)."""
    if has_draft(name, root):
        raise TestSetError(f"{name} already has a draft; publish or delete it first")
    latest = load_published(name, "latest", root)
    draft = TestSet(
        name=latest.name,
        plugin=latest.plugin,
        description=latest.description,
        parent_version=latest.version,
        cases=[c.model_copy() for c in latest.cases],
    )
    save_draft(draft, root)
    return draft
