"""`evalcore` CLI: run, release, testset, plugins.
Exit codes: 0 ok/certified · 1 not certified · 2 config/usage error."""

import getpass
import json
import os
from pathlib import Path
from typing import Annotated

import httpx
import typer

from evalcore import auth, db, registry, release, report, runner, testsets
from evalcore.models import TargetConfig

app = typer.Typer(no_args_is_help=True, add_completion=False)
ts_app = typer.Typer(no_args_is_help=True, help="List / show / review / publish / fork test sets.")
app.add_typer(ts_app, name="testset")
keys_app = typer.Typer(no_args_is_help=True, help="Create / list / revoke API keys (admin).")
app.add_typer(keys_app, name="keys")

EXIT_CERTIFIED, EXIT_NOT_CERTIFIED, EXIT_CONFIG_ERROR = 0, 1, 2


def _fail(msg: str) -> None:
    typer.secho(f"error: {msg}", fg="red", err=True)
    raise typer.Exit(EXIT_CONFIG_ERROR)


def _cli_principal() -> auth.Principal:
    """The CLI acts with the local OS user's access to the files and the database."""
    return auth.Principal(f"cli:{getpass.getuser()}", "cli", frozenset(auth.ROLES))


def _audit(engine, action: str, target: str, *, outcome: str = "ok", detail: dict | None = None):
    auth.audit(engine, _cli_principal(), action, target, outcome=outcome, ip="local", detail=detail)


def _audit_testset(action: str, name: str, **kw) -> None:
    """Test-set commands touch files only; they are audited when a database is configured."""
    if os.environ.get("DATABASE_URL"):
        _audit(db.get_engine(), action, name, **kw)


@app.command("run")
def run_cmd(
    plugin: Annotated[str, typer.Option(help="Registered plugin name")],
    set_ref: Annotated[str, typer.Option("--set", help="NAME[@VERSION], default latest")],
    target: Annotated[str, typer.Option(help="Target base URL")],
    target_version: Annotated[str | None, typer.Option(help="Version label of the target")] = None,
    out: Annotated[Path | None, typer.Option(help="Also write the report JSON here")] = None,
    thresholds: Annotated[str | None, typer.Option(help="Thresholds YAML override")] = None,
    seed: Annotated[int | None, typer.Option(help="Overrides EVAL_SEED")] = None,
    db_url: Annotated[str | None, typer.Option("--db", help="Overrides DATABASE_URL")] = None,
) -> None:
    """Run a published test set against a target. Exit 0 certified, 1 not, 2 config error."""
    try:
        outcome = runner.execute(
            db.get_engine(db_url),
            plugin=plugin,
            set_ref=set_ref,
            target=TargetConfig(url=target, version=target_version),
            thresholds_path=thresholds,
            seed=seed,
        )
    except runner.ConfigError as exc:
        _fail(str(exc))
    _audit(
        db.get_engine(db_url),
        "run.create",
        outcome.run.id,
        detail={"plugin": plugin, "set": set_ref, "certified": outcome.run.certified},
    )
    rep = report.build(outcome.run, outcome.results)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, indent=2) + "\n")
    _print_summary(rep)
    raise typer.Exit(EXIT_CERTIFIED if rep["certified"] else EXIT_NOT_CERTIFIED)


def _fmt(x: float | None) -> str:
    return "-" if x is None else f"{x:.4g}"


def _print_summary(rep: dict) -> None:
    r = rep["run"]
    typer.echo(
        f"run {r['id']}  plugin={r['plugin']}@{r['plugin_version']}  "
        f"set={r['testset_name']}@v{r['testset_version']} ({r['testset_checksum'][:12]})  "
        f"target={r['target_url']}  seed={r['seed']}"
    )
    rows = [("STATUS", "CHECK", "VALUE", "95% CI", "N", "REASON")]
    for c in rep["checks"]:
        ci = f"[{_fmt(c['ci'][0])}, {_fmt(c['ci'][1])}]" if c["ci"] else "-"
        name = c["name"] + ("" if c["required"] else " (info)")
        flag = " (low confidence)" if c["low_confidence"] else ""
        rows.append(
            (c["status"].upper(), name, _fmt(c["value"]), ci, str(c["n"]), c["reason"] + flag)
        )
    widths = [max(len(row[i]) for row in rows) for i in range(5)]
    for row in rows:
        typer.echo(
            "  "
            + "  ".join(v.ljust(w) for v, w in zip(row[:5], widths, strict=True))
            + "  "
            + row[5]
        )
    for name, m in rep["metrics"].items():
        if m:
            typer.echo(f"  {name}: p50={m['p50']:.1f} p95={m['p95']:.1f} (n={m['n']})")
    if rep["llm_model"]:
        typer.echo(f"  LLM used: {rep['llm_model']}")
    ok = rep["certified"]
    verdict = "CERTIFIED" if ok else "NOT CERTIFIED"
    typer.secho(f"{verdict}: {rep['decision_reason']}", fg="green" if ok else "red")


@app.command("release")
def release_cmd(
    manifest: Annotated[Path, typer.Option(help="Release manifest YAML")],
    force_rerun: Annotated[bool, typer.Option(help="Never reuse an earlier run")] = False,
    out: Annotated[Path | None, typer.Option(help="Also write the release JSON here")] = None,
    seed: Annotated[int | None, typer.Option(help="Overrides EVAL_SEED")] = None,
    db_url: Annotated[str | None, typer.Option("--db", help="Overrides DATABASE_URL")] = None,
) -> None:
    """Certify several components as one release. Exit 0 certified, 1 not, 2 config error."""
    try:
        m = release.load_manifest(manifest)
    except release.ReleaseError as exc:
        _fail(str(exc))
    if base := os.getenv("EVAL_REMOTE_API"):
        if seed is not None or db_url:
            _fail("--seed and --db apply to local certification")
        try:
            response = httpx.post(
                f"{base.rstrip('/')}/releases",
                json=m.model_dump(),
                headers={"Authorization": f"Bearer {os.environ['EVAL_RUNNER_API_KEY']}"},
                timeout=5400,
            )
            response.raise_for_status()
            rel = response.json()
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            _fail(f"remote certification failed ({type(exc).__name__})")
    else:
        engine = db.get_engine(db_url)
        rec = release.run_release(engine, m, seed=seed, force=force_rerun)
        _audit(
            engine,
            "release.create",
            rec.id,
            detail={"name": rec.name, "certified": rec.certified, "manifest": rec.manifest_hash},
        )
        rel = release.release_dict(rec)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rel, indent=2) + "\n")
    typer.echo(f"release {rel['id']}  {rel['name']}  manifest {rel['manifest_hash'][:12]}")
    for comp in rel["components"]:
        status = (
            "CERTIFIED"
            if comp["certified"]
            else ("ERROR" if comp.get("error") else "NOT CERTIFIED")
        )
        how = "reused" if comp["reused"] else "new run"
        req = "required" if comp["required"] else "optional"
        typer.echo(
            f"  {status:<13}  {comp['name']:<16} {req:<8}  run {comp['run_id'] or '-'} ({how})"
            f"  {comp['set']}  {comp.get('decision_reason', '')}"
        )
    ok = rel["certified"]
    typer.secho(
        f"{'CERTIFIED' if ok else 'NOT CERTIFIED'}: {rel['reason']}", fg="green" if ok else "red"
    )
    raise typer.Exit(EXIT_CERTIFIED if ok else EXIT_NOT_CERTIFIED)


@app.command("plugins")
def plugins_cmd() -> None:
    """List registered plugins and their checks."""
    for name, p in sorted(registry.discover().items()):
        checks = ", ".join(f"{c.name}({c.level})" for c in p.checks)
        typer.echo(f"{name} v{p.version}  connector={p.connector.name}  checks: {checks}")


@ts_app.command("list")
def ts_list() -> None:
    """All test sets: published versions and draft review status."""
    for name in testsets.names():
        versions = testsets.published_versions(name)
        draft = ""
        if testsets.has_draft(name):
            d = testsets.load_draft(name)
            left = sum(not testsets.is_reviewed(c) for c in d.cases)
            draft = f"  draft: {len(d.cases)} cases, {left} unreviewed"
        typer.echo(f"{name}  published: {[f'v{v}' for v in versions] or '-'}{draft}")


@ts_app.command("show")
def ts_show(
    ref: Annotated[str, typer.Argument(help="name@version | name@latest | name@draft")],
) -> None:
    """Print cases with review status (and verify the checksum of published versions)."""
    name, version = testsets.parse_ref(ref)
    try:
        if version == "draft":
            ts = testsets.load_draft(name)
        else:
            ts = testsets.load_published(name, version)
    except testsets.TestSetError as exc:
        _fail(str(exc))
    head = f"{ts.name} [{ts.status}] plugin={ts.plugin}"
    if ts.status == "published":
        head += f" v{ts.version} sha256={ts.checksum} (verified)"
    typer.echo(head)
    for c in ts.cases:
        if testsets.is_reviewed(c):
            mark = f"reviewed by {c.reviewed_by}"
        elif c.reviewed:
            mark = f"EDITED AFTER REVIEW by {c.reviewed_by} (needs re-review)"
        else:
            mark = "UNREVIEWED"
        typer.echo(f"  {c.id:<20} source={c.source:<5} {mark}")
        typer.echo(f"      input={c.input}  expected={c.expected}")


@ts_app.command("review")
def ts_review(
    name: str,
    case: Annotated[list[str] | None, typer.Option("--case", help="Case id (repeatable)")] = None,
    all_after_reading: Annotated[bool, typer.Option("--all-after-reading")] = False,
    by: Annotated[str | None, typer.Option(help="Reviewer name (default: $USER)")] = None,
) -> None:
    """HUMAN ONLY: mark cases reviewed after reading them."""
    if not case and not all_after_reading:
        _fail("pass --case <id> (repeatable) or --all-after-reading")
    try:
        ts = testsets.review(name, case, all_cases=all_after_reading, by=by or getpass.getuser())
    except testsets.TestSetError as exc:
        _fail(str(exc))
    _audit_testset("review.approve", name, detail={"case_ids": case or "all", "by": by})
    left = sum(not testsets.is_reviewed(c) for c in ts.cases)
    typer.echo(f"{name}: {len(ts.cases) - left}/{len(ts.cases)} reviewed")


@ts_app.command("publish")
def ts_publish(name: str) -> None:
    """Freeze the draft as v<N+1> (refused while any case is unreviewed)."""
    try:
        ts = testsets.publish(name)
    except testsets.TestSetError as exc:
        _fail(str(exc))
    _audit_testset("testset.published", f"{name}@v{ts.version}", detail={"checksum": ts.checksum})
    typer.echo(f"published {name}@v{ts.version}  sha256={ts.checksum}  cases={len(ts.cases)}")


@ts_app.command("fork")
def ts_fork(name: str) -> None:
    """Copy the latest published version into a new draft (edits → next version)."""
    try:
        ts = testsets.fork(name)
    except testsets.TestSetError as exc:
        _fail(str(exc))
    _audit_testset("testset.fork", name)
    typer.echo(f"forked {name}@v{ts.parent_version} → {testsets.default_root()}/{name}/draft.json")


DbOpt = Annotated[str | None, typer.Option("--db", help="Overrides DATABASE_URL")]


@keys_app.command("create")
def keys_create(
    name: Annotated[str, typer.Option(help="What the key is for, e.g. github-actions")],
    role: Annotated[str, typer.Option(help="viewer | reviewer | runner | admin")],
    db_url: DbOpt = None,
) -> None:
    """Create an API key. It is printed ONCE: store it as a secret (only its hash is kept)."""
    if role not in auth.ROLES:
        _fail(f"role must be one of {', '.join(auth.ROLES)}")
    engine = db.get_engine(db_url)
    key, rec = auth.create_key(engine, name=name, role=role, created_by=_cli_principal().subject)
    _audit(engine, "key.create", rec.id, detail={"name": name, "role": role})
    typer.echo(f"id {rec.id}  name {rec.name}  role {rec.role}")
    typer.echo(key)


@keys_app.command("list")
def keys_list(db_url: DbOpt = None) -> None:
    """List keys (never the key or its hash)."""
    for k in auth.list_keys(db.get_engine(db_url)):
        state = f"revoked {k['revoked_at']}" if k["revoked_at"] else "active"
        typer.echo(
            f"{k['id']}  {k['name']:<20} {k['role']:<8} {state}  last used {k['last_used_at']}"
        )


@keys_app.command("revoke")
def keys_revoke(key_id: str, db_url: DbOpt = None) -> None:
    """Revoke a key: it stops working immediately."""
    engine = db.get_engine(db_url)
    if not auth.revoke_key(engine, key_id):
        _fail(f"no active key {key_id}")
    _audit(engine, "key.revoke", key_id)
    typer.echo(f"revoked {key_id}")


if __name__ == "__main__":
    app()
