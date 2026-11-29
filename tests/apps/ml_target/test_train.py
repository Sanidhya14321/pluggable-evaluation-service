"""Step 2: thresholds chosen on validation, no test rows, reproducible artefacts."""

import json
import shutil

import joblib
import numpy as np
import pandas as pd
import pytest

from ml_target import data, train

CFG = data.load_config()
HAVE_DATA = (CFG["out_dir"] / "manifest.json").exists()
needs_data = pytest.mark.skipif(not HAVE_DATA, reason="run: make ml-data")


def test_f1_threshold_hand_computed():
    y = np.array([0, 0, 1, 1, 1])
    p = np.array([0.1, 0.6, 0.4, 0.7, 0.9])
    # t=0.4 → predict [0,1,1,1,1]: tp 3, fp 1, fn 0 → F1 = 6/7 ≈ 0.857
    # t=0.6 → [0,1,0,1,1]: tp 2, fp 1, fn 1 → 0.667; t=0.7 → tp 2, fp 0, fn 1 → 0.8
    assert train.f1_threshold(y, p) == 0.4


def test_f1_threshold_ties_go_to_the_higher_cutoff():
    y = np.array([1, 0, 1])
    p = np.array([0.9, 0.5, 0.5])  # t=0.5: tp 2 fp 1 → 0.8; t=0.9: tp 1 fn 1 → 0.667
    assert train.f1_threshold(y, p) == 0.5
    assert train.f1_threshold(np.array([1, 1]), np.array([0.3, 0.3])) == 0.3


def test_test_rows_are_rejected():
    ok = pd.DataFrame({"row_id": ["train:1", "train:2"]})
    train.assert_no_test_rows(ok)
    with pytest.raises(AssertionError, match="held-out test rows"):
        train.assert_no_test_rows(ok, pd.DataFrame({"row_id": ["train:3", "test:7"]}))


def test_best_rounds_stops_at_lowest_valid_loss():
    class Staged:
        def staged_predict_proba(self, x):
            for p in (0.6, 0.7, 0.8, 0.7, 0.6, 0.55, 0.5):  # loss is lowest at round 3
                yield np.array([[1 - p, p]] * len(x))

    rounds, loss = train.best_rounds(Staged(), [0, 0], np.array([1, 1]), patience=2)
    assert rounds == 3 and loss == pytest.approx(-np.log(0.8))


@needs_data
def test_training_never_needs_the_test_split_and_is_reproducible(tmp_path):
    out = tmp_path / "ml"
    shutil.copytree(CFG["out_dir"], out)
    (out / "test.parquet").unlink()  # training must not need (or read) the held-out file
    cfg = {**CFG, "out_dir": out, "models_dir": tmp_path / "m1"}
    grid = {"learning_rate": [0.1], "max_leaf_nodes": [15], "l2_regularization": [0.0]}
    small = {"gbm_grid": grid, "logreg_c": [1.0], "max_iter": 20}
    a = train.train(cfg, **small)
    b = train.train({**cfg, "models_dir": tmp_path / "m2"}, **small)
    for name in ("gbm", "logreg"):
        assert a[name]["model_sha256"] == b[name]["model_sha256"]
        assert a[name]["threshold"] == b[name]["threshold"]
        meta = json.loads((tmp_path / "m1" / name / "metadata.json").read_text())
        assert {"sex", "race"}.isdisjoint(meta["features"])
        assert meta["threshold_rule"] == "maximises F1 on the validation split"
        assert (
            meta["valid_sha256"]
            == json.loads((out / "manifest.json").read_text())["splits"]["valid"]["content_sha256"]
        )
        assert set(meta["versions"]) >= {"sklearn", "numpy"}
        payload = joblib.load(tmp_path / "m1" / name / "model.joblib")
        assert payload["serving"]["threshold"] == meta["threshold"]  # verified at startup
        model = payload["model"]
        va = train.as_frame(data.load_split("valid", cfg), cfg).head(50)
        p = model.predict_proba(va)[:, 1]
        assert ((0 <= p) & (p <= 1)).all()


@needs_data
def test_gbm_encoder_maps_unknown_categories_to_missing(tmp_path):
    enc = train.OrdinalCategories(["workclass"])
    enc.levels = {"workclass": ["Private", data.MISSING]}
    x = enc.encode(pd.DataFrame({"workclass": ["Private", "Martian"]}))
    assert x["workclass"].tolist() == ["Private", data.MISSING]
