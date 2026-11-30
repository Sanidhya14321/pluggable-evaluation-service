"""Human output: the grouped terminal table, the Markdown report, and the report diff."""

from __future__ import annotations

from itertools import groupby

ICON = {"PASS": "✅", "FAIL": "❌", "ERROR": "💥", "MANUAL-PENDING": "⏳"}


def _by_area(rules):
    key = lambda r: r["area"]  # noqa: E731
    return groupby(sorted(rules, key=key), key=key)


def table(report: dict) -> str:
    lines = []
    for area, rules in _by_area(report["rules"]):
        lines.append(f"\n{area}")
        for r in rules:
            reason = "" if r["status"] == "PASS" else f"  — {r['reason'][:150]}"
            lines.append(
                f"  {r['status']:<15}{r['id']:<5} {r['severity']:<6} "
                f"{r['requirement'][:70]}{reason}"
            )
    s = report["summary"]
    lines.append(
        f"\n{s['PASS']}/{s['total']} rules pass · must {s['must_passed']}/"
        f"{s['must_total']} · FAIL {s['FAIL']} · ERROR {s['ERROR']} · "
        f"MANUAL-PENDING {s['MANUAL-PENDING']} · exit {report['exit_code']}"
    )
    return "\n".join(lines)


def markdown(report: dict) -> str:
    s = report["summary"]
    out = [
        f"# Conformance report {report['id']}",
        "",
        f"- git `{report['git_sha']}` · {report['at']} · {'local' if report['local'] else 'live'}"
        f" · api {report['bases'].get('api') or '—'} · web {report['bases'].get('web') or '—'}",
        f"- **{s['PASS']}/{s['total']} rules pass**, must {s['must_passed']}/{s['must_total']},"
        f" exit code {report['exit_code']}",
        "",
    ]
    for area, rules in _by_area(report["rules"]):
        out += [f"## {area}", "", "| | id | sev | requirement | reason |", "|---|---|---|---|---|"]
        for r in rules:
            reason = "" if r["status"] == "PASS" else r["reason"].replace("|", "\\|")[:300]
            out.append(
                f"| {ICON[r['status']]} {r['status']} | {r['id']} | {r['severity']} | "
                f"{r['requirement'].replace('|', '/')} | {reason} |"
            )
        out.append("")
    return "\n".join(out)


def diff(a: dict, b: dict) -> list[str]:
    """What changed from report a to report b, one line per rule that moved."""
    old = {r["id"]: r for r in a["rules"]}
    new = {r["id"]: r for r in b["rules"]}
    lines = []
    for rid in sorted(old.keys() | new.keys(), key=lambda x: (len(x), x)):
        o, n = old.get(rid), new.get(rid)
        if o is None:
            lines.append(f"+ {rid} new rule: {n['status']}")
        elif n is None:
            lines.append(f"- {rid} removed (was {o['status']})")
        elif o["status"] != n["status"]:
            why = "" if n["status"] == "PASS" else f" — {n['reason'][:150]}"
            lines.append(f"~ {rid} {o['status']} → {n['status']}{why}")
    sa, sb = a["summary"], b["summary"]
    lines.append(
        f"pass {sa['PASS']}/{sa['total']} → {sb['PASS']}/{sb['total']}; "
        f"must {sa['must_passed']}/{sa['must_total']} → "
        f"{sb['must_passed']}/{sb['must_total']}"
    )
    return lines
