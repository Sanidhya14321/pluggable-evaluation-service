"""run: the latest stored run for a component (plugin) meets expectations.

Filters: component (plugin, or "*" for every plugin), testset, target_label (substring of
target_version or target_url). Expectations (all optional, all must hold):
  certified: bool            checks_present: [..]          ci: true (for checks_present)
  status: {check: na|pass..} na_for: {where, checks}       raw_has: [dotted, "a[].b"]
  llm_model: non-null        reason_matches: {check: re}   identical_reruns: true
  exists_certified / exists_not_certified: true  (over every matching run, not just the latest)
  ignore_checks: regex       (identical_reruns only: e.g. timing checks)"""

from __future__ import annotations

import json
import re

from conformance.checks import db
from conformance.checks.testset import MISSING, _where, dotted
from conformance.model import CheckResult

T = "run"
RUNS = (
    "SELECT id, plugin, testset_name, testset_version, testset_checksum, target_url, "
    "target_version, config_hash, certified, llm_model, started_at FROM run "
    "WHERE finished_at IS NOT NULL ORDER BY started_at DESC"
)


def _runs(spec, ctx) -> list[dict]:
    rows = db.query(ctx.database_url(), RUNS)
    comp, label = spec.get("component", "*"), spec.get("target_label")
    rows = [r for r in rows if comp == "*" or r["plugin"] == comp]
    if ts := spec.get("testset"):
        rows = [r for r in rows if r["testset_name"] == ts]
    if label:
        rows = [r for r in rows if label in (r["target_version"] or "") + (r["target_url"] or "")]
    if not rows:
        raise LookupError(
            f"no finished run stored for component={comp} testset="
            f"{spec.get('testset', '*')} label={label or '*'}"
        )
    return rows


def _results(ctx, run_id: str) -> list[dict]:
    return db.query(
        ctx.database_url(),
        "SELECT check_name, level, case_id, status, reason, "
        "value, ci_low, ci_high, raw_json FROM result WHERE run_id = :r",
        {"r": run_id},
    )


def has_path(obj, path: str) -> bool:
    head, sep, rest = path.partition("[].")
    val = dotted(obj, head)
    if not sep:
        return val is not MISSING and val is not None
    return isinstance(val, list) and bool(val) and all(has_path(v, rest) for v in val)


def _raw_missing(results, paths) -> list[str]:
    raws = [json.loads(r["raw_json"]) for r in results if r["raw_json"]]
    if not raws:
        return ["no case-level raw observation stored"]
    obs = raws[0]
    scopes = [obs, obs.get("output") or {}, obs.get("raw") or {}]
    return [p for p in paths if not any(has_path(s, p) for s in scopes if isinstance(s, dict))]


def _cases(ctx, run) -> dict[str, dict]:
    rows = db.query(
        ctx.database_url(),
        "SELECT body_json FROM testset WHERE name = :n AND version = :v",
        {"n": run["testset_name"], "v": run["testset_version"]},
    )
    if not rows:
        raise LookupError(f"{run['testset_name']}@v{run['testset_version']} not stored")
    return {c["id"]: c for c in json.loads(rows[0]["body_json"])["cases"]}


def _signature(results, ignore: str | None) -> set[tuple]:
    return {
        (r["check_name"], r["case_id"], r["status"])
        for r in results
        if not (ignore and re.search(ignore, r["check_name"]))
    }


def _reruns(spec, ctx, runs) -> list[str]:
    """Per plugin: the newest pair of runs on identical inputs must give identical verdicts."""
    out, by_plugin = [], {}
    down = {
        x["run_id"]
        for x in db.query(
            ctx.database_url(),
            "SELECT DISTINCT run_id FROM result "
            "WHERE check_name = '__connector__' AND status = 'error'",
        )
    }  # the target was down for some case: an outage, not a rerun of the same inputs
    for r in runs:
        if r["id"] not in down:
            by_plugin.setdefault(r["plugin"], []).append(r)
    skipped = sorted({r["plugin"] for r in runs if r["id"] in down})
    for plugin, rs in sorted(by_plugin.items()):
        key = lambda r: (r["testset_checksum"], r["target_version"], r["config_hash"])  # noqa: E731
        groups = {}
        for r in rs:
            groups.setdefault(key(r), []).append(r)
        pair = next(
            (g[:2] for g in groups.values() if len(g) >= 2 and g[0]["target_version"]), None
        )
        if not pair:
            note = " (runs with target-down errors excluded)" if plugin in skipped else ""
            out.append(f"{plugin}: no two runs on identical inputs stored{note}")
            continue
        a, b = (_signature(_results(ctx, r["id"]), spec.get("ignore_checks")) for r in pair)
        if not (a or b):  # two empty runs compare equal but prove nothing
            out.append(f"{plugin}: runs {pair[0]['id']} and {pair[1]['id']} stored no verdicts")
        elif a != b:
            diff = sorted(a ^ b)[:3]
            out.append(
                f"{plugin}: runs {pair[0]['id']} and {pair[1]['id']} differ on "
                f"{len(a ^ b)} verdicts, e.g. {diff}"
            )
    return out


def problems(spec, ctx, runs) -> list[str]:
    exp, latest = spec.get("expect", {}), runs[0]
    out, ref = [], f"run {latest['id']} ({latest['plugin']}/{latest['testset_name']})"
    if exp.get("identical_reruns"):
        out += _reruns(spec, ctx, runs)
    if exp.get("exists_certified") and not any(r["certified"] for r in runs):
        out.append("no certified run stored")
    if exp.get("exists_not_certified") and not any(
        r["certified"] is False or r["certified"] == 0 for r in runs
    ):
        out.append("no not-certified run stored")
    if "certified" in exp and bool(latest["certified"]) != exp["certified"]:
        out.append(f"{ref} certified={bool(latest['certified'])}, expected {exp['certified']}")
    if exp.get("llm_model") == "non-null" and not latest["llm_model"]:
        out.append(f"{ref} has no llm_model recorded")
    needs_results = {
        "checks_present",
        "status",
        "na_for",
        "raw_has",
        "reason_matches",
        "reasons_match_all",
    } & set(exp)
    if not needs_results:
        return out
    res = _results(ctx, latest["id"])
    names = {r["check_name"] for r in res}
    for c in exp.get("checks_present", []):
        if c not in names:
            out.append(f"{ref} has no check '{c}' (has {sorted(names)[:12]})")
        elif exp.get("ci") and not any(
            r["ci_low"] is not None for r in res if r["check_name"] == c and r["level"] == "run"
        ):
            out.append(f"{ref}: '{c}' has no confidence interval")
    for c, want in (exp.get("status") or {}).items():
        got = {r["status"] for r in res if r["check_name"] == c}
        if got != {want}:
            out.append(f"{ref}: '{c}' statuses {sorted(got) or 'absent'}, expected only {want}")
    if na := exp.get("na_for"):
        cases = _cases(ctx, latest)
        judged = [
            r
            for r in res
            if r["check_name"] in na["checks"]
            and r["case_id"] in cases
            and _where(cases[r["case_id"]], na["where"])
        ]
        if not judged:  # zero results is not "every one is na": nothing was proven
            out.append(f"{ref}: no {na['checks']} results on cases where {na['where']}")
        if bad := next((r for r in judged if r["status"] != "na"), None):
            out.append(f"{ref}: {bad['check_name']} on {bad['case_id']} is {bad['status']}, not na")
    if paths := exp.get("raw_has"):
        missing = _raw_missing([r for r in res if r["level"] == "case"], paths)
        out += [f"{ref}: raw observation lacks {m}" for m in missing]
    for c, pat in (exp.get("reason_matches") or {}).items():
        if not any(re.search(pat, r["reason"]) for r in res if r["check_name"] == c):
            out.append(f"{ref}: no '{c}' reason matches /{pat}/")
    if every := exp.get("reasons_match_all"):  # e.g. every failing case reason names a doc
        pool = [
            r
            for r in res
            if r["check_name"] in every["checks"] and r["status"] == every.get("status", "fail")
        ]
        bad = [r for r in pool if not re.search(every["pattern"], r["reason"])]
        if not pool:
            out.append(f"{ref}: no {every.get('status', 'fail')} results for {every['checks']}")
        elif bad:
            out.append(
                f"{ref}: {len(bad)}/{len(pool)} reasons lack /{every['pattern']}/, e.g. "
                f"{bad[0]['case_id']}: {bad[0]['reason'][:120]}"
            )
    return out


def run(spec, ctx) -> CheckResult:
    runs = _runs(spec, ctx)
    found = problems(spec, ctx, runs)
    if found:
        return CheckResult.bad(T, found[0], "\n".join(found))
    r = runs[0]
    return CheckResult.ok(
        T,
        f"latest run {r['id']} ({r['plugin']}/{r['testset_name']}, "
        f"{r['started_at']}) meets expectations ({len(runs)} matching runs)",
    )
