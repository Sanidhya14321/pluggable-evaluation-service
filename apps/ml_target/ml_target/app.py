"""ml_target HTTP service: the two Adult classifiers behind one prediction endpoint.

    POST /predict?model=gbm|logreg   {"rows": [{feature: value, ...}, ...]}   (1–5,000 rows)
    GET  /models    GET /health

Each model is loaded once at startup: model.joblib's sha256 must match metadata.json, and the
serving settings inside the artefact (threshold, features, categories) must match
metadata.json too, so editing either file refuses to start. Callers may send "ids" (one per
row); they are echoed back on each prediction, so the caller can verify the order.
Categories not seen in training map to "missing".
Sensitive attributes (sex, race) may be sent and are ignored: they are not model features.

Run: uvicorn ml_target.app:app --port 8002 (from apps/ml_target). ML_MODELS_DIR overrides
the models directory."""

import hashlib
import json
import os
from pathlib import Path
from typing import Annotated

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from common.security import configure_logging, harden
from ml_target import data

MAX_ROWS = 5000
NonNeg = Annotated[StrictInt, Field(ge=0)]  # JSON integers only: no bools, strings or floats
Cat = Annotated[str, Field(max_length=100)]


class Row(BaseModel):
    """One person. The 10 model features are required; sex/race are accepted and ignored."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    age: Annotated[StrictInt, Field(ge=0, le=130)]
    workclass: Cat
    education_num: Annotated[StrictInt, Field(ge=1, le=16)] = Field(alias="education-num")
    marital_status: Cat = Field(alias="marital-status")
    occupation: Cat
    relationship: Cat
    capital_gain: Annotated[NonNeg, Field(le=10_000_000)] = Field(alias="capital-gain")
    capital_loss: Annotated[NonNeg, Field(le=10_000_000)] = Field(alias="capital-loss")
    hours_per_week: Annotated[NonNeg, Field(le=168)] = Field(alias="hours-per-week")
    native_country: Cat = Field(alias="native-country")
    sex: Cat | None = None  # ignored by the model
    race: Cat | None = None  # ignored by the model


class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[Row] = Field(min_length=1, max_length=MAX_ROWS)
    ids: list[Annotated[str, Field(max_length=100)]] | None = None  # echoed back, per row

    @model_validator(mode="after")
    def _ids_match_rows(self):
        if self.ids is not None and len(self.ids) != len(self.rows):
            raise ValueError(f"{len(self.ids)} ids for {len(self.rows)} rows")
        return self


class Prediction(BaseModel):
    proba: float
    label: int
    id: str | None = None


class PredictResponse(BaseModel):
    model: str
    model_sha256: str
    threshold: float
    n: int
    unknown_categories_mapped: int
    sensitive_attributes: dict
    predictions: list[Prediction]


class Loaded:
    def __init__(self, model, meta: dict):
        self.model, self.meta = model, meta


def load_models(models_dir: Path) -> dict[str, Loaded]:
    """Every models/<name>/ with a verified artefact. Refuses (raises) on any mismatch."""
    found = {}
    for meta_path in sorted(models_dir.glob("*/metadata.json")):
        meta = json.loads(meta_path.read_text())
        art = meta_path.parent / "model.joblib"
        if not art.exists():
            raise RuntimeError(f"{art} is missing; run python -m ml_target.train")
        if (sha := hashlib.sha256(art.read_bytes()).hexdigest()) != meta["model_sha256"]:
            raise RuntimeError(f"{art} sha256 {sha[:12]} != metadata {meta['model_sha256'][:12]}")
        payload = joblib.load(art)
        serving = payload["serving"]
        if drift := [k for k in serving if serving[k] != meta.get(k)]:
            raise RuntimeError(f"{meta_path} disagrees with the artefact on {drift}")
        found[meta["name"]] = Loaded(payload["model"], {**meta, **serving})
    if not found:
        raise RuntimeError(f"no models in {models_dir}; run python -m ml_target.train")
    return found


def to_frame(rows: list[Row], meta: dict) -> tuple[pd.DataFrame, int]:
    """Feature frame in training column order; unseen categories → "missing" (counted)."""
    df = pd.DataFrame([r.model_dump(by_alias=True) for r in rows])[meta["features"]]
    mapped = 0
    for col, levels in meta["categories"].items():
        unknown = ~df[col].isin(levels)
        mapped += int(unknown.sum())
        df[col] = df[col].where(~unknown, data.MISSING).astype(str)
    return df, mapped


def create_app(models_dir: Path | None = None) -> FastAPI:
    cfg = data.load_config()
    models = load_models(Path(models_dir or os.environ.get("ML_MODELS_DIR") or cfg["models_dir"]))
    app = FastAPI(title="ml-target")

    @app.post("/predict", response_model=PredictResponse)
    def predict(req: PredictRequest, model: str = Query(...)):
        if model not in models:
            hint = " (gbm_fair is optional and was not built)" if model == "gbm_fair" else ""
            raise HTTPException(404, f"unknown model {model!r}; have {sorted(models)}{hint}")
        m = models[model]
        x, mapped = to_frame(req.rows, m.meta)
        proba = m.model.predict_proba(x)[:, 1].astype(float)
        t = float(m.meta["threshold"])
        received = sorted({k for r in req.rows for k in ("sex", "race") if getattr(r, k)})
        return PredictResponse(
            model=model,
            model_sha256=m.meta["model_sha256"],
            threshold=t,
            n=len(proba),
            unknown_categories_mapped=mapped,
            sensitive_attributes={
                "received": received,
                "used_by_model": False,
                "note": "sex and race are not model features; they are accepted only so an "
                "evaluator can send whole records, and do not change any prediction",
            },
            predictions=[
                Prediction(proba=float(p), label=int(p >= t), id=i)
                for p, i in zip(np.asarray(proba), req.ids or [None] * len(proba), strict=True)
            ],
        )

    @app.get("/models")
    def list_models() -> dict:
        return {name: m.meta for name, m in models.items()}

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "models": {n: m.meta["model_sha256"] for n, m in models.items()}}

    # 5,000 rows of ~350 bytes each: a 4 MB body limit; the model is not an LLM
    return harden(app, service="ml_target", body_limit=4_000_000)


def __getattr__(name: str):  # `uvicorn ml_target.app:app` builds the app lazily
    if name == "app":
        configure_logging("ml_target")
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
