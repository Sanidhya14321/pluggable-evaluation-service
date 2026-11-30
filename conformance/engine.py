"""Load the rulebook, run every check of every selected rule, build and write the report."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import traceback
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from conformance import checks
from conformance.context import Context, expand
from conformance.model import CheckResult, RuleResult, exit_code, rule_status

EVIDENCE_LIMIT = 4000  # characters of raw evidence kept per check in the report


def load_rulebook(path: Path) -> dict[str, Any]:
    book = yaml.safe_load(path.read_text())
    ids = [r["id"] for r in book["rules"]]
    if dupes := sorted({i for i in ids if ids.count(i) > 1}):
        raise ValueError(f"duplicate rule ids: {dupes}")
    for r in book["rules"]:
        for k in ("id", "area", "requirement", "source", "severity", "checks"):
            if k not in r:
                raise ValueError(f"rule {r.get('id', '?')} lacks '{k}'")
        if r["severity"] not in ("must", "should"):
            raise ValueError(f"rule {r['id']}: severity must be must|should")
        for c in r["checks"]:
            checks.get(c["type"])  # unknown types fail loudly at load time
    return book


def select_rules(book, area: str | None = None, rule: list[str] | None = None) -> list[dict]:
    rules = book["rules"]
    if area:
        rules = [r for r in rules if r["area"] == area or r["area"].startswith(area + ".")]
    if rule:
        rules = [r for r in rules if r["id"] in rule]
    return rules


SECRET_NAME = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|DATABASE_URL|DSN|HOOK", re.I)
SECRET_TEXT = [
    (re.compile(r"(?i)(bearer\s+)[^\s\"']+"), r"\1[redacted]"),
    (re.compile(r"\bek_[A-Za-z0-9_\-]{8,}"), "ek_[redacted]"),  # evalcore API keys
    (re.compile(r"(://[^/\s:@]+:)[^@\s/]+@"), r"\1[redacted]@"),  # passwords in URLs
]


def redact(text: str) -> str:
    """Evidence is stored and shown to viewers: drop secret env values and token shapes."""
    for name, value in os.environ.items():
        if SECRET_NAME.search(name) and value and len(value) >= 8:
            text = text.replace(value, f"[{name} redacted]")
    for rx, sub in SECRET_TEXT:
        text = rx.sub(sub, text)
    return text


def run_check(spec: dict, rule_id: str, ctx: Context) -> CheckResult:
    """Crash → ERROR (counts as fail), with the exception as the reason. Reasons and evidence
    are redacted before they leave this function."""
    spec = {**spec, "_rule": rule_id}
    try:
        res = checks.get(spec["type"]).run(spec, ctx)
    except Exception as exc:  # noqa: BLE001 - honesty rule: a crash is an error, never a pass
        res = CheckResult(
            spec["type"],
            "error",
            f"{type(exc).__name__}: {exc}",
            traceback.format_exc()[-EVIDENCE_LIMIT:],
        )
    res.reason, res.evidence = redact(res.reason), redact(res.evidence)
    return res


def evaluate(rules: list[dict], ctx: Context) -> list[RuleResult]:
    for r in rules:  # register every test target first so each runner executes once
        for c in r["checks"]:
            mod = checks.get(c["type"])
            if hasattr(mod, "register"):
                try:
                    mod.register(c, ctx)
                except Exception:  # noqa: BLE001,S112 - surfaces again (as ERROR) in run_check
                    continue
    out = []
    for r in rules:
        results = [run_check(c, r["id"], ctx) for c in r["checks"]]
        out.append(
            RuleResult(
                r["id"], r["area"], r["requirement"], r["severity"], rule_status(results), results
            )
        )
    return out


def _git_sha(root: Path) -> str | None:
    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
    return proc.stdout.strip() or None


def build_report(results: list[RuleResult], ctx: Context, started: float) -> dict[str, Any]:
    now = datetime.now(UTC)
    counts = Counter(r.status for r in results)
    musts = [r for r in results if r.severity == "must"]
    rules = []
    for r in results:
        d = r.to_dict()
        for c in d["checks"]:
            c["evidence"] = c["evidence"][-EVIDENCE_LIMIT:]
        rules.append(d)
    ci = os.environ.get("GITHUB_RUN_ID")
    return {
        "id": now.strftime("%Y%m%dT%H%M%SZ"),
        "at": now.isoformat(timespec="seconds"),
        "duration_s": round(time.monotonic() - started, 1),
        "git_sha": os.environ.get("GITHUB_SHA") or _git_sha(ctx.root),
        "ci_url": (
            f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
            f"{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/{ci}"
        )
        if ci
        else None,
        "bases": dict(ctx.bases),
        "local": ctx.local,
        "summary": {
            "total": len(results),
            **{s: counts.get(s, 0) for s in ("PASS", "FAIL", "ERROR", "MANUAL-PENDING")},
            "must_total": len(musts),
            "must_passed": sum(r.status == "PASS" for r in musts),
        },
        "exit_code": exit_code(results),
        "rules": rules,
    }


def write_report(report: dict, out_dir: Path, evidence_dir: Path) -> tuple[Path, Path]:
    from conformance.render import markdown

    out_dir.mkdir(parents=True, exist_ok=True)
    js, md = out_dir / f"{report['id']}.json", out_dir / f"{report['id']}.md"
    js.write_text(json.dumps(report, indent=2) + "\n")
    md.write_text(markdown(report))
    for r in report["rules"]:
        d = evidence_dir / r["id"]
        d.mkdir(parents=True, exist_ok=True)
        lines = [
            f"{r['id']} {r['status']} @ {report['at']} (git {report['git_sha']})",
            r["requirement"],
            "",
        ]
        for i, c in enumerate(r["checks"], 1):
            lines += [
                f"--- check {i}: {c['type']} → {c['status']}: {c['reason']}",
                c["evidence"],
                "",
            ]
        (d / "latest.txt").write_text("\n".join(lines))
    return js, md


def make_context(
    book: dict,
    *,
    api: str | None,
    web: str | None,
    local: bool,
    db_url: str | None,
    root: Path,
    confirmations: dict,
) -> Context:
    bases = {k: expand(v) for k, v in (book.get("bases") or {}).items()}
    if api:
        bases["api"] = api
    if web:
        bases["web"] = web
    if local:
        bases.setdefault("api", "")
        bases["api"] = bases["api"] or "http://127.0.0.1:8000"
        bases["web"] = bases.get("web") or "http://127.0.0.1:3000"
    return Context(
        root=root,
        bases=bases,
        db_url=db_url,
        local=local,
        defaults=book.get("defaults") or {},
        confirmations=confirmations,
    )
