"""Adversarial tests for apps/ml_target (data.py, models.py, app.py).

data.py on hand-made raw files only; app.py against the trained models (skipped if absent).
The held-out test split is never read. test_finding_* assert the correct behaviour and FAIL
against the current code."""

import json
import shutil

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from ml_target import data
from ml_target.models import OrdinalCategories

MODELS = data.load_config()["models_dir"]
needs_models = pytest.mark.skipif(
    not (MODELS / "gbm" / "metadata.json").exists(), reason="run: make ml-train"
)

LINE1 = "39, State-gov, 77516, Bachelors, 13, Never-married, Adm-clerical, Not-in-family, White, Male, 2174, 0, 40, United-States, <=50K"  # noqa: E501
LINE2 = "50, Private, 83311, Bachelors, 13, Married-civ-spouse, Exec-managerial, Husband, White, Male, 0, 0, 13, United-States, >50K"  # noqa: E501
DROP = ["fnlwgt", "education"]

ROW = {
    "age": 39, "workclass": "State-gov", "education-num": 13, "marital-status": "Never-married",
    "occupation": "Adm-clerical", "relationship": "Not-in-family", "capital-gain": 2174,
    "capital-loss": 0, "hours-per-week": 40, "native-country": "United-States",
}  # fmt: skip
ROW2 = {**ROW, "age": 50, "marital-status": "Married-civ-spouse", "relationship": "Husband",
        "occupation": "Exec-managerial", "capital-gain": 0, "hours-per-week": 60}  # fmt: skip


# --------------------------------------------------------------------------- data.py
def _parse(tmp_path, text: str, newline: str = "\n") -> pd.DataFrame:
    p = tmp_path / "adult.data"
    p.write_bytes(text.replace("\n", newline).encode())
    return data.clean(data.read_raw(p, "train"), DROP)


def test_crlf_file_parses_identically_to_lf(tmp_path):
    text = f"{LINE1}\n{LINE2}\n"
    lf = _parse(tmp_path, text)
    crlf = _parse(tmp_path, text, newline="\r\n")
    pd.testing.assert_frame_equal(lf, crlf)
    assert crlf.loc[1, "y"] == 1 and crlf["row_id"].tolist() == ["train:1", "train:2"]


def test_whitespace_only_lines_are_skipped_and_ids_keep_file_lines(tmp_path):
    df = _parse(tmp_path, f"{LINE1}\n   \n\t\n{LINE2}\n  \n")
    assert len(df) == 2
    assert df["row_id"].tolist() == ["train:1", "train:4"]  # line 4 in the raw file


def test_question_mark_in_numeric_column_is_an_error(tmp_path):
    bad = LINE1.replace("39,", "?,", 1)
    with pytest.raises(ValueError):
        _parse(tmp_path, f"{bad}\n")


def test_question_mark_in_sex_becomes_missing_category(tmp_path):
    df = _parse(tmp_path, LINE1.replace(" Male,", " ?,") + "\n")
    assert df.loc[0, "sex"] == data.MISSING


def test_finding_fractional_numeric_is_rejected_not_truncated(tmp_path):
    # pd.to_numeric("39.5") → 39.5, then .astype("int64") silently truncates to 39.
    # Cleaning should refuse a non-integer age (as it refuses "?"), not change the data.
    with pytest.raises(ValueError):
        _parse(tmp_path, LINE1.replace("39,", "39.5,", 1) + "\n")


# --------------------------------------------------------------------------- models.py
def test_ordinal_encoder_maps_none_and_nan_to_missing():
    enc = OrdinalCategories(["workclass"])
    enc.levels = {"workclass": ["Private", data.MISSING]}
    x = enc.encode(pd.DataFrame({"workclass": ["Private", None, float("nan")]}))
    assert x["workclass"].tolist() == ["Private", data.MISSING, data.MISSING]


# --------------------------------------------------------------------------- app.py
@pytest.fixture(scope="module")
def client():
    from ml_target.app import create_app

    return TestClient(create_app(), raise_server_exceptions=False)


def _predict(client, rows, model="gbm"):
    return client.post("/predict", params={"model": model}, json={"rows": rows})


@needs_models
@pytest.mark.parametrize("model", ["gbm", "logreg"])
def test_unicode_category_maps_to_missing(client, model):
    odd = _predict(client, [{**ROW, "workclass": "État-🚀", "native-country": "日本"}], model)
    ref = _predict(client, [{**ROW, "workclass": "missing", "native-country": "missing"}], model)
    assert odd.status_code == 200 and odd.json()["unknown_categories_mapped"] == 2
    assert odd.json()["predictions"] == ref.json()["predictions"]


@needs_models
def test_category_length_boundary(client):
    assert _predict(client, [{**ROW, "occupation": "x" * 100}]).status_code == 200  # max 100
    assert _predict(client, [{**ROW, "occupation": "x" * 101}]).status_code == 422


@needs_models
def test_null_feature_is_422_but_null_sensitive_attribute_is_accepted(client):
    assert _predict(client, [{**ROW, "occupation": None}]).status_code == 422
    r = _predict(client, [{**ROW, "sex": None, "race": None}])
    assert r.status_code == 200 and r.json()["sensitive_attributes"]["received"] == []


@needs_models
@pytest.mark.parametrize("model", ["gbm", "logreg"])
def test_row_order_is_preserved(client, model):
    a = [p["proba"] for p in _predict(client, [ROW, ROW2], model).json()["predictions"]]
    b = [p["proba"] for p in _predict(client, [ROW2, ROW], model).json()["predictions"]]
    assert b == a[::-1]


@needs_models
def test_finding_tampered_metadata_threshold_refuses_to_start(tmp_path):
    # Only model.joblib is hashed. Editing metadata.json's threshold changes every label while
    # the service keeps reporting the same model_sha256, so consistent_model cannot see it.
    from ml_target.app import create_app

    shutil.copytree(MODELS, tmp_path / "m")
    meta_path = tmp_path / "m" / "gbm" / "metadata.json"
    meta = json.loads(meta_path.read_text())
    meta["threshold"] = 0.01
    meta_path.write_text(json.dumps(meta))
    with pytest.raises(RuntimeError):
        create_app(tmp_path / "m")
