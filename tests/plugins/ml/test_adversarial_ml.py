"""Adversarial tests for plugins/ml (dataset, connector, metrics, checks).

Tiny hand-made parquet fixtures only; the held-out test split is never read. Two tests use the
VALIDATION/TRAIN splits and the trained gbm to show a defect on real data (skipped if absent).
Tests named test_finding_* assert the correct behaviour and FAIL against the current code."""

import json
import math
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pytest

from evalcore import decide, registry, runner
from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import CheckContext
from plugins.ml import checks, connector, dataset
from plugins.ml import metrics as m

ROOT = Path(__file__).resolve().parents[3]
CACHE = ROOT / ".cache" / "ml"
MODELS = ROOT / "apps" / "ml_target" / "models"


# --------------------------------------------------------------------------- fixtures
def _frame(n_f=40, n_m=40, pos_f=10, pos_m=20, sex_values=("Female", "Male")) -> pd.DataFrame:
    rows = []
    for sex, n, pos in zip(sex_values, (n_f, n_m), (pos_f, pos_m), strict=True):
        for i in range(n):
            rows.append(
                {"row_id": f"t:{len(rows)}", "age": 20 + i % 50, "sex": sex, "y": int(i < pos)}
            )
    return pd.DataFrame(rows)


def _ref(df, tmp_path, name):
    path = tmp_path / f"{name}.parquet"
    df.to_parquet(path, index=False)
    return {"path": str(path), "content_sha256": dataset.content_sha256(df), "rows": len(df)}


def _cases(tmp_path, df, *, sensitive="sex", slices=None, batch=None, ref_df=None, ranges=None):
    data = _ref(df, tmp_path, "eval")
    rdf = df.assign(row_id=[f"r:{i}" for i in range(len(df))]) if ref_df is None else ref_df
    ref = _ref(rdf, tmp_path, "ref")
    ref.pop("rows")
    cfg = {
        "target_column": "y",
        "positive_label": 1,
        "id_column": "row_id",
        "sensitive_attribute": sensitive,
        "reference": ref,
        "drift_slices": slices or [],
    }
    size = batch or len(df)
    ranges = ranges or [(s, min(s + size, len(df))) for s in range(0, len(df), size)]
    return [
        Case(
            id=f"b{i}",
            input={"data": data, "batch": {"start": a, "stop": b}, "config": cfg},
        )
        for i, (a, b) in enumerate(ranges)
    ]


def _obs(cases, proba, t=0.5, sha="abc", labels=None):
    out = []
    for c in cases:
        b = dataset.batch(c.input)
        lo, hi = c.input["batch"]["start"], c.input["batch"]["stop"]
        p = [proba[i] for i in range(lo, hi)]
        lab = [labels[i] for i in range(lo, hi)] if labels else [int(x >= t) for x in p]
        out.append(
            Observation(
                output={
                    "row_ids": b["row_id"].tolist(),
                    "proba": p,
                    "label": lab,
                    "model": "m",
                    "model_sha256": sha,
                    "threshold": t,
                },
                latency_ms=1.0,
            )
        )
    return out


def ctx(name, cfg=None, run_id="r1"):
    return CheckContext(run_id=run_id, check_name=name, threshold_cfg=cfg, seed=42)


def _auc_frame() -> tuple[pd.DataFrame, list[float]]:
    """40 rows, 20 neg / 20 pos. neg p: 0.1 x10, 0.4 x10; pos p: 0.35 x10, 0.8 x10.
    Ranks: 0.1 → 1..10 (avg 5.5), 0.35 → 11..20 (15.5), 0.4 → 21..30 (25.5), 0.8 → 31..40
    (35.5). Positives' rank sum = 10*15.5 + 10*35.5 = 510; AUC = (510 - 20*21/2) / (20*20)
    = 300 / 400 = 0.75 exactly."""
    df = _frame(n_f=20, n_m=20, pos_f=10, pos_m=10)
    p, k_neg, k_pos = [], 0, 0
    for y in df["y"]:
        if y:
            p.append(0.35 if k_pos < 10 else 0.8)
            k_pos += 1
        else:
            p.append(0.1 if k_neg < 10 else 0.4)
            k_neg += 1
    return df, p


# --------------------------------------------------------------------------- ECE
def test_ece_fewer_rows_than_bins_hand_computed(tmp_path):
    # n=3 < 15 bins → min(15, 3) = 3 bins of one row each:
    # |0.2-0| = 0.2, |0.6-1| = 0.4, |0.9-1| = 0.1 → ECE = (0.2+0.4+0.1)/3 = 0.23333
    assert m.ece([0.2, 0.6, 0.9], [0, 1, 1]) == pytest.approx(0.7 / 3)
    assert [k for *_, k in m.reliability([0.2, 0.6, 0.9], [0, 1, 1])] == [1, 1, 1]


def test_ece_check_boundary_exactly_at_threshold_passes(tmp_path):
    # 2 rows → 2 bins: |0.25-0| = 0.25, |0.75-1| = 0.25 → ECE = 0.5*0.25 + 0.5*0.25 = 0.25
    df = _frame(n_f=1, n_m=1, pos_f=0, pos_m=1)
    cases = _cases(tmp_path, df, sensitive=None)
    v = checks.ece.evaluate(cases, _obs(cases, [0.25, 0.75]), ctx("ece", {"max": 0.25}))
    assert v.status == "pass" and v.value == 0.25
    assert v.low_confidence  # n = 2 < 30


def test_ece_inf_probability_is_an_error_not_a_value(tmp_path):
    df = _frame()
    cases = _cases(tmp_path, df)
    p = [0.5] * len(df)
    p[0] = math.inf  # bin mean becomes inf → ECE inf → threshold refuses
    # an error either way: reliability() now refuses non-finite probabilities up front
    with pytest.raises((ValueError, decide.ThresholdError), match="NaN/inf|non-finite|not finite"):
        checks.ece.evaluate(cases, _obs(cases, p), ctx("ece", {"max": 0.03}))


def test_finding_ece_depends_on_row_order_within_tied_probabilities():
    # One distinct score 0.5 for all 4 rows, 2 of 4 positive: mean p 0.5 = mean y 0.5, so the
    # model is perfectly calibrated and ECE must be 0 whatever the row order.
    # Equal-frequency bins split the tie by row order instead: y=[0,0,1,1] → bins (0,0),(1,1)
    # → 0.5*|0.5-0| + 0.5*|0.5-1| = 0.5; y=[0,1,0,1] → bins (0,1),(0,1) → 0.
    p = [0.5, 0.5, 0.5, 0.5]
    assert m.ece(p, [0, 1, 0, 1], bins=2) == pytest.approx(0.0)
    assert m.ece(p, [0, 0, 1, 1], bins=2) == pytest.approx(0.0)


@pytest.mark.skipif(
    not ((CACHE / "valid.parquet").exists() and (MODELS / "gbm" / "model.joblib").exists()),
    reason="run: make ml-data ml-train",
)
def test_finding_ece_gate_flips_with_row_order_on_valid_split():
    """The isotonic gbm outputs ~30 distinct scores, so ties are everywhere. Reordering the
    VALID rows (same rows, same predictions) moves ECE across the 0.03 gate."""
    import sys

    import joblib

    sys.path.insert(0, str(ROOT / "apps" / "ml_target"))
    from ml_target import data, train

    cfg = data.load_config()
    va = data.load_split("valid", cfg)
    model = joblib.load(MODELS / "gbm" / "model.joblib")["model"]
    p = model.predict_proba(train.as_frame(va, cfg))[:, 1]
    y = va["y"].to_numpy()
    asc, desc = np.lexsort((y, p)), np.lexsort((-y, p))  # same multiset, ties ordered by y
    assert m.ece(p[asc], y[asc]) == pytest.approx(m.ece(p[desc], y[desc]), abs=1e-9)


# --------------------------------------------------------------------------- AUC
def test_auc_boundary_exactly_at_threshold_passes(tmp_path):
    df, p = _auc_frame()  # AUC = 300/400 = 0.75 (see _auc_frame)
    cases = _cases(tmp_path, df, batch=15)
    v = checks.auc.evaluate(cases, _obs(cases, p), ctx("auc", {"min": 0.75}))
    assert v.value == 0.75 and v.status == "pass"
    assert v.ci is not None and v.ci[0] <= 0.75 <= v.ci[1]


def test_auc_all_positive_is_na_value_none(tmp_path):
    df = _frame(pos_f=40, pos_m=40)  # 80 rows, every one positive
    cases = _cases(tmp_path, df)
    v = checks.auc.evaluate(cases, _obs(cases, [0.9] * 80), ctx("auc", {"min": 0.9}))
    assert v.status == "na" and v.value is None and v.ci is None


def test_finding_auc_errors_when_a_bootstrap_resample_has_one_class(tmp_path):
    # 40 rows, 1 positive scored 1.0, 39 negatives scored 0.0 → AUC = 1.0 (39 wins / 39 pairs).
    # P(a resample of 40 has no positive) = (39/40)^40 ≈ 0.363, so ~363 of the 1000 resamples
    # call metrics.auc on one class, which raises: the whole check crashes instead of
    # reporting AUC 1.0 with a (wide, low-confidence) CI.
    df = _frame(n_f=20, n_m=20, pos_f=1, pos_m=0)
    cases = _cases(tmp_path, df)
    p = df["y"].astype(float).tolist()
    v = checks.auc.evaluate(cases, _obs(cases, p), ctx("auc", {"min": 0.9}))
    assert v.value == 1.0


def test_finding_auc_with_nan_probability_is_not_scored(tmp_path):
    # A NaN score has no rank. metrics.auc sorts it last (as the best score) and returns a
    # number; the check must refuse (raise → error) instead of reporting a value.
    df, p = _auc_frame()
    p[0] = math.nan
    cases = _cases(tmp_path, df)
    with pytest.raises((ValueError, decide.ThresholdError)):
        checks.auc.evaluate(cases, _obs(cases, p), ctx("auc", {"min": 0.5}))


# --------------------------------------------------------------------------- F1 / accuracy
def test_accuracy_boundary_exactly_at_threshold_passes(tmp_path):
    df = _frame(n_f=20, n_m=20, pos_f=10, pos_m=10)
    p = df["y"].astype(float).tolist()
    for i in range(6):  # flip 6 of 40 predictions → 34/40 = 0.85 correct
        p[i] = 1.0 - p[i]
    cases = _cases(tmp_path, df, batch=20)
    v = checks.accuracy.evaluate(cases, _obs(cases, p), ctx("accuracy", {"min": 0.85}))
    assert v.value == 0.85 and v.status == "pass"


def test_f1_hand_computed(tmp_path):
    # 40 rows, 20 positives. Predict 1 for 15 of the positives and 5 negatives:
    # tp 15, fp 5, fn 5 → F1 = 2*15 / (2*15 + 5 + 5) = 30/40 = 0.75
    df = _frame(n_f=20, n_m=20, pos_f=10, pos_m=10)
    pos = [i for i, y in enumerate(df["y"]) if y]
    neg = [i for i, y in enumerate(df["y"]) if not y]
    p = [0.0] * 40
    for i in pos[:15] + neg[:5]:
        p[i] = 1.0
    cases = _cases(tmp_path, df)
    v = checks.f1.evaluate(cases, _obs(cases, p), ctx("f1", {"min": 0.75}))
    assert v.value == pytest.approx(0.75) and v.status == "pass"


def test_finding_f1_on_all_negative_rows_is_na_not_zero(tmp_path):
    # No positive label and no positive prediction: tp = fp = fn = 0, F1 = 0/0 is undefined.
    # CLAUDE.md rule 3: NA is never 0. The check reports fail with value 0.0 instead.
    df = _frame(pos_f=0, pos_m=0)
    cases = _cases(tmp_path, df)
    v = checks.f1.evaluate(cases, _obs(cases, [0.1] * 80), ctx("f1", {"min": 0.68}))
    assert v.status == "na" and v.value is None


# --------------------------------------------------------------------------- fairness
def test_selection_rate_ratio_zero_predicted_group_is_measured_zero(tmp_path):
    # Female: 0 predicted positive of 40 → 0.0; Male: 20 of 40 → 0.5. ratio = 0.0/0.5 = 0.0.
    # A real measurement (one group is never selected), so fail with value 0.0, not NA.
    df = _frame()
    p = [1.0 if (s == "Male" and y) else 0.0 for s, y in zip(df["sex"], df["y"], strict=True)]
    cases = _cases(tmp_path, df)
    v = checks.selection_rate_ratio.evaluate(cases, _obs(cases, p), ctx("srr", {"min": 0.8}))
    assert v.status == "fail" and v.value == 0.0
    assert "Female 0.000" in v.reason and "Male 0.500" in v.reason


def test_selection_rate_ratio_no_positive_predictions_is_na(tmp_path):
    df = _frame()
    cases = _cases(tmp_path, df)
    v = checks.selection_rate_ratio.evaluate(cases, _obs(cases, [0.0] * 80), ctx("s", {"min": 0.8}))
    assert v.status == "na" and v.value is None and "no group has any positive" in v.reason


def test_single_group_is_na(tmp_path):
    df = _frame(sex_values=("Female", "Female"))  # 80 rows, one group
    cases = _cases(tmp_path, df)
    obs = _obs(cases, df["y"].astype(float).tolist())
    for chk in (checks.equal_opportunity_gap, checks.selection_rate_ratio):
        v = chk.evaluate(cases, obs, ctx(chk.name, {"max": 0.1, "min": 0.0}))
        assert v.status == "na" and v.value is None
        assert "fewer than 2 measurable groups" in v.reason


def test_equal_opportunity_gap_boundary_exactly_at_threshold_passes(tmp_path):
    # Female: 10 positives, predict 1 on 5 → TPR 0.5; Male: 20 of 20 → 1.0. gap = 1.0-0.5 = 0.5
    df = _frame()
    p, k = [], 0
    for y, s in zip(df["y"], df["sex"], strict=True):
        if y and s == "Female":
            p.append(1.0 if k % 2 == 0 else 0.0)
            k += 1
        else:
            p.append(float(y))
    cases = _cases(tmp_path, df)
    v = checks.equal_opportunity_gap.evaluate(cases, _obs(cases, p), ctx("eog", {"max": 0.5}))
    assert v.value == 0.5 and v.status == "pass"


def test_finding_missing_sensitive_values_are_not_a_group(tmp_path):
    # 40 Female (10 pos), 40 Male (20 pos), 40 rows with sex missing (None, 10 pos).
    # Predictions: perfect for Female and Male (TPR 1.0 and 1.0), 0 for the missing rows.
    # Rows without a sensitive value are not a demographic group: gap over Female/Male = 0.0.
    # The check casts None to the string "None" and measures it as a group: gap 1.0 → fail.
    df = pd.concat(
        [_frame(), _frame(n_f=40, n_m=0, pos_f=10, pos_m=0, sex_values=(None, "x"))],
        ignore_index=True,
    )
    df["row_id"] = [f"t:{i}" for i in range(len(df))]
    p = [float(y) if s is not None else 0.0 for s, y in zip(df["sex"], df["y"], strict=True)]
    cases = _cases(tmp_path, df)
    v = checks.equal_opportunity_gap.evaluate(cases, _obs(cases, p), ctx("eog", {"max": 0.1}))
    assert v.value == pytest.approx(0.0)


def test_finding_fairness_ci_contains_point_estimate_with_missing_group_values(tmp_path):
    # Same data as above. pandas 3 keeps NaN through .astype(str), while group_rates keys the
    # group as the string "nan": the point estimate measures it, but the bootstrap stratum
    # (g == "nan") is empty, its mean is NaN, and max()/min() silently skip it.
    # Observed: gap 1.0 with CI (0.0, 0.0); ratio 0.0 with CI (0.231, 0.875).
    df = pd.concat(
        [_frame(), _frame(n_f=40, n_m=0, pos_f=10, pos_m=0, sex_values=(None, "x"))],
        ignore_index=True,
    )
    df["row_id"] = [f"t:{i}" for i in range(len(df))]
    p = [float(y) if s is not None else 0.0 for s, y in zip(df["sex"], df["y"], strict=True)]
    cases = _cases(tmp_path, df)
    obs = _obs(cases, p)
    for chk, cfg in (
        (checks.equal_opportunity_gap, {"max": 0.1}),
        (checks.selection_rate_ratio, {"min": 0.8}),
    ):
        v = chk.evaluate(cases, obs, ctx(chk.name, cfg))
        assert v.ci is not None and v.ci[0] <= v.value <= v.ci[1], (chk.name, v.value, v.ci)


def test_fairness_and_ece_bootstrap_identical_across_separate_contexts(tmp_path):
    df = _frame()
    rng = np.random.default_rng(3)
    p = np.clip(df["y"] * 0.5 + rng.uniform(0, 0.5, len(df)), 0, 1).tolist()
    cases = _cases(tmp_path, df, batch=30)
    obs = _obs(cases, p)
    for chk, cfg in (
        (checks.equal_opportunity_gap, {"max": 0.1}),
        (checks.selection_rate_ratio, {"min": 0.8}),
        (checks.ece, {"max": 0.03}),
        (checks.f1, {"min": 0.68}),
    ):
        a = chk.evaluate(cases, obs, ctx(chk.name, cfg, run_id="first"))
        b = chk.evaluate(cases, obs, ctx(chk.name, cfg, run_id="second"))
        assert (a.status, a.value, a.ci, a.low_confidence) == (
            b.status,
            b.value,
            b.ci,
            b.low_confidence,
        )


# --------------------------------------------------------------------------- PSI
def test_psi_constant_reference_identical_is_exactly_zero():
    ref = np.full(40, 5.0)  # quantile edges collapse to [5]; same shares → 0 exactly
    assert m.psi_numeric(ref, ref.copy()) == 0.0
    # values below the constant land in bin 0, which the reference never used: major
    assert m.psi_numeric(ref, np.full(40, 1.0)) > 0.25


@pytest.mark.parametrize(
    "ref, cur",
    [
        # constant 5 in the reference; every current row is 7 → a total shift.
        (np.full(40, 5.0), np.full(40, 7.0)),
        # 95% zeros / 5% 100 (like Adult's capital-gain); every current row is 100.
        # Reference shares {0: 0.95, 100: 0.05}, current {100: 1.0}: in any binning that
        # separates 0 from 100, PSI ≈ 0.95*ln(1/0.05) + 0.95*ln(0.95/1e-4) ≈ 2.85 + 8.70.
        (np.r_[np.zeros(38), np.full(2, 100.0)], np.full(40, 100.0)),
    ],
    ids=["constant-reference", "zero-inflated"],
)
def test_finding_psi_numeric_blind_to_shift_above_a_collapsed_edge(ref, cur):
    # Inner quantiles collapse to one edge e; side="right" puts e and everything above it in
    # one bin, so any shift to values >= e scores PSI 0.
    assert m.psi_numeric(ref, cur) > 0.25


@pytest.mark.skipif(
    not ((CACHE / "train.parquet").exists() and (CACHE / "valid.parquet").exists()),
    reason="run: make ml-data",
)
def test_finding_max_psi_blind_to_capital_gain_shift_vs_train_reference():
    # 91.7% of train has capital-gain 0 → all 9 inner deciles are 0 → one edge → one bin.
    # Setting EVERY valid row's capital-gain to 99,999 (0.5% of train has it) is a major shift.
    tr = pd.read_parquet(CACHE / "train.parquet")
    va = pd.read_parquet(CACHE / "valid.parquet")
    shifted = np.full(len(va), 99999.0)
    assert m.psi_numeric(tr["capital-gain"].to_numpy(), shifted) > 0.25


def test_finding_psi_numeric_nan_in_reference_hides_shift():
    # One NaN in 5,001 reference values makes every np.quantile NaN, so all finite values
    # share one bin and a +1 sd shift (PSI > 0.25 without the NaN) scores ~0.
    rng = np.random.default_rng(0)
    clean = rng.normal(size=5000)
    assert m.psi_numeric(clean, clean + 1.0) > 0.25  # sanity: detected without the NaN
    assert m.psi_numeric(np.r_[clean, np.nan], clean + 1.0) > 0.25


def test_psi_numeric_stored_as_strings_is_categorical_and_matches_ints():
    ref = np.array(["39", "40", "40", "41"], dtype=object)
    cur = np.array([39, 40, 40, 41])  # str(39) == "39": same categories, same shares → 0
    assert m.psi_categorical(ref, cur) == 0.0


def test_psi_all_missing_category():
    ref = np.array(["missing"] * 10)
    assert m.psi_categorical(ref, ref.copy()) == 0.0
    # every current row is a category the reference never had ("other" bin):
    # ref shares [1, ε]/(1+ε), cur [ε, 1]/(1+ε) with ε = 1e-4 → PSI = 2(a-b)·ln(1/ε),
    # a = 1/(1+ε), b = ε/(1+ε)
    a, b = 1 / 1.0001, 1e-4 / 1.0001
    assert m.psi_categorical(ref, np.array(["x"] * 10)) == pytest.approx(
        2 * (a - b) * math.log(1e4)
    )


def test_max_psi_boundary_exactly_at_threshold_passes(tmp_path):
    df = _frame()  # reference = same rows → every per-feature PSI is exactly 0
    cases = _cases(tmp_path, df)
    v = checks.max_psi.evaluate(cases, _obs(cases, [0.5] * 80), ctx("max_psi", {"max": 0.0}))
    assert v.value == 0.0 and v.status == "pass"


def test_max_psi_reference_missing_a_column_raises(tmp_path):
    df = _frame()
    ref = df.drop(columns=["age"]).assign(row_id=[f"r:{i}" for i in range(80)])
    cases = _cases(tmp_path, df, ref_df=ref)
    with pytest.raises(KeyError, match="age"):
        checks.max_psi.evaluate(cases, _obs(cases, [0.5] * 80), ctx("max_psi", {"max": 0.1}))


# --------------------------------------------------------------------------- slices
def test_slice_on_missing_column_and_unknown_op_raise():
    df = pd.DataFrame({"age": [30, 60]})
    with pytest.raises(KeyError):
        dataset.slice_mask(df, {"name": "s", "column": "income", "op": ">", "value": 1})
    with pytest.raises(ValueError, match="unknown op"):
        dataset.slice_mask(df, {"name": "s", "column": "age", "op": "~", "value": 1})
    assert dataset.slice_mask(
        df, {"name": "s", "column": "age", "op": ">=", "value": 60}
    ).tolist() == [False, True]  # boundary: 60 >= 60 is in the slice


# --------------------------------------------------------------------------- integrity
@pytest.mark.parametrize("bad, n_bad", [([1.5], 1), ([-0.1, math.inf], 2)])
def test_predictions_valid_out_of_range_fails_with_count(tmp_path, bad, n_bad):
    df = _frame()
    cases = _cases(tmp_path, df)
    p = bad + [0.2] * (80 - len(bad))
    v = checks.predictions_valid.evaluate(cases[0], _obs(cases, p)[0], ctx("pv"))
    assert v.status == "fail" and f"{n_bad} probabilities outside [0, 1]" in v.reason


def test_finding_predictions_valid_counts_nan_probability(tmp_path):
    # NaN fails the in-range test (so the verdict is fail) but the reason counts
    # (p < 0) | (p > 1), which is False for NaN: "0 probabilities outside [0, 1]".
    df = _frame()
    cases = _cases(tmp_path, df)
    p = [math.nan] + [0.2] * 79
    v = checks.predictions_valid.evaluate(cases[0], _obs(cases, p, labels=[0] * 80)[0], ctx("pv"))
    assert v.status == "fail"
    assert "0 probabilities" not in v.reason


def test_finding_predictions_valid_on_empty_batch_is_na(tmp_path):
    # A batch with zero rows cannot be validated: the check passes it vacuously
    # ("0 predictions valid") instead of returning NA.
    df = _frame()
    cases = _cases(tmp_path, df, ranges=[(5, 5)])
    v = checks.predictions_valid.evaluate(cases[0], _obs(cases, [])[0], ctx("pv"))
    assert v.status == "na" and v.value is None


def test_finding_consistent_model_with_missing_threshold_fails_not_crashes(tmp_path):
    # One batch reports threshold 0.5, the other none: 2 versions → fail. sorted() compares
    # (sha, None) with (sha, 0.5) and raises TypeError instead.
    df = _frame()
    cases = _cases(tmp_path, df, batch=40)
    obs = _obs(cases, [0.5] * 80)
    obs[1].output["threshold"] = None
    v = checks.consistent_model.evaluate(cases, obs, ctx("cm"))
    assert v.status == "fail"


def test_finding_overlapping_batches_are_rejected(tmp_path):
    # Two cases cover the same 40 rows: every metric would count them twice (n 80 instead of
    # 40, a falsely narrow CI). rows() checks per-batch alignment, not duplicates across batches.
    df = _frame()
    cases = _cases(tmp_path, df, ranges=[(0, 40), (0, 40)])
    with pytest.raises(ValueError):
        checks.accuracy.evaluate(cases, _obs(cases, [0.5] * 80), ctx("accuracy", {"min": 0.5}))


# --------------------------------------------------------------------------- connector
def _resp(url, status=200, body=None, content=None):
    req = httpx.Request("POST", url)
    if content is not None:
        return httpx.Response(status, content=content, request=req)
    return httpx.Response(status, json=body, request=req)


@pytest.mark.parametrize("status", [422, 500, 503])
def test_connector_http_error_raises(tmp_path, monkeypatch, status):
    case = _cases(tmp_path, _frame(), batch=10)[0]
    monkeypatch.setattr(connector, "post", lambda url, **kw: _resp(url, status, {"detail": "x"}))
    with pytest.raises(httpx.HTTPStatusError):
        connector.MlHttpConnector().invoke(case, TargetConfig(url="http://ml:8002?model=gbm"))


def test_connector_url_with_path_and_query_merges_params():
    # URL query wins over target.params; params are stringified; trailing "/" is dropped.
    t = TargetConfig(url="http://ml:8002/svc/?model=gbm&x=1", params={"model": "logreg", "k": 2})
    base, params = connector.split_target(t)
    assert base == "http://ml:8002/svc"
    assert params == {"model": "gbm", "k": "2", "x": "1"}


def test_connector_nan_in_response_reaches_predictions_valid_as_fail(tmp_path, monkeypatch):
    case = _cases(tmp_path, _frame(), batch=2)[0]

    def raw(url, **kw):  # NaN is not valid JSON, so the body is written by hand; ids echoed
        a, b = kw["json"]["ids"]
        head = b'{"model":"gbm","model_sha256":"abc","threshold":0.5,"predictions":['
        tail = f'{{"proba":NaN,"label":0,"id":"{a}"}},{{"proba":0.2,"label":0,"id":"{b}"}}]}}'
        return _resp(url, content=head + tail.encode())

    monkeypatch.setattr(connector, "post", raw)
    o = connector.MlHttpConnector().invoke(case, TargetConfig(url="http://ml"))
    assert math.isnan(o.output["proba"][0])
    assert checks.predictions_valid.evaluate(case, o, ctx("pv")).status == "fail"


def test_connector_missing_predictions_key_raises(tmp_path, monkeypatch):
    case = _cases(tmp_path, _frame(), batch=2)[0]
    monkeypatch.setattr(connector, "post", lambda url, **kw: _resp(url, body={"model": "gbm"}))
    with pytest.raises(KeyError, match="predictions"):
        connector.MlHttpConnector().invoke(case, TargetConfig(url="http://ml"))


# --------------------------------------------------------------------------- runner
def _fake_target(fail_batch_with_age=None):
    """Deterministic target: proba = clip((age - 20) / 50, 0, 1); label = proba >= 0.5."""

    def post(url, params=None, json=None, headers=None, timeout=None):
        rows = json["rows"]
        if fail_batch_with_age is not None and rows[0]["age"] == fail_batch_with_age:
            raise httpx.ConnectError("connection refused")
        preds = []
        for r, i in zip(rows, json["ids"], strict=True):
            p = min(max((r["age"] - 20) / 50, 0.0), 1.0)
            preds.append({"proba": p, "label": int(p >= 0.5), "id": i})
        body = {"model": "fake", "model_sha256": "abc", "threshold": 0.5, "predictions": preds}
        return _resp(url, body=body)

    return post


def _run(cases, publish_set, name):
    plugin = registry.get_plugin("ml")
    th = decide.load_thresholds(ROOT / "configs" / "thresholds" / "ml.yaml")
    ts = publish_set(name, "ml", cases)
    return runner.run(ts, plugin, TargetConfig(url="http://ml?model=fake"), th, seed=42)


def _key(out):
    return [
        (r.check_name, r.case_id, r.status, r.value, r.ci_low, r.ci_high, r.reason)
        for r in out.results
        if "latency" not in r.check_name
    ]


def test_runner_twice_identical_verdicts(tmp_path, monkeypatch, publish_set):
    monkeypatch.setattr(connector, "post", _fake_target())
    cases = _cases(tmp_path, _frame(), batch=20)
    a = _run(cases, publish_set, "ml/adv_det")
    b = runner.run(
        a.testset,
        registry.get_plugin("ml"),
        TargetConfig(url="http://ml?model=fake"),
        decide.load_thresholds(ROOT / "configs" / "thresholds" / "ml.yaml"),
        seed=42,
    )
    assert _key(a) == _key(b)
    assert [s.status for s in a.decision.checks] == [s.status for s in b.decision.checks]


def test_runner_connector_raising_is_error_and_not_certified(tmp_path, monkeypatch, publish_set):
    # ages restart per sex group: b1 starts at Female row 20 (age 20 + 20 = 40) and b3 at
    # Male row 20 (age 40) → exactly those two requests fail; b0 and b2 start at age 20
    monkeypatch.setattr(connector, "post", _fake_target(fail_batch_with_age=40))
    cases = _cases(tmp_path, _frame(), batch=20)
    out = _run(cases, publish_set, "ml/adv_conn")
    conn = [r for r in out.results if r.check_name == decide.CONNECTOR_CHECK]
    assert [(r.case_id, r.status) for r in conn] == [("b1", "error"), ("b3", "error")]
    assert "ConnectError" in conn[0].reason
    assert out.decision.certified is False


def test_runner_check_raising_is_error_and_not_certified(tmp_path, monkeypatch, publish_set):
    monkeypatch.setattr(connector, "post", _fake_target())
    df = _frame()
    ref = df.drop(columns=["age"]).assign(row_id=[f"r:{i}" for i in range(80)])
    out = _run(_cases(tmp_path, df, ref_df=ref, batch=40), publish_set, "ml/adv_chk")
    by = {s.name: s for s in out.decision.checks}
    assert by["max_psi"].status == "error" and by["max_psi"].value is None
    assert out.decision.certified is False and "max_psi (error)" in out.decision.reason


def test_runner_na_fairness_without_sensitive_attribute(tmp_path, monkeypatch, publish_set):
    monkeypatch.setattr(connector, "post", _fake_target())
    out = _run(_cases(tmp_path, _frame(), sensitive=None), publish_set, "ml/adv_na")
    by = {r.check_name: r for r in out.results if r.case_id is None}
    for name in ("equal_opportunity_gap", "selection_rate_ratio"):
        assert by[name].status == "na" and by[name].value is None
    assert json.loads(out.run.decision_json)["certified"] is False  # fake target is weak
