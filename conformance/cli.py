"""conformance check | confirm | diff | history

  conformance check --base-url <web> --api-url <api> [--area core] [--rule R11] [--local]
  conformance confirm R47 --by <name> --note "..."
  conformance diff <report-a.json> <report-b.json>
Exit code of `check`: 0 only if every `must` rule passes (no pending/expired manual rules)."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import typer

from conformance import engine, render, store
from conformance.context import ROOT

app = typer.Typer(add_completion=False, no_args_is_help=True)
HERE = Path(__file__).resolve().parent
CONFIRM_FILE = HERE / "confirmations.json"


def _file_confirmations() -> dict:
    return json.loads(CONFIRM_FILE.read_text()) if CONFIRM_FILE.exists() else {}


def _all_confirmations(db_url: str | None) -> dict:
    """Committed confirmations, overridden by newer ones in the database."""
    merged = _file_confirmations()
    if db_url:
        try:
            for rid, c in store.confirmations(store.engine(db_url)).items():
                if rid not in merged or c["at"] > merged[rid]["at"]:
                    merged[rid] = c
        except Exception as exc:  # noqa: BLE001 - history is optional; the file still counts
            typer.echo(f"warning: could not read confirmations from the database: {exc}", err=True)
    return merged


@app.command()
def check(
    base_url: str = typer.Option(None, "--base-url", help="Frontend URL (rulebook base 'web')"),
    api_url: str = typer.Option(None, "--api-url", help="evalcore API URL (base 'api')"),
    area: str = typer.Option(None, help="Only rules in this area (prefix match)"),
    rule: list[str] = typer.Option(None, "--rule", help="Only these rule ids (repeatable)"),
    local: bool = typer.Option(False, help="Against the local stack (default ports)"),
    rulebook: Path = typer.Option(HERE / "rulebook.yaml"),
    out_dir: Path = typer.Option(HERE / "reports"),
    evidence_dir: Path = typer.Option(HERE / "evidence"),
    db_url: str = typer.Option(
        None, envvar="CONFORMANCE_DATABASE_URL", help="Read checks + history (default DATABASE_URL)"
    ),
    store_history: bool = typer.Option(True, "--store/--no-store"),
) -> None:
    started = time.monotonic()
    book = engine.load_rulebook(rulebook)
    db = db_url or os.environ.get("DATABASE_URL")
    ctx = engine.make_context(
        book,
        api=api_url,
        web=base_url,
        local=local,
        db_url=db,
        root=ROOT,
        confirmations=_all_confirmations(db),
    )
    results = engine.evaluate(engine.select_rules(book, area, rule), ctx)
    report = engine.build_report(results, ctx, started)
    js, md = engine.write_report(report, out_dir, evidence_dir)
    typer.echo(render.table(report))
    typer.echo(f"\nreport: {js}\n        {md}")
    if store_history:
        try:
            store.save(store.engine(ctx.database_url()), report)
            typer.echo("history: stored in conformance_runs / conformance_results")
        except Exception as exc:  # noqa: BLE001 - a lost history row must be visible
            typer.echo(f"history: NOT stored ({type(exc).__name__}: {exc})", err=True)
    raise typer.Exit(report["exit_code"])


@app.command()
def confirm(
    rule_id: str,
    by: str = typer.Option(..., "--by"),
    note: str = typer.Option("", "--note"),
    db_url: str = typer.Option(None, envvar="CONFORMANCE_DATABASE_URL"),
) -> None:
    """Record a manual confirmation (valid for 7 days) in confirmations.json and the database."""
    book = engine.load_rulebook(HERE / "rulebook.yaml")
    rule = next((r for r in book["rules"] if r["id"] == rule_id), None)
    if rule is None or not any(c["type"] == "manual" for c in rule["checks"]):
        typer.echo(f"{rule_id} has no manual check", err=True)
        raise typer.Exit(2)
    at = datetime.now(UTC).isoformat(timespec="seconds")
    data = _file_confirmations()
    data[rule_id] = {"by": by, "at": at, "note": note}
    CONFIRM_FILE.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    db = db_url or os.environ.get("DATABASE_URL")
    if db:
        store.confirm(store.engine(db), rule_id, by, at, note)
    typer.echo(
        f"{rule_id} confirmed by {by} at {at} (expires in "
        f"{book.get('defaults', {}).get('manual_expiry_days', 7)} days)"
    )


@app.command()
def diff(report_a: Path, report_b: Path) -> None:
    """What changed between two reports."""
    a, b = (json.loads(p.read_text()) for p in (report_a, report_b))
    typer.echo("\n".join(render.diff(a, b)))


@app.command()
def history(limit: int = 20, db_url: str = typer.Option(None, envvar="CONFORMANCE_DATABASE_URL")):
    """Stored conformance runs, newest first."""
    url = db_url or os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT}/evalcore.db"
    for h in store.history(store.engine(url), limit):
        typer.echo(
            f"{h['id']}  {h['passed']}/{h['total']} pass  must {h['must_passed']}/"
            f"{h['must_total']}  exit {h['exit_code']}  git {str(h['git_sha'])[:8]}"
        )


@app.command("ingest-junit")
def ingest_junit(
    reports: list[Path],
    suite: str = typer.Option(..., help="pytest | vitest | playwright"),
    git_sha: str = typer.Option(..., envvar="GITHUB_SHA"),
    ci_run_id: str = typer.Option(..., envvar="GITHUB_RUN_ID"),
    ci_url: str = typer.Option(None, help="Link back to the CI run"),
    db_url: str = typer.Option(None, envvar="CONFORMANCE_DATABASE_URL"),
) -> None:
    """Store JUnit XML results (idempotent per CI run) for the Quality page."""
    from conformance import quality

    url = db_url or os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT}/evalcore.db"
    eng = quality.engine(url)
    at = datetime.now(UTC).isoformat(timespec="seconds")
    for report in reports:
        res = quality.ingest(
            eng,
            report.read_text(),
            suite=suite,
            git_sha=git_sha,
            ci_run_id=ci_run_id,
            ci_url=ci_url,
            run_at=at,
            root=ROOT,
        )
        typer.echo(
            f"{report}: {res['testcases']} testcases, {res['inserted']} stored, "
            f"{res['already_stored']} already stored"
        )


def main() -> None:  # pragma: no cover
    app()
