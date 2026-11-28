import math

import numpy as np
import pytest

from evalcore import stats


def test_p50_p95_hand_checked():
    xs = [10, 20, 30, 40, 1000]
    # linear interpolation, rank = p/100 * (n-1), n=5
    # p50: 0.50*4 = 2.0 → x[2] = 30
    # p95: 0.95*4 = 3.8 → x[3] + 0.8*(x[4]-x[3]) = 40 + 0.8*960 = 808
    # (the mean would be 220 — which is exactly why we never report it)
    p = stats.percentiles(xs, [50, 95])
    assert p[50] == pytest.approx(30.0)
    assert p[95] == pytest.approx(808.0)


def test_percentiles_order_independent():
    assert stats.percentiles([1000, 10, 40, 30, 20]) == stats.percentiles([10, 20, 30, 40, 1000])


def test_empty_returns_none_not_zero():
    assert stats.percentiles([]) is None


def test_nan_raises():
    with pytest.raises(ValueError):
        stats.percentiles([1.0, math.nan])


def test_bootstrap_is_seeded_and_brackets_point():
    data = np.array([1, 0, 1, 1, 0, 1, 1, 1, 0, 1] * 5, dtype=float)  # rate 0.7

    def rate(a):
        return a.sum() / a.size

    a = stats.bootstrap_ci(data, rate, seed=42)
    assert a == stats.bootstrap_ci(data, rate, seed=42)
    assert a != stats.bootstrap_ci(data, rate, seed=7)
    assert a[0] < 0.7 < a[1]


def test_bootstrap_empty_raises():
    with pytest.raises(ValueError):
        stats.bootstrap_ci([], np.sum, seed=1)


def test_ci_straddles():
    assert stats.ci_straddles((0.6, 0.9), 0.8)
    assert not stats.ci_straddles((0.81, 0.9), 0.8)
    assert not stats.ci_straddles((0.6, 0.8), 0.8)  # touching the edge is not straddling
    assert not stats.ci_straddles(None, 0.8)
