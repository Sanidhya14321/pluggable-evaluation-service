"""Shared math only: percentiles (p50/p95) and seeded bootstrap confidence intervals.

There is deliberately no average-latency helper: latency is reported as p50/p95 only."""

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

BOOTSTRAP_N = 1000


def percentiles(xs: Sequence[float], ps: Sequence[float] = (50, 95)) -> dict[float, float] | None:
    """Linear-interpolated percentiles, or None for an empty sample (never an invented 0).
    Raises on NaN, so a broken measurement surfaces as an error."""
    arr = np.asarray(list(xs), dtype=float)
    if arr.size == 0:
        return None
    if np.isnan(arr).any():
        raise ValueError("sample contains NaN")
    return {p: float(np.percentile(arr, p)) for p in ps}


def bootstrap_ci(
    data: Sequence[Any],
    stat_fn: Callable[[np.ndarray], float],
    *,
    seed: int,
    n_boot: int = BOOTSTRAP_N,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Percentile bootstrap CI of `stat_fn` over rows of `data`, resampled with replacement."""
    arr = np.asarray(data)
    if len(arr) == 0:
        raise ValueError("bootstrap of an empty sample is undefined")
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    samples = np.array([stat_fn(arr[i]) for i in idx], dtype=float)
    lo, hi = np.percentile(samples, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return float(lo), float(hi)


def ci_straddles(ci: tuple[float, float] | None, threshold: float | None) -> bool:
    """True when the threshold lies strictly inside the CI — the verdict could flip."""
    if ci is None or threshold is None:
        return False
    return ci[0] < threshold < ci[1]
