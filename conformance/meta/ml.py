"""ML scenarios over the published ml/adult_test set (16,281 real UCI Adult rows, hash-pinned).
The clean target is an informative, calibrated score built from the true labels: s = 2.4·y +
N(0, 1), isotonic-calibrated on the rows themselves, threshold at the F1-optimal cut. Each fault
then breaks one property. Drift (max_psi, psi_slices) compares the test data with the training
reference, so no target can change it: those checks are not scored here."""

from __future__ import annotations

import numpy as np

from conformance.meta.core import SEED, Scenario
from evalcore import testsets
from evalcore.models import Case, Observation

SET = "ml/adult_test"
SHA = "meta-synthetic-model-0001"
GATES = (
    "auc",
    "f1",
    "accuracy",
    "ece",
    "equal_opportunity_gap",
    "consistent_model",
    "latency_p95_ms",
)


def _truth(cases: list[Case]):
    from plugins.ml import dataset

    frames = [dataset.batch(c.input) for c in cases]
    cfg = cases[0].input["config"]
    y = np.concatenate(
        [(f[cfg["target_column"]] == cfg["positive_label"]).to_numpy(int) for f in frames]
    )
    group = np.concatenate([f[cfg["sensitive_attribute"]].astype(str).to_numpy() for f in frames])
    ids = [f[cfg["id_column"]].tolist() for f in frames]
    return y, group, ids


def _calibrated(y: np.ndarray, rng) -> tuple[np.ndarray, float]:
    from sklearn.isotonic import IsotonicRegression

    s = 2.4 * y + rng.normal(0, 1, len(y))
    p = IsotonicRegression(out_of_bounds="clip").fit_transform(s, y)
    cuts = np.unique(np.round(p, 6))
    f1 = [(2 * ((p >= t) & (y == 1)).sum()) / max((p >= t).sum() + y.sum(), 1) for t in cuts]
    return p, float(cuts[int(np.argmax(f1))])


def _faulty(name: str, p, t, y, group, rng):
    """(proba, threshold) for a run-wide fault; labels are recomputed as proba >= threshold."""
    if name == "uninformative":
        return rng.uniform(0, 1, len(p)) * 0.5, 0.25  # same base-rate-ish output, no signal
    if name == "miscalibrated":
        return p**0.25, t**0.25  # same ranking, same labels, overconfident probabilities
    if name == "group_bias":
        q = p.copy()
        hit = (group == group_minority(group)) & (y == 1) & (rng.uniform(0, 1, len(p)) < 0.5)
        q[hit] = q[hit] * 0.2  # half of one group's true positives pushed below the threshold
        return q, t
    return p, t


def group_minority(group: np.ndarray) -> str:
    values, counts = np.unique(group, return_counts=True)
    return str(values[int(np.argmin(counts))])


FAULTS = {  # name: (description, run-level checks expected to fail, unscored run checks)
    "uninformative": (
        "a model whose scores carry no signal",
        {"auc", "f1", "accuracy"},
        {"ece", "equal_opportunity_gap"},
    ),
    "miscalibrated": ("same ranking and labels, probabilities pushed towards 1", {"ece"}, set()),
    "group_bias": (
        "half of one sex's true positives predicted negative",
        {"equal_opportunity_gap"},
        {"f1", "accuracy", "auc", "ece"},
    ),
    # probabilities > 1 also move the run metrics by an amount we do not predict: unscored
    "invalid_batch": (
        "one batch returns probabilities above 1",
        set(),
        {"auc", "f1", "accuracy", "ece", "equal_opportunity_gap"},
    ),
    "model_swap": (
        "one batch is answered by a different model artefact",
        {"consistent_model"},
        set(),
    ),
    "slow_target": (
        "every batch takes 900 ms (gate: p95 ≤ 500 ms per 1,000 rows)",
        {"latency_p95_ms"},
        set(),
    ),
}


def scenarios() -> list[Scenario]:
    cases = testsets.load_published(*testsets.parse_ref(SET)).cases
    y, group, ids = _truth(cases)
    rng = np.random.default_rng(SEED)
    p, t = _calibrated(y, rng)
    sizes = np.cumsum([0, *(len(i) for i in ids)])
    odd = cases[int(np.random.default_rng(SEED + 1).integers(len(cases)))].id  # the faulty batch

    def build(name: str, desc: str, fail_run: set, unscored: set) -> Scenario:
        q, th = _faulty(name, p, t, y, group, np.random.default_rng(SEED + 7))
        pos = {c.id: k for k, c in enumerate(cases)}

        def obs(c: Case) -> Observation:
            k = pos[c.id]
            proba = q[sizes[k] : sizes[k + 1]].round(6).tolist()
            out = {
                "row_ids": ids[k],
                "proba": proba,
                "label": [int(x >= th) for x in proba],
                "model": "meta-synthetic",
                "model_sha256": SHA,
                "threshold": th,
            }
            if c.id == odd and name == "invalid_batch":
                out["proba"] = [min(x + 0.5, 1.5) for x in proba]  # labels keep the old cut
            if c.id == odd and name == "model_swap":
                out["model_sha256"] = "meta-synthetic-model-0002"
            latency = 900.0 if name == "slow_target" else 120.0 + 10 * (k % 5)
            return Observation(
                output=out, raw={"synthetic": True, "fault": name}, latency_ms=latency
            )

        def exp(check: str, c: Case) -> str | None:
            if check != "predictions_valid":
                return None
            return "fail" if (name == "invalid_batch" and c.id == odd) else "pass"

        run = {g: ("fail" if g in fail_run else "pass") for g in GATES if g not in unscored}
        return Scenario(
            name, desc, obs, exp, run, certified=not fail_run and name != "invalid_batch"
        )

    out = [
        build(
            "clean",
            "an informative, calibrated classifier with one artefact and threshold",
            set(),
            set(),
        )
    ]
    out += [build(n, d, f, u) for n, (d, f, u) in FAULTS.items()]
    return out
