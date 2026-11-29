"""Thresholds YAML → per-check status → certified bool.

configs/thresholds/<plugin>.yaml:
    checks:
      <check_name>:
        min: 0.8            # value must be >= min                         (optional)
        max: 500            # value must be <= max                         (optional)
        min_pass_rate: 1.0  # case level: share of non-NA cases that pass  (default 1.0)
        required: true      # default true; non-required checks are shown, never block

Rules: NA is excluded from every aggregate; all-NA → NA; error counts as fail; a configured
check with no results fails; certified = no required check fails/errors and at least one
required check passes."""

import hashlib
import math
import os
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from pydantic import BaseModel, Field

from evalcore import stats
from evalcore.models import Verdict
from evalcore.testsets import canonical_json

ALLOWED_KEYS = {"min", "max", "min_pass_rate", "required"}
CONNECTOR_CHECK = "__connector__"  # pseudo-check recording connector failures
LOW_N = 30


class ThresholdError(ValueError):
    pass


# --------------------------------------------------------------------------- config
def default_path(plugin: str) -> Path:
    return Path(os.environ.get("EVAL_CONFIGS_DIR", "configs/thresholds")) / f"{plugin}.yaml"


def load_thresholds(path: Path) -> dict[str, dict[str, Any]]:
    path = Path(path)
    if not path.exists():
        raise ThresholdError(f"thresholds file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        raise ThresholdError(f"{path}: invalid YAML: {exc}") from exc
    checks = data.get("checks") if isinstance(data, dict) else None
    if not isinstance(checks, dict):
        raise ThresholdError(f"{path}: expected a top-level 'checks:' mapping")
    return {name: _validate(path, name, cfg) for name, cfg in checks.items()}


def _is_number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)


def _validate(path: Path, name: str, cfg: Any) -> dict[str, Any]:
    """Reject configs that could certify dishonestly (e.g. min_pass_rate: 0) or crash later."""
    cfg = {} if cfg is None else cfg
    where = f"{path}: check {name}"
    if not isinstance(cfg, dict):
        raise ThresholdError(f"{where}: expected a mapping like {{max: 500}}, got {cfg!r}")
    if bad := set(cfg) - ALLOWED_KEYS:
        raise ThresholdError(f"{where} has unknown keys {sorted(bad)}")
    for key in ("min", "max", "min_pass_rate"):
        if key in cfg and not _is_number(cfg[key]):
            raise ThresholdError(f"{where}: {key} must be a finite number, got {cfg[key]!r}")
    if "min_pass_rate" in cfg and not 0 < cfg["min_pass_rate"] <= 1:
        raise ThresholdError(
            f"{where}: min_pass_rate must be in (0, 1], got {cfg['min_pass_rate']}"
        )
    if "required" in cfg and not isinstance(cfg["required"], bool):
        raise ThresholdError(f"{where}: required must be true/false")
    if "min" in cfg and "max" in cfg and cfg["min"] > cfg["max"]:
        raise ThresholdError(f"{where}: min {cfg['min']} > max {cfg['max']}")
    return cfg


def config_hash(thresholds: dict[str, Any], extra: dict[str, Any] | None = None) -> str:
    payload = canonical_json({"thresholds": thresholds, **(extra or {})})
    return hashlib.sha256(payload.encode()).hexdigest()


# --------------------------------------------------------------------------- one value
def apply_threshold(
    value: float,
    cfg: dict[str, Any] | None,
    *,
    check_name: str,
    reason: str,
    evidence: str,
    ci: tuple[float, float] | None = None,
    n: int | None = None,
) -> Verdict:
    """Compare a value to min/max; the boundary (value == threshold) passes. Raises when no
    threshold is configured or the value is NaN/inf/None — never guesses."""
    lo, hi = (cfg or {}).get("min"), (cfg or {}).get("max")
    if lo is None and hi is None:
        raise ThresholdError(f"no min/max threshold configured for check {check_name!r}")
    if value is None or not math.isfinite(value):
        raise ThresholdError(f"check {check_name!r} produced a NaN/inf/None value: {value!r}")
    ok = (lo is None or value >= lo) and (hi is None or value <= hi)
    bounds = ([f">= {lo}"] if lo is not None else []) + ([f"<= {hi}"] if hi is not None else [])
    low_conf = (n is not None and n < LOW_N) or any(stats.ci_straddles(ci, t) for t in (lo, hi))
    full = f"{reason} [{value:.4g} {'meets' if ok else 'violates'} {' and '.join(bounds)}]"
    ctor = Verdict.passed if ok else Verdict.failed
    return ctor(full, evidence, value=float(value), ci=ci, low_confidence=low_conf)


# --------------------------------------------------------------------------- aggregate
class CheckSummary(BaseModel):
    name: str
    level: str
    required: bool
    status: str  # pass | fail | na | error
    reason: str
    value: float | None = None
    ci: tuple[float, float] | None = None
    n: int = 0  # applicable (non-NA) results
    counts: dict[str, int] = Field(default_factory=dict)
    low_confidence: bool = False
    # The threshold in force when this decision was made ({min, max, min_pass_rate}); None on
    # decisions recorded before it was stored. The report shows it, it never recomputes it.
    threshold: dict[str, Any] | None = None


def threshold_of(cfg: dict[str, Any], level: str) -> dict[str, Any]:
    """The threshold, saying which value each bound applies to.
    Run level: {min?, max?} on the check's value. Case level: {min_pass_rate} on the summary
    value (a pass rate) plus {per_case: {min?, max?}} applied to each case's own value.
    {} = recorded, no numeric bound; None on a CheckSummary = decided before recording."""
    bounds = {k: float(cfg[k]) for k in ("min", "max") if k in cfg}
    if level != "case":
        return bounds
    out: dict[str, Any] = {"min_pass_rate": float(cfg.get("min_pass_rate", 1.0))}
    if bounds:
        out["per_case"] = bounds
    return out


class Decision(BaseModel):
    certified: bool
    reason: str
    checks: list[CheckSummary]


def _counts(rows: list[Any]) -> dict[str, int]:
    return {s: sum(r.status == s for r in rows) for s in ("pass", "fail", "na", "error")}


def summarize_case_level(name: str, rows: list[Any], cfg: dict, seed: int) -> CheckSummary:
    counts = _counts(rows)
    applicable = [r for r in rows if r.status != "na"]  # NA excluded from the rate
    base = {
        "name": name,
        "level": "case",
        "required": cfg.get("required", True),
        "counts": counts,
        "threshold": threshold_of(cfg, "case"),
    }
    if not applicable:
        return CheckSummary(
            **base, status="na", reason=f"not applicable to any of {len(rows)} cases"
        )
    hits = np.array([r.status == "pass" for r in applicable], dtype=float)
    rate = float(hits.sum() / hits.size)
    need = float(cfg.get("min_pass_rate", 1.0))
    ci = stats.bootstrap_ci(hits, lambda a: a.sum() / a.size, seed=seed)
    if counts["error"]:
        status, why = "error", f"{counts['error']} case(s) errored (error counts as fail)"
    elif rate < need:
        status, why = "fail", f"pass rate {rate:.1%} < required {need:.0%}"
    else:
        status, why = "pass", f"pass rate {rate:.1%} >= required {need:.0%}"
    reason = f"{why}; {counts['pass']} pass, {counts['fail']} fail, {counts['na']} NA excluded"
    low = len(applicable) < LOW_N or stats.ci_straddles(ci, need)
    if status == "error":  # an error is not a measurement: no value, rate stays in the reason
        rate, ci = None, None
    return CheckSummary(
        **base,
        status=status,
        reason=reason,
        value=rate,
        ci=ci,
        n=len(applicable),
        low_confidence=low,
    )


def summarize_run_level(name: str, rows: list[Any], cfg: dict) -> CheckSummary:
    r = rows[-1]
    ci = (r.ci_low, r.ci_high) if r.ci_low is not None and r.ci_high is not None else None
    return CheckSummary(
        name=name,
        level="run",
        required=cfg.get("required", True),
        status=r.status,
        reason=r.reason,
        value=r.value,
        ci=ci,
        n=0 if r.status == "na" else 1,
        counts=_counts(rows),
        low_confidence=r.low_confidence,
        threshold=threshold_of(cfg, "run"),
    )


def decide(
    results: list[Any],
    thresholds: dict[str, dict[str, Any]],
    levels: dict[str, str],
    *,
    seed: int,
) -> Decision:
    """`results`: rows with check_name/status/value/ci_low/ci_high/low_confidence/reason.
    `levels`: every check that ran → 'case' | 'run'."""
    by_check: dict[str, list[Any]] = {}
    for r in results:
        by_check.setdefault(r.check_name, []).append(r)

    summaries: list[CheckSummary] = []
    if conn := by_check.get(CONNECTOR_CHECK):
        summaries.append(
            CheckSummary(
                name=CONNECTOR_CHECK,
                level="case",
                required=True,
                status="error",
                n=len(conn),
                counts=_counts(conn),
                reason=f"connector failed on {len(conn)} case(s)",
                threshold={},  # a pass/fail gate: any connector failure blocks
            )
        )
    for name in sorted(set(levels) | set(thresholds)):
        cfg, rows = thresholds.get(name, {}), by_check.get(name, [])
        level = levels.get(name, "?")  # "?": configured but never ran (no level known)
        if not rows:
            summaries.append(
                CheckSummary(
                    name=name,
                    level=level,
                    required=cfg.get("required", True),
                    status="fail",
                    reason="configured check produced no results (renamed or removed?)",
                    threshold=threshold_of(cfg, level),
                )
            )
        elif levels.get(name) == "run":
            summaries.append(summarize_run_level(name, rows, cfg))
        else:
            summaries.append(summarize_case_level(name, rows, cfg, seed))
    return Decision(**_certify(summaries), checks=summaries)


def _certify(summaries: list[CheckSummary]) -> dict[str, Any]:
    required = [s for s in summaries if s.required]
    if blocking := [s for s in required if s.status in ("fail", "error")]:
        names = ", ".join(f"{s.name} ({s.status})" for s in blocking)
        return {"certified": False, "reason": f"blocked by: {names}"}
    if not any(s.status == "pass" for s in required):
        return {"certified": False, "reason": "no required check passed (all NA or none required)"}
    n_na = sum(s.status == "na" for s in required)
    tail = f" ({n_na} NA, excluded)" if n_na else ""
    return {
        "certified": True,
        "reason": f"all {len(required) - n_na} applicable required checks pass{tail}",
    }
