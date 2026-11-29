"""Train both models, seeded, from the train/valid splits only.

    cd apps/ml_target && python -m ml_target.train      # → models/{gbm,logreg}/

- gbm:    HistGradientBoostingClassifier (native categoricals). ≤12-combo seeded search over
          learning_rate × max_leaf_nodes × l2_regularization; the number of boosting rounds is
          chosen by early stopping on VALID (staged log loss); then isotonic calibration fitted
          on valid (CalibratedClassifierCV over a FrozenEstimator: the "prefit" setup).
- logreg: one-hot + standard scaling + LogisticRegression (lbfgs); C chosen on valid log loss.
- Each model's decision threshold maximises F1 on VALID and is stored with it.

The official test split is never read here: load_split("test") raises without allow_test, and
train() asserts every row it sees comes from the official train file."""

import hashlib
import itertools
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, f1_score, log_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ml_target import data
from ml_target.models import GBMPipeline, OrdinalCategories

GBM_GRID = {
    "learning_rate": [0.05, 0.1],
    "max_leaf_nodes": [15, 31, 63],
    "l2_regularization": [0.0, 1.0],
}  # 12 combos
LOGREG_C = [0.01, 0.1, 1.0, 10.0]
MAX_ITER, PATIENCE = 500, 20


def assert_no_test_rows(*frames: pd.DataFrame) -> None:
    for df in frames:
        assert df["row_id"].str.startswith("train:").all(), "held-out test rows reached training"


def categorical(cfg: dict) -> list[str]:
    return [c for c in data.features(cfg) if c not in data.NUMERIC]


def as_frame(rows: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Model input: the declared features only, categoricals as strings."""
    x = rows[data.features(cfg)].copy()
    for c in categorical(cfg):
        x[c] = x[c].astype(str)
    return x


# ---- gbm


def _gbm_model(cats, seed, max_iter, **params) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        categorical_features="from_dtype",
        max_iter=max_iter,
        early_stopping=False,  # stopping is done on VALID, below
        random_state=seed,
        **params,
    )


def best_rounds(model, xv, yv, patience: int = PATIENCE) -> tuple[int, float]:
    """Boosting rounds with the lowest valid log loss (stop after `patience` rounds without
    improvement)."""
    best, best_loss, since = 1, np.inf, 0
    for i, p in enumerate(model.staged_predict_proba(xv), start=1):
        loss = log_loss(yv, p[:, 1], labels=[0, 1])
        if loss < best_loss - 1e-6:
            best, best_loss, since = i, loss, 0
        else:
            since += 1
            if since >= patience:
                break
    return best, float(best_loss)


def train_gbm(xt, yt, xv, yv, cfg, grid=GBM_GRID, max_iter=MAX_ITER):
    enc = OrdinalCategories(categorical(cfg))
    enc.levels = {c: sorted(set(xt[c]) | {data.MISSING}) for c in enc.cats}
    et, ev = enc.encode(xt), enc.encode(xv)
    search = []
    keys = sorted(grid)
    for combo in itertools.product(*(grid[k] for k in keys)):
        params = dict(zip(keys, combo, strict=True))
        m = _gbm_model(enc.cats, cfg["seed"], max_iter, **params).fit(et, yt)
        rounds, loss = best_rounds(m, ev, yv)
        search.append({**params, "rounds": rounds, "valid_log_loss": round(loss, 6)})
    best = min(search, key=lambda r: (r["valid_log_loss"], json.dumps(r, sort_keys=True)))
    params = {k: best[k] for k in keys}
    model = _gbm_model(enc.cats, cfg["seed"], best["rounds"], **params).fit(et, yt)
    cal = CalibratedClassifierCV(FrozenEstimator(model), method="isotonic").fit(ev, yv)
    return GBMPipeline(enc, cal), {"chosen": best, "search": search}


# ---- logreg


def _logreg(cfg, c: float) -> Pipeline:
    cats = categorical(cfg)
    nums = [f for f in data.features(cfg) if f in data.NUMERIC]
    pre = ColumnTransformer(
        [
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cats),
            ("num", StandardScaler(), nums),
        ]
    )
    clf = LogisticRegression(C=c, solver="lbfgs", max_iter=5000, random_state=cfg["seed"])
    return Pipeline([("pre", pre), ("clf", clf)])


def train_logreg(xt, yt, xv, yv, cfg, cs=LOGREG_C):
    search = []
    for c in cs:
        m = _logreg(cfg, c).fit(xt, yt)
        search.append({"C": c, "valid_log_loss": round(log_loss(yv, m.predict_proba(xv)[:, 1]), 6)})
    best = min(search, key=lambda r: (r["valid_log_loss"], r["C"]))
    return _logreg(cfg, best["C"]).fit(xt, yt), {"chosen": best, "search": search}


# ---- threshold + metrics (validation only)


def f1_threshold(y: np.ndarray, p: np.ndarray) -> float:
    """The probability cut-off (predict 1 when p >= t) with the highest F1 on these labels.
    Candidates are the distinct predicted probabilities; ties go to the higher threshold."""
    best_t, best_f1 = 0.5, -1.0
    for t in np.unique(p):
        f1 = f1_score(y, (p >= t).astype(int), zero_division=0)
        if f1 > best_f1 + 1e-12 or (abs(f1 - best_f1) <= 1e-12 and t > best_t):
            best_t, best_f1 = float(t), f1
    return best_t


def valid_metrics(y, p, t) -> dict:
    yhat = (p >= t).astype(int)
    return {
        "auc": round(roc_auc_score(y, p), 4),
        "f1": round(f1_score(y, yhat), 4),
        "accuracy": round(accuracy_score(y, yhat), 4),
        "log_loss": round(log_loss(y, p), 4),
        "brier": round(brier_score_loss(y, p), 4),
        "positive_rate_predicted": round(float(yhat.mean()), 4),
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name, model, threshold, info, metrics, cfg, man, categories):
    out = cfg["models_dir"] / name
    out.mkdir(parents=True, exist_ok=True)
    serving = {"threshold": threshold, "features": data.features(cfg), "categories": categories}
    # the hashed artefact carries what the service needs, so metadata.json cannot override it
    joblib.dump({"model": model, "serving": serving}, out / "model.joblib")
    meta = {
        "name": name,
        "model_sha256": _sha(out / "model.joblib"),
        "threshold": threshold,
        "threshold_rule": "maximises F1 on the validation split",
        "features": data.features(cfg),
        "categorical": categorical(cfg),
        "categories": categories,  # training levels; the service maps anything else to "missing"
        "sensitive_attributes_ignored": cfg["protected"],
        "seed": cfg["seed"],
        "train_sha256": man["splits"]["train"]["content_sha256"],
        "valid_sha256": man["splits"]["valid"]["content_sha256"],
        "validation_metrics": metrics,
        "selection": info,
        "versions": {
            "sklearn": sklearn.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "python": sys.version.split()[0],
        },
    }
    (out / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def train(cfg: dict | None = None, *, gbm_grid=GBM_GRID, logreg_c=LOGREG_C, max_iter=MAX_ITER):
    cfg = cfg or data.load_config()
    man = json.loads((cfg["out_dir"] / "manifest.json").read_text())
    tr, va = data.load_split("train", cfg), data.load_split("valid", cfg)
    assert_no_test_rows(tr, va)
    xt, yt, xv, yv = as_frame(tr, cfg), tr["y"].to_numpy(), as_frame(va, cfg), va["y"].to_numpy()
    levels = {c: sorted(set(xt[c]) | {data.MISSING}) for c in categorical(cfg)}
    out = {}
    for name, fit in (
        ("gbm", lambda: train_gbm(xt, yt, xv, yv, cfg, gbm_grid, max_iter)),
        ("logreg", lambda: train_logreg(xt, yt, xv, yv, cfg, logreg_c)),
    ):
        model, info = fit()
        p = model.predict_proba(xv)[:, 1]
        t = f1_threshold(yv, p)
        out[name] = save(name, model, t, info, valid_metrics(yv, p, t), cfg, man, levels)
    return out


def main() -> None:
    res = train()
    cols = ["auc", "f1", "accuracy", "log_loss", "brier", "positive_rate_predicted"]
    print("VALIDATION split only (the official test set is not used here)")
    print(f"{'model':<8} {'threshold':>9} " + " ".join(f"{c[:10]:>10}" for c in cols))
    for name, meta in res.items():
        m = meta["validation_metrics"]
        print(f"{name:<8} {meta['threshold']:>9.4f} " + " ".join(f"{m[c]:>10}" for c in cols))
        print(f"         chosen: {meta['selection']['chosen']}  sha256 {meta['model_sha256'][:12]}")


if __name__ == "__main__":
    main()
