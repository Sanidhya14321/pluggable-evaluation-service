"""`evalcore` CLI. Exit codes: 0 ok/certified · 1 not certified · 2 config/usage error."""

import getpass
from typing import Annotated

import typer

from evalcore import testsets

app = typer.Typer(no_args_is_help=True, add_completion=False)
ts_app = typer.Typer(no_args_is_help=True, help="List / show / review / publish / fork test sets.")
app.add_typer(ts_app, name="testset")

EXIT_CERTIFIED, EXIT_NOT_CERTIFIED, EXIT_CONFIG_ERROR = 0, 1, 2


def _fail(msg: str) -> None:
    typer.secho(f"error: {msg}", fg="red", err=True)
    raise typer.Exit(EXIT_CONFIG_ERROR)


@ts_app.command("list")
def ts_list() -> None:
    """All test sets: published versions and draft review status."""
    for name in testsets.names():
        versions = testsets.published_versions(name)
        draft = ""
        if testsets.has_draft(name):
            d = testsets.load_draft(name)
            left = sum(not c.reviewed for c in d.cases)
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
        mark = f"reviewed by {c.reviewed_by}" if c.reviewed else "UNREVIEWED"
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
    left = sum(not c.reviewed for c in ts.cases)
    typer.echo(f"{name}: {len(ts.cases) - left}/{len(ts.cases)} reviewed")


@ts_app.command("publish")
def ts_publish(name: str) -> None:
    """Freeze the draft as v<N+1> (refused while any case is unreviewed)."""
    try:
        ts = testsets.publish(name)
    except testsets.TestSetError as exc:
        _fail(str(exc))
    typer.echo(f"published {name}@v{ts.version}  sha256={ts.checksum}  cases={len(ts.cases)}")


@ts_app.command("fork")
def ts_fork(name: str) -> None:
    """Copy the latest published version into a new draft (edits → next version)."""
    try:
        ts = testsets.fork(name)
    except testsets.TestSetError as exc:
        _fail(str(exc))
    typer.echo(f"forked {name}@v{ts.parent_version} → {testsets.default_root()}/{name}/draft.json")


@app.callback()
def main() -> None:
    """Pluggable evaluation service."""


if __name__ == "__main__":
    app()
