"""Hand-computed fixtures for plugins/ml/metrics.py."""

import math

import numpy as np
import pytest

from plugins.ml import metrics as m


def test_auc_hand_computed():
    # positives 0.35, 0.8 vs negatives 0.1, 0.4: (0.35>0.1) (0.35<0.4) (0.8>0.1) (0.8>0.4) → 3/4
    assert m.auc([0.1, 0.4, 0.35, 0.8], [0, 0, 1, 1]) == pytest.approx(0.75)


def test_auc_ties_count_half_and_one_class_is_undefined():
    assert m.auc([0.5, 0.5], [0, 1]) == pytest.approx(0.5)
    assert m.auc([0.2, 0.5, 0.5, 0.9], [0, 0, 1, 1]) == pytest.approx((1 + 0.5 + 1 + 1) / 4)
    with pytest.raises(ValueError, match="single class"):
        m.auc([0.1, 0.9], [1, 1])


def test_f1_accuracy_brier():
    y, yhat = [1, 1, 0, 0], [1, 0, 1, 0]  # tp 1, fp 1, fn 1 → F1 = 2/(2+1+1)
    assert m.f1(y, yhat) == pytest.approx(0.5)
    assert m.accuracy(y, yhat) == pytest.approx(0.5)
    assert m.f1([0, 0], [0, 0]) == 0.0  # no positives anywhere: defined as 0, not a crash
    assert m.brier([0.0, 1.0], [0, 0]) == pytest.approx(0.5)


def test_ece_two_equal_frequency_bins():
    p, y = [0.1, 0.2, 0.7, 0.9], [0, 1, 1, 1]
    # bin 1: mean p 0.15, mean y 0.5 → 0.35; bin 2: mean p 0.8, mean y 1 → 0.2; each weight 1/2
    assert m.ece(p, y, bins=2) == pytest.approx(0.5 * 0.35 + 0.5 * 0.2)
    assert m.reliability(p, y, bins=2) == [
        (pytest.approx(0.15), 0.5, 2),
        (pytest.approx(0.8), 1.0, 2),
    ]
    assert m.ece([0.0, 1.0], [0, 1], bins=2) == 0.0  # perfectly calibrated


def test_psi_categorical_hand_computed_and_unseen_category():
    ref, cur = np.array(list("aabb")), np.array(list("aaab"))
    # shares a 0.5→0.75, b 0.5→0.25 (the "other" bin is ε on both sides, contributing ~0)
    expected = 0.25 * math.log(1.5) + (-0.25) * math.log(0.5)
    assert m.psi_categorical(ref, cur) == pytest.approx(expected, abs=1e-3)
    unseen = m.psi_categorical(np.array(list("aa")), np.array(list("ac")))
    assert unseen > 4 and m.band(unseen) == "major"  # a new category is a big shift, not ignored


def test_psi_numeric_identical_and_shifted():
    rng = np.random.default_rng(0)
    ref = rng.normal(size=5000)
    assert m.psi_numeric(ref, ref.copy()) == pytest.approx(0.0, abs=1e-9)
    assert m.psi_numeric(ref, ref + 1.0) > 0.25
    zeros = np.r_[np.zeros(900), np.arange(1, 101)]  # mostly-zero column: edges collapse
    assert m.psi_numeric(zeros, zeros.copy()) == pytest.approx(0.0, abs=1e-9)


def test_bands():
    assert [m.band(x) for x in (0.05, 0.1, 0.24, 0.25, 0.9)] == [
        "stable", "moderate", "moderate", "major", "major",
    ]  # fmt: skip


def test_group_rates_and_zero_positive_group():
    g = np.array(["F", "F", "F", "M", "M"])
    y = np.array([1, 0, 0, 0, 0])
    yhat = np.array([1, 1, 0, 1, 0])
    t = m.group_rates(g, y, yhat)
    assert t["F"] == {"n": 3, "positives": 1, "selection_rate": pytest.approx(2 / 3), "tpr": 1.0}
    assert t["M"]["tpr"] is None and t["M"]["selection_rate"] == 0.5  # no positives: undefined


def test_stratified_bootstrap_is_seeded_and_keeps_strata_sizes():
    strata = [np.array([0, 1, 1, 1]), np.array([0, 0, 1])]

    def stat(s):
        assert [len(x) for x in s] == [4, 3]
        return s[0].mean() - s[1].mean()

    a = m.stratified_bootstrap(strata, stat, seed=42, n=200)
    assert a == m.stratified_bootstrap(strata, stat, seed=42, n=200)
    assert a != m.stratified_bootstrap(strata, stat, seed=7, n=200)
