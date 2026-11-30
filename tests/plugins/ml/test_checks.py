"""ml checks on a tiny hand-made parquet: NA rules, group handling, alignment, integrity."""

import httpx
import numpy as np
import pandas as pd
import pytest

from evalcore.models import Case, Observation, TargetConfig
from evalcore.plugin_api import CheckContext
from plugins.ml import checks, connector, dataset


def _frame(n_f=40, n_m=40, pos_f=10, pos_m=20) -> pd.DataFrame:
    rows = []
    for sex, n, pos in (("Female", n_f, pos_f), ("Male", n_m, pos_m)):
        for i in range(n):
            rows.append({"row_id": f"test:{len(rows)}", "age": 20 + i % 50, "sex": sex,
                         "y": int(i < pos)})  # fmt: skip
    return pd.DataFrame(rows)


def _ref(df, tmp_path, name):
    path = tmp_path / f"{name}.parquet"
    df.to_parquet(path, index=False)
    return {"path": str(path), "content_sha256": dataset.content_sha256(df), "rows": len(df)}


def _set(tmp_path, df, *, sensitive="sex", slices=None, batch=None):
    data = _ref(df, tmp_path, "eval")
    ref = _ref(df.assign(row_id=[f"train:{i}" for i in range(len(df))]), tmp_path, "ref")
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
    return [
        Case(
            id=f"b{i}",
            input={
                "data": data,
                "batch": {"start": s, "stop": min(s + size, len(df))},
                "config": cfg,
            },
        )  # fmt: skip
        for i, s in enumerate(range(0, len(df), size))
    ]


def _obs(cases, proba, t=0.5, sha="abc"):
    out = []
    for c in cases:
        b = dataset.batch(c.input)
        p = [proba[i] for i in range(c.input["batch"]["start"], c.input["batch"]["stop"])]
        out.append(Observation(output={"row_ids": b["row_id"].tolist(), "proba": p,
                   "label": [int(x >= t) for x in p], "model": "m", "model_sha256": sha,
                   "threshold": t}, latency_ms=1.0))  # fmt: skip
    return out


def ctx(name, cfg=None):
    return CheckContext(run_id="r1", check_name=name, threshold_cfg=cfg, seed=42)


def test_no_sensitive_attribute_is_na_never_zero(tmp_path):
    df = _frame()
    cases = _set(tmp_path, df, sensitive=None)
    obs = _obs(cases, df["y"].astype(float).tolist())
    for chk in (checks.equal_opportunity_gap, checks.selection_rate_ratio):
        v = chk.evaluate(cases, obs, ctx(chk.name, {"max": 0.1}))
        assert v.status == "na" and v.value is None
        assert "no sensitive attribute declared" in v.reason


def test_equal_opportunity_gap_hand_computed(tmp_path):
    df = _frame()  # Female: 10 positives, Male: 20 positives
    # predict 1 for every true positive, except half of the women's positives
    p = [1.0 if (y and not (s == "Female" and i % 2)) else 0.0
         for i, (y, s) in enumerate(zip(df["y"], df["sex"], strict=True))]  # fmt: skip
    cases = _set(tmp_path, df, batch=25)  # several batches: rows joined across cases
    v = checks.equal_opportunity_gap.evaluate(cases, _obs(cases, p), ctx("eog", {"max": 0.1}))
    assert v.value == pytest.approx(0.5)  # TPR Male 1.0 vs Female 0.5
    assert v.status == "fail" and "Female 0.500" in v.reason and "Male 1.000" in v.reason
    assert v.low_confidence  # groups of 40 rows (< 100)
    assert v.ci is not None and v.ci[0] <= 0.5 <= v.ci[1]


def test_group_with_zero_positives_is_named_and_gap_is_na(tmp_path):
    df = _frame(pos_f=0)  # no woman in the sample earns >50K
    cases = _set(tmp_path, df)
    v = checks.equal_opportunity_gap.evaluate(
        cases, _obs(cases, df["y"].astype(float).tolist()), ctx("eog", {"max": 0.1})
    )
    assert v.status == "na" and v.value is None
    assert "Female excluded (zero positives)" in v.reason


def test_small_group_excluded_but_others_measured(tmp_path):
    df = pd.concat([_frame(n_f=40, n_m=40), _frame(n_f=0, n_m=0)])
    tiny = pd.DataFrame([{"row_id": f"test:{80 + i}", "age": 30, "sex": "Other", "y": 1}
                         for i in range(5)])  # fmt: skip
    df = pd.concat([df, tiny], ignore_index=True)
    cases = _set(tmp_path, df)
    v = checks.selection_rate_ratio.evaluate(
        cases, _obs(cases, df["y"].astype(float).tolist()), ctx("srr", {"min": 0.8})
    )
    assert v.status in ("pass", "fail") and "Other excluded (fewer than 30 rows)" in v.reason
    assert v.value == pytest.approx((10 / 40) / (20 / 40))  # Female 0.25 vs Male 0.5


def test_performance_checks_match_metrics_and_bootstrap_is_seeded(tmp_path):
    df = _frame()
    rng = np.random.default_rng(0)
    p = np.clip(df["y"] * 0.6 + rng.uniform(0, 0.4, len(df)), 0, 1).tolist()
    cases = _set(tmp_path, df, batch=30)
    obs = _obs(cases, p)
    a = checks.auc.evaluate(cases, obs, ctx("auc", {"min": 0.9}))
    b = checks.auc.evaluate(cases, obs, ctx("auc", {"min": 0.9}))
    from plugins.ml import metrics

    assert a.value == pytest.approx(metrics.auc(p, df["y"].to_numpy()))
    assert a.ci == b.ci  # same seed, same CI
    e = checks.ece.evaluate(cases, obs, ctx("ece", {"max": 0.03}))
    assert "Brier" in e.reason and "→" in e.reason


def test_auc_one_class_is_na(tmp_path):
    df = _frame(pos_f=0, pos_m=0)
    cases = _set(tmp_path, df)
    v = checks.auc.evaluate(cases, _obs(cases, [0.1] * len(df)), ctx("auc", {"min": 0.9}))
    assert v.status == "na" and v.value is None


def test_misaligned_predictions_and_inconsistent_configs_raise(tmp_path):
    df = _frame()
    cases = _set(tmp_path, df, batch=40)
    obs = _obs(cases, [0.5] * len(df))
    obs[0].output["row_ids"] = list(reversed(obs[0].output["row_ids"]))
    with pytest.raises(ValueError, match="not aligned"):
        checks.auc.evaluate(cases, obs, ctx("auc", {"min": 0.9}))
    cases[1].input["config"] = {**cases[1].input["config"], "sensitive_attribute": None}
    with pytest.raises(ValueError, match="different configs"):
        checks.f1.evaluate(cases, _obs(cases, [0.5] * len(df)), ctx("f1", {"min": 0.5}))


def test_psi_identical_reference_is_stable_and_slices(tmp_path):
    df = _frame()
    slices = [{"name": "age>50", "column": "age", "op": ">", "value": 50},
              {"name": "age>500", "column": "age", "op": ">", "value": 500}]  # fmt: skip
    cases = _set(tmp_path, df, slices=slices)
    obs = _obs(cases, [0.5] * len(df))
    v = checks.max_psi.evaluate(cases, obs, ctx("max_psi", {"max": 0.1}))
    assert v.value == pytest.approx(0.0, abs=1e-9) and "(stable)" in v.reason
    s = checks.psi_slices.evaluate(cases, obs, ctx("psi_slices", {"max": 0.1}))
    assert "slice age>500: empty" in s.reason and "'age'" in s.reason
    assert s.value > 0.25  # age > 50 vs all ages: a major shift on 'age'
    none = checks.psi_slices.evaluate(_set(tmp_path, df), obs, ctx("psi_slices", {"max": 0.1}))
    assert none.status == "na"


def test_predictions_valid_and_consistent_model(tmp_path):
    df = _frame()
    cases = _set(tmp_path, df, batch=40)
    obs = _obs(cases, [0.7] * len(df))
    assert checks.predictions_valid.evaluate(cases[0], obs[0], ctx("pv")).status == "pass"
    obs[0].output["label"][0] = 0  # 0.7 >= 0.5 but labelled 0
    v = checks.predictions_valid.evaluate(cases[0], obs[0], ctx("pv"))
    assert v.status == "fail" and "1 labels disagree" in v.reason
    obs[1].output["model_sha256"] = "other"
    assert checks.consistent_model.evaluate(cases, obs, ctx("cm")).status == "fail"


def test_dataset_hash_mismatch_raises(tmp_path):
    df = _frame()
    ref = _ref(df, tmp_path, "x")
    with pytest.raises(dataset.DataMismatch, match="content sha256"):
        dataset.load({**ref, "content_sha256": "0" * 64})
    with pytest.raises(dataset.DataMismatch, match="rows"):
        dataset.load({**ref, "rows": 3})


def test_connector_never_sends_label_or_id_and_checks_counts(tmp_path, monkeypatch):
    df = _frame()
    case = _set(tmp_path, df, batch=10)[0]
    sent = {}

    def post(url, params=None, json=None, headers=None, timeout=None):
        sent.update(url=url, params=params, rows=json["rows"], ids=json["ids"])
        preds = [{"proba": 0.2, "label": 0, "id": i} for i in json["ids"]]
        body = {"model": "gbm", "model_sha256": "abc", "threshold": 0.5, "predictions": preds}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(connector, "post", post)
    o = connector.MlHttpConnector().invoke(case, TargetConfig(url="http://ml:8002?model=gbm"))
    assert sent["url"] == "http://ml:8002/predict" and sent["params"] == {"model": "gbm"}
    assert all("y" not in r and "row_id" not in r for r in sent["rows"])
    assert len(o.output["proba"]) == 10 and o.output["row_ids"][0] == "test:0"
    assert o.latency_ms is not None and o.latency_ms >= 0

    def short(url, **kw):
        body = {"model": "gbm", "model_sha256": "abc", "threshold": 0.5,
                "predictions": [{"proba": 0.2, "label": 0}]}  # fmt: skip
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(connector, "post", short)
    with pytest.raises(ValueError, match="sent 10 rows, got 1"):
        connector.MlHttpConnector().invoke(case, TargetConfig(url="http://ml:8002?model=gbm"))


def test_target_that_reorders_predictions_is_caught(tmp_path, monkeypatch):
    """Review R1: alignment is checked against ids the TARGET echoes, not the case's own."""
    df = _frame()
    cases = _set(tmp_path, df, batch=10)

    def shuffled(url, params=None, json=None, headers=None, timeout=None):
        preds = [{"proba": 0.2, "label": 0, "id": i} for i in reversed(json["ids"])]
        body = {"model": "gbm", "model_sha256": "abc", "threshold": 0.5, "predictions": preds}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(connector, "post", shuffled)
    obs = [connector.MlHttpConnector().invoke(c, TargetConfig(url="http://ml")) for c in cases]
    with pytest.raises(ValueError, match="not aligned"):
        checks.accuracy.evaluate(cases, obs, ctx("accuracy", {"min": 0.5}))


def test_target_that_does_not_echo_ids_is_refused(tmp_path, monkeypatch):
    case = _set(tmp_path, _frame(), batch=10)[0]

    def no_ids(url, params=None, json=None, headers=None, timeout=None):
        preds = [{"proba": 0.2, "label": 0}] * len(json["rows"])
        body = {"model": "gbm", "model_sha256": "abc", "threshold": 0.5, "predictions": preds}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(connector, "post", no_ids)
    with pytest.raises(ValueError, match="did not echo row ids"):
        connector.MlHttpConnector().invoke(case, TargetConfig(url="http://ml"))


def test_positive_label_of_the_wrong_type_is_an_error(tmp_path):
    df = _frame()
    cases = _set(tmp_path, df)
    for c in cases:
        c.input["config"]["positive_label"] = "1"  # int column: every row would be negative
    with pytest.raises(ValueError, match="cannot match"):
        checks.auc.evaluate(cases, _obs(cases, [0.5] * len(df)), ctx("auc", {"min": 0.9}))


@pytest.mark.parametrize("placeholder", ["?", "missing", ""])
def test_placeholder_sensitive_values_are_not_a_group(tmp_path, placeholder):
    df = pd.concat([_frame(), _frame(n_f=40, n_m=0, pos_f=10, pos_m=0)], ignore_index=True)
    df.loc[80:, "sex"] = placeholder
    df["row_id"] = [f"test:{i}" for i in range(len(df))]
    p = [float(y) if i < 80 else 0.0 for i, y in enumerate(df["y"])]  # placeholders: TPR 0
    cases = _set(tmp_path, df)
    v = checks.equal_opportunity_gap.evaluate(cases, _obs(cases, p), ctx("eog", {"max": 0.1}))
    assert v.value == pytest.approx(0.0)  # Female and Male only
    assert "40 rows with no 'sex' value excluded" in v.reason


# ---------------------------------------------------------------- structured data (report UI)
def test_ece_data_is_the_reliability_table_of_the_reason(tmp_path):
    df = _frame()
    cases = _set(tmp_path, df)
    p = [0.9 if y else 0.1 for y in df["y"]]  # two distinct scores → two bins
    e = checks.ece.evaluate(cases, _obs(cases, p), ctx("ece", {"max": 0.03}))
    rel = e.data["reliability"]
    assert sum(b["n"] for b in rel) == len(df)  # every row in exactly one bin
    assert [b["predicted"] for b in rel] == pytest.approx([0.1, 0.9])
    assert [b["observed"] for b in rel] == pytest.approx([0.0, 1.0])
    assert f"Brier {e.data['brier']:.4f}" in e.reason


def test_group_checks_carry_the_per_group_table(tmp_path):
    df = _frame()
    p = [1.0 if (y and not (s == "Female" and i % 2)) else 0.0
         for i, (y, s) in enumerate(zip(df["y"], df["sex"], strict=True))]  # fmt: skip
    cases = _set(tmp_path, df)
    v = checks.equal_opportunity_gap.evaluate(cases, _obs(cases, p), ctx("eog", {"max": 0.1}))
    rows = {g["group"]: g for g in v.data["groups"]}
    assert v.data["attribute"] == "sex"
    assert rows["Female"]["tpr"] == pytest.approx(0.5) and rows["Male"]["tpr"] == 1.0
    assert rows["Female"]["positives"] == 10 and rows["Male"]["n"] == 40
    s = checks.selection_rate_ratio.evaluate(cases, _obs(cases, p), ctx("srr", {"min": 0.8}))
    assert {g["group"] for g in s.data["groups"]} == {"Female", "Male"}


def test_psi_data_has_every_feature_with_its_band(tmp_path):
    df = _frame()
    slices = [{"name": "age>50", "column": "age", "op": ">", "value": 50},
              {"name": "age>500", "column": "age", "op": ">", "value": 500}]  # fmt: skip
    cases = _set(tmp_path, df, slices=slices)
    obs = _obs(cases, [0.5] * len(df))
    v = checks.max_psi.evaluate(cases, obs, ctx("max_psi", {"max": 0.1}))
    assert {f["band"] for f in v.data["features"]} == {"stable"}
    assert v.data["features"][0]["psi"] == pytest.approx(v.value)  # sorted worst first
    assert [b["name"] for b in v.data["bands"]] == ["stable", "moderate", "major"]
    assert v.data["bands"][-1]["below"] is None  # open-ended, JSON-safe (no inf)
    s = checks.psi_slices.evaluate(cases, obs, ctx("psi_slices", {"max": 0.1}))
    by = {x["slice"]: x for x in s.data["slices"]}
    assert by["age>500"] == {"slice": "age>500", "n": 0, "features": []}
    top = by["age>50"]["features"][0]
    assert top["feature"] == "age" and top["band"] == "major"
    assert top["psi"] == pytest.approx(s.value)


def test_na_group_check_carries_no_data(tmp_path):
    df = _frame(pos_f=0)
    cases = _set(tmp_path, df)
    v = checks.equal_opportunity_gap.evaluate(
        cases, _obs(cases, [0.5] * len(df)), ctx("eog", {"max": 0.1})
    )
    assert v.status == "na" and v.data is None
