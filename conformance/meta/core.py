"""Run scenarios through the real runner and score every verdict against its expectation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from evalcore import decide, registry, runner, stats, testsets
from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import Plugin

SEED = 42
CONNECTOR = "__connector__"


@dataclass
class Scenario:
    name: str
    description: str
    observe: Callable[[Case], Observation]  # the synthetic target's answer for one case
    expect_case: Callable[[str, Case], str | None]  # expected status, or None = not scored
    expect_run: dict[str, str] = field(default_factory=dict)  # run-level check → status
    certified: bool = False


class SynthConnector:
    name = "meta-synthetic"

    def __init__(self, scenario: Scenario):
        self.scenario = scenario

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        return self.scenario.observe(case)


def run_scenario(plugin_name: str, set_ref: str, sc: Scenario) -> dict:
    real = registry.get_plugin(plugin_name)
    synth = Plugin(
        name=real.name, version=real.version, connector=SynthConnector(sc), checks=real.checks
    )
    name, version = testsets.parse_ref(set_ref)
    ts = testsets.load_published(name, version)
    th = decide.load_thresholds(decide.default_path(plugin_name))
    target = TargetConfig(url="synthetic://meta", version=f"meta:{sc.name}")
    out = runner.run(ts, synth, target, th, seed=SEED)
    cases = {c.id: c for c in ts.cases}
    rows = []
    for r in out.results:
        if r.check_name == CONNECTOR:
            continue
        if r.level == "case":
            want = sc.expect_case(r.check_name, cases[r.case_id])
        else:
            want = sc.expect_run.get(r.check_name)
        if want is not None:
            got = "fail" if r.status == "error" else r.status  # error counts as fail (rule 4)
            rows.append(
                {
                    "check": r.check_name,
                    "level": r.level,
                    "case": r.case_id,
                    "expected": want,
                    "got": got,
                    "errored": r.status == "error",
                }
            )
    return {
        "scenario": sc.name,
        "description": sc.description,
        "certified_expected": sc.certified,
        "certified_got": bool(out.run.certified),
        "rows": rows,
    }


def _rate(hits: list[int], seed: int) -> dict:
    """k/n with a 95% CI; low_confidence when n < 30 (CLAUDE.md rule 8).

    0 < k < n: seeded percentile bootstrap (n = 1000). At k = n (or 0) every resample is
    identical, so the bootstrap collapses to [1, 1] and claims certainty that 8/8 does not
    have; there the exact Clopper-Pearson bound is used instead: (alpha/2)^(1/n) for k = n."""
    n = len(hits)
    if n == 0:
        return {
            "value": None,
            "k": 0,
            "n": 0,
            "ci": None,
            "ci_method": None,
            "low_confidence": True,
        }
    k = int(sum(hits))
    if 0 < k < n:
        ci, method = stats.bootstrap_ci(np.asarray(hits, float), np.mean, seed=seed), "bootstrap"
    else:
        edge = 0.025 ** (1 / n)
        ci, method = ((edge, 1.0) if k == n else (0.0, 1 - edge)), "clopper-pearson"
    return {
        "value": k / n,
        "k": k,
        "n": n,
        "ci": [round(ci[0], 4), round(ci[1], 4)],
        "ci_method": method,
        "low_confidence": n < 30,
    }


def score(rows: list[dict], seed: int = SEED) -> dict:
    """sensitivity: expected fail → fail; specificity: expected pass → pass;
    na_accuracy: expected na → na; agreement: every scored verdict matched."""
    by = defaultdict(list)
    for r in rows:
        by[r["expected"]].append(int(r["got"] == r["expected"]))
    return {
        "sensitivity": _rate(by["fail"], seed),
        "specificity": _rate(by["pass"], seed),
        "na_accuracy": _rate(by["na"], seed),
        "agreement": _rate([int(r["got"] == r["expected"]) for r in rows], seed),
        "false_passes": sum(r["expected"] == "fail" and r["got"] == "pass" for r in rows),
        "false_alarms": sum(r["expected"] == "pass" and r["got"] == "fail" for r in rows),
    }


def mismatches(rows: list[dict], scenario: str, limit: int = 20) -> list[dict]:
    bad = [r | {"scenario": scenario} for r in rows if r["got"] != r["expected"]]
    return bad[:limit]
