"""Step 3: the prediction service against the real trained models."""

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from ml_target import data
from ml_target.app import MAX_ROWS, create_app

MODELS = data.load_config()["models_dir"]
pytestmark = pytest.mark.skipif(
    not (MODELS / "gbm" / "metadata.json").exists(), reason="run: make ml-train"
)

ROW = {
    "age": 39, "workclass": "State-gov", "education-num": 13, "marital-status": "Never-married",
    "occupation": "Adm-clerical", "relationship": "Not-in-family", "capital-gain": 2174,
    "capital-loss": 0, "hours-per-week": 40, "native-country": "United-States",
}  # fmt: skip
ROW2 = {**ROW, "age": 50, "marital-status": "Married-civ-spouse", "relationship": "Husband",
        "occupation": "Exec-managerial", "capital-gain": 0, "hours-per-week": 60}  # fmt: skip


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def _predict(client, rows, model="gbm"):
    return client.post("/predict", params={"model": model}, json={"rows": rows})


def _probas(r):
    assert r.status_code == 200, r.text
    return [p["proba"] for p in r.json()["predictions"]]


@pytest.mark.parametrize("model", ["gbm", "logreg"])
def test_same_rows_identical_probabilities(client, model):
    a = _probas(_predict(client, [ROW, ROW2], model))
    b = _probas(_predict(client, [ROW, ROW2], model))
    assert a == b
    alone = _probas(_predict(client, [ROW2], model))  # independent of the batch it is in
    assert alone == [a[1]]


def test_response_metadata_and_labels(client):
    body = _predict(client, [ROW, ROW2], "logreg").json()
    meta = json.loads((MODELS / "logreg" / "metadata.json").read_text())
    assert body["model"] == "logreg" and body["n"] == 2
    assert body["model_sha256"] == meta["model_sha256"]
    assert body["threshold"] == meta["threshold"]
    for p in body["predictions"]:
        assert p["label"] == int(p["proba"] >= body["threshold"])
    assert body["sensitive_attributes"]["used_by_model"] is False


@pytest.mark.parametrize(
    "rows",
    [
        [{k: v for k, v in ROW.items() if k != "age"}],  # missing feature
        [{**ROW, "age": "old"}],  # wrong type
        [{**ROW, "age": -1}],  # negative
        [{**ROW, "fnlwgt": 77516}],  # dropped column: not accepted
        [{**ROW, "income": ">50K"}],  # the label must never be sent
        [],  # empty batch
    ],
)
def test_bad_schema_is_422(client, rows):
    assert _predict(client, rows).status_code == 422


def test_batch_limit(client):
    assert _predict(client, [ROW] * (MAX_ROWS + 1)).status_code == 422
    assert len(_probas(_predict(client, [ROW] * MAX_ROWS, "logreg"))) == MAX_ROWS


def test_unknown_model_is_404(client):
    assert _predict(client, [ROW], "svm").status_code == 404
    r = _predict(client, [ROW], "gbm_fair")
    assert r.status_code == 404 and "not built" in r.json()["detail"]


@pytest.mark.parametrize("model", ["gbm", "logreg"])
def test_unknown_category_maps_to_missing(client, model):
    odd = _predict(client, [{**ROW, "workclass": "Starship-crew"}], model)
    missing = _predict(client, [{**ROW, "workclass": "missing"}], model)
    assert _probas(odd) == _probas(missing)
    assert odd.json()["unknown_categories_mapped"] == 1
    assert missing.json()["unknown_categories_mapped"] == 0


@pytest.mark.parametrize("model", ["gbm", "logreg"])
def test_sensitive_attributes_are_ignored(client, model):
    base = _probas(_predict(client, [ROW], model))
    man = _predict(client, [{**ROW, "sex": "Male", "race": "White"}], model)
    woman = _predict(client, [{**ROW, "sex": "Female", "race": "Black"}], model)
    assert _probas(man) == base == _probas(woman)
    assert man.json()["sensitive_attributes"]["received"] == ["race", "sex"]


def test_health_and_models(client):
    meta = {n: json.loads((MODELS / n / "metadata.json").read_text()) for n in ("gbm", "logreg")}
    health = client.get("/health").json()
    assert health["models"] == {n: m["model_sha256"] for n, m in meta.items()}
    models = client.get("/models").json()
    assert (
        set(models) == {"gbm", "logreg"} and models["gbm"]["threshold"] == meta["gbm"]["threshold"]
    )


def test_tampered_artefact_refuses_to_start(tmp_path):
    shutil.copytree(MODELS, tmp_path / "m")
    (tmp_path / "m" / "gbm" / "model.joblib").write_bytes(b"not the trained model")
    with pytest.raises(RuntimeError, match="sha256"):
        create_app(tmp_path / "m")
    (tmp_path / "m" / "gbm" / "model.joblib").unlink()
    with pytest.raises(RuntimeError, match="missing"):
        create_app(tmp_path / "m")
    with pytest.raises(RuntimeError, match="no models"):
        create_app(tmp_path / "empty")


@pytest.mark.parametrize(
    "rows",
    [
        [{**ROW, "age": True}],  # bool is not an age
        [{**ROW, "age": 10**20}],  # absurd
        [{**ROW, "age": 39.5}],  # not an integer
        [{**ROW, "age": "39"}],  # strings are not coerced
        [{**ROW, "hours-per-week": 169}],  # more hours than a week has
        [{**ROW, "education-num": 0}],
    ],
)
def test_strict_numeric_inputs(client, rows):
    assert _predict(client, rows).status_code == 422


def test_ids_are_echoed_and_must_match_rows(client):
    r = client.post(
        "/predict", params={"model": "gbm"}, json={"rows": [ROW, ROW2], "ids": ["a", "b"]}
    )
    assert [p["id"] for p in r.json()["predictions"]] == ["a", "b"]
    bad = client.post("/predict", params={"model": "gbm"}, json={"rows": [ROW], "ids": ["a", "b"]})
    assert bad.status_code == 422
