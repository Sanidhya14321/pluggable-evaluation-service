"""Pure numpy metrics for the ml checks. No sklearn: every function has a hand-computed test.

auc         Mann–Whitney with average ranks for ties; undefined (ValueError) with one class
f1/accuracy on the target's own labels (its validation-chosen threshold)
ece         equal-frequency bins over a stable sort by p: Σ n_b/N · |mean p − mean y|
brier       mean (p − y)²
psi         Σ (cur − ref) · ln(cur / ref), ε-smoothed shares; numeric: reference quantile
            bins (duplicate edges collapsed); categorical: one bin per reference category
            plus "other" for categories the reference never had"""

from collections.abc import Callable

import numpy as np

EPS = 1e-4
BANDS = ((0.1, "stable"), (0.25, "moderate"), (np.inf, "major"))


def auc(p: np.ndarray, y: np.ndarray) -> float:
    p, y = np.asarray(p, float), np.asarray(y, int)
    n_pos, n_neg = int(y.sum()), int(len(y) - y.sum())
    if n_pos == 0 or n_neg == 0:
        raise ValueError("AUC is undefined with a single class")
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    sp = p[order]
    i = 0
    while i < len(sp):  # average rank over each run of tied scores
        j = i
        while j + 1 < len(sp) and sp[j + 1] == sp[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def f1(y: np.ndarray, yhat: np.ndarray) -> float:
    y, yhat = np.asarray(y, int), np.asarray(yhat, int)
    tp = int(((y == 1) & (yhat == 1)).sum())
    denom = 2 * tp + int(((y == 0) & (yhat == 1)).sum()) + int(((y == 1) & (yhat == 0)).sum())
    return 0.0 if denom == 0 else 2 * tp / denom


def accuracy(y: np.ndarray, yhat: np.ndarray) -> float:
    return float((np.asarray(y) == np.asarray(yhat)).mean())


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


def reliability(p: np.ndarray, y: np.ndarray, bins: int = 15) -> list[tuple[float, float, int]]:
    """(mean p, mean y, n) per equal-frequency bin, lowest p first."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    order = np.argsort(p, kind="mergesort")
    return [
        (float(p[idx].mean()), float(y[idx].mean()), len(idx))
        for idx in np.array_split(order, min(bins, len(p)))
        if len(idx)
    ]


def ece(p: np.ndarray, y: np.ndarray, bins: int = 15) -> float:
    pts = reliability(p, y, bins)
    n = sum(k for *_, k in pts)
    return float(sum(k / n * abs(mp - my) for mp, my, k in pts))


def band(x: float) -> str:
    return next(name for limit, name in BANDS if x < limit)


def _shares(counts: np.ndarray) -> np.ndarray:
    s = counts / max(counts.sum(), 1)
    s = np.clip(s, EPS, None)
    return s / s.sum()


def psi_numeric(ref: np.ndarray, cur: np.ndarray, bins: int = 10) -> float:
    ref, cur = np.asarray(ref, float), np.asarray(cur, float)
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)[1:-1]))
    r = np.bincount(np.searchsorted(edges, ref, side="right"), minlength=len(edges) + 1)
    c = np.bincount(np.searchsorted(edges, cur, side="right"), minlength=len(edges) + 1)
    rs, cs = _shares(r), _shares(c)
    return float(np.sum((cs - rs) * np.log(cs / rs)))


def psi_categorical(ref: np.ndarray, cur: np.ndarray) -> float:
    cats = sorted(set(map(str, ref)))
    idx = {c: i for i, c in enumerate(cats)}
    other = len(cats)  # categories the reference never had
    r = np.bincount([idx[str(v)] for v in ref], minlength=other + 1)
    c = np.bincount([idx.get(str(v), other) for v in cur], minlength=other + 1)
    rs, cs = _shares(r), _shares(c)
    return float(np.sum((cs - rs) * np.log(cs / rs)))


def group_rates(groups: np.ndarray, y: np.ndarray, yhat: np.ndarray) -> dict[str, dict]:
    """Per group: n, positives, selection rate (share predicted 1), TPR (None if no positives)."""
    out = {}
    for g in sorted(set(map(str, groups))):
        m = np.asarray([str(x) == g for x in groups])
        pos = m & (np.asarray(y) == 1)
        out[g] = {
            "n": int(m.sum()),
            "positives": int(pos.sum()),
            "selection_rate": float(np.asarray(yhat)[m].mean()),
            "tpr": float(np.asarray(yhat)[pos].mean()) if pos.any() else None,
        }
    return out


def stratified_bootstrap(
    strata: list[np.ndarray], stat: Callable[[list[np.ndarray]], float], *, seed: int, n: int = 1000
) -> tuple[float, float]:
    """95% percentile CI of stat(resampled strata), resampling WITHIN each stratum (seeded), so
    every stratum keeps its size: a group with positives always keeps positives."""
    rng = np.random.default_rng(seed)
    samples = [stat([s[rng.integers(0, len(s), len(s))] for s in strata]) for _ in range(n)]
    lo, hi = np.percentile(samples, [2.5, 97.5])
    return float(lo), float(hi)
