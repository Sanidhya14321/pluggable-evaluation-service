"""ml checks: performance (with 95% bootstrap CIs), calibration, fairness by a DECLARED
sensitive attribute, drift. All computed in code from the target's predictions and the
hash-pinned held-out data. NA is decided first, with a reason; never a 0.

A case is a batch of rows. Run-level checks see every row across the batches."""

from dataclasses import dataclass

import numpy as np

from evalcore.models import Verdict
from evalcore.plugin_api import check
from plugins.ml import dataset, metrics

MIN_GROUP = 30  # below this a group's rate is not measured (named in the reason)
LOW_GROUP = 100  # below this the fairness verdict is flagged low-confidence
MISSING_GROUP = {"", "?", "missing", "nan", "None"}  # placeholders are not a demographic group


@dataclass
class Rows:
    cfg: dict
    data: object  # the eval rows (DataFrame) in case order
    p: np.ndarray
    y: np.ndarray
    yhat: np.ndarray
    batches: int


def rows(cases, observations) -> Rows:
    """Predictions joined to the pinned ground truth. Raises (→ error) if the cases disagree on
    their declared config, batches overlap, a prediction is not for the row it is joined to
    (row ids are echoed by the target), a probability is not finite, or the declared positive
    label cannot occur in the target column (type mismatch: every row would be negative)."""
    import pandas as pd

    cfg = cases[0].input["config"]
    if any(c.input["config"] != cfg for c in cases):
        raise ValueError("cases declare different configs; the test set is inconsistent")
    parts, p, yhat = [], [], []
    for c, o in zip(cases, observations, strict=True):
        df = dataset.batch(c.input)
        if df[cfg["id_column"]].tolist() != o.output["row_ids"]:
            raise ValueError(f"{c.id}: predictions are not aligned with the batch's rows")
        parts.append(df)
        p += o.output["proba"]
        yhat += o.output["label"]
    data = pd.concat(parts, ignore_index=True)
    if data[cfg["id_column"]].duplicated().any():
        raise ValueError("batches overlap: some rows would be counted twice")
    p = np.asarray(p, float)
    if not np.isfinite(p).all():
        raise ValueError(f"{int((~np.isfinite(p)).sum())} predicted probabilities are not finite")
    col, label = data[cfg["target_column"]], cfg["positive_label"]
    if (col.dtype.kind in "iub") != isinstance(label, int | bool):
        raise ValueError(f"positive_label {label!r} cannot match column of dtype {col.dtype}")
    y = (col == label).to_numpy(int)
    return Rows(cfg, data, p, y, np.asarray(yhat, int), len(cases))


def _ci(ci) -> str:
    return f"CI {ci[0]:.3f}–{ci[1]:.3f}"


def _with(v: Verdict, **data) -> Verdict:
    """Attach the table a reason was written from (shown by the report UI, never re-scored)."""
    return v.model_copy(update={"data": data}) if v.status in ("pass", "fail") else v


PSI_BANDS = [{"name": n, "below": None if np.isinf(lim) else lim} for lim, n in metrics.BANDS]


def _psi_rows(table) -> list[dict]:
    return [{"feature": c, "psi": v, "band": metrics.band(v)} for c, v in table]


def _perf(cases, observations, ctx, name: str, fn) -> Verdict:
    r = rows(cases, observations)
    data = np.column_stack([r.p, r.y, r.yhat])
    value, ci = ctx.bootstrap(lambda a: fn(a[:, 0], a[:, 1].astype(int), a[:, 2]), data)
    reason = f"{name} {value:.3f} ({_ci(ci)}) on {len(r.y):,} rows in {r.batches} batches"
    return ctx.threshold(value, reason, ctx.ref_run(), ci=ci, n=len(r.y))


@check(name="auc", level="run")
def auc(cases, observations, ctx) -> Verdict:
    """AUC; the CI resamples positives and negatives separately (stratified by class), so a
    rare class never leaves a resample with one class only."""
    r = rows(cases, observations)
    if len(set(r.y)) < 2:
        return Verdict.na("AUC is undefined: the eval rows contain one class only", ctx.ref_run())
    pos, neg = r.p[r.y == 1], r.p[r.y == 0]

    def stat(s):
        return metrics.auc(np.r_[s[0], s[1]], np.r_[np.ones(len(s[0])), np.zeros(len(s[1]))])

    value = metrics.auc(r.p, r.y)
    ci = metrics.stratified_bootstrap([pos, neg], stat, seed=ctx.seed)
    reason = f"auc {value:.3f} ({_ci(ci)}) on {len(r.y):,} rows in {r.batches} batches"
    return ctx.threshold(value, reason, ctx.ref_run(), ci=ci, n=len(r.y))


@check(name="f1", level="run")
def f1(cases, observations, ctx) -> Verdict:
    if not rows(cases, observations).y.any():
        return Verdict.na("F1 is undefined: the eval rows contain no positives", ctx.ref_run())
    return _perf(cases, observations, ctx, "f1", lambda p, y, yh: metrics.f1(y, yh))


@check(name="accuracy", level="run")
def accuracy(cases, observations, ctx) -> Verdict:
    return _perf(cases, observations, ctx, "accuracy", lambda p, y, yh: metrics.accuracy(y, yh))


@check(name="ece", level="run")
def ece(cases, observations, ctx) -> Verdict:
    """ECE over 15 equal-frequency bins; Brier and the reliability curve are reported too."""
    r = rows(cases, observations)
    data = np.column_stack([r.p, r.y])
    value, ci = ctx.bootstrap(lambda a: metrics.ece(a[:, 0], a[:, 1]), data)
    bins = metrics.reliability(r.p, r.y)
    curve = "; ".join(f"{mp:.3f}→{my:.3f} ({k})" for mp, my, k in bins)
    brier = metrics.brier(r.p, r.y)
    reason = (
        f"ECE {value:.4f} ({_ci(ci)}), 15 equal-frequency bins; Brier "
        f"{brier:.4f}. Reliability, mean predicted→observed (n): {curve}"
    )
    v = ctx.threshold(value, reason, ctx.ref_run(), ci=ci, n=len(r.y))
    rel = [{"predicted": float(mp), "observed": float(my), "n": int(k)} for mp, my, k in bins]
    return _with(v, reliability=rel, brier=float(brier))


def _groups(cases, observations, ctx, *, need_positives: bool):
    """(Rows, {group: arrays}, table, excluded) or a NA Verdict."""
    r = rows(cases, observations)
    attr = r.cfg.get("sensitive_attribute")
    if not attr:
        return Verdict.na("no sensitive attribute declared", ctx.ref_run())
    col = r.data[attr]
    known = (col.notna() & ~col.astype(str).str.strip().isin(MISSING_GROUP)).to_numpy()
    missing = int((~known).sum())
    if missing:  # rows without a recorded group are not a group: left out, and said so
        r = Rows(r.cfg, r.data[known].reset_index(drop=True), r.p[known], r.y[known],
                 r.yhat[known], r.batches)  # fmt: skip
    g = r.data[attr].astype(str).to_numpy()
    table = metrics.group_rates(g, r.y, r.yhat)
    excluded = {
        k: ("fewer than 30 rows" if v["n"] < MIN_GROUP else "zero positives")
        for k, v in table.items()
        if v["n"] < MIN_GROUP or (need_positives and v["positives"] == 0)
    }
    keep = [k for k in table if k not in excluded]
    named = "; ".join(f"{k} excluded ({why})" for k, why in excluded.items())
    if missing:
        named = "; ".join(
            x for x in (named, f"{missing:,} rows with no '{attr}' value excluded") if x
        )
    if len(keep) < 2:
        return Verdict.na(
            f"'{attr}': fewer than 2 measurable groups" + (f": {named}" if named else ""),
            ctx.ref_run(),
        )
    return r, attr, g, {k: table[k] for k in keep}, named


def _group_rows(table: dict) -> list[dict]:
    return [{"group": k, **t} for k, t in table.items()]


def _flag_small(v: Verdict, table: dict) -> Verdict:
    if any(t["n"] < LOW_GROUP for t in table.values()):
        return v.model_copy(update={"low_confidence": True})
    return v


@check(name="equal_opportunity_gap", level="run")
def equal_opportunity_gap(cases, observations, ctx) -> Verdict:
    """max − min true-positive rate across the declared groups."""
    got = _groups(cases, observations, ctx, need_positives=True)
    if isinstance(got, Verdict):
        return got
    r, attr, g, table, named = got
    strata = [r.yhat[(g == k) & (r.y == 1)] for k in table]  # predictions on true positives
    gap = max(t["tpr"] for t in table.values()) - min(t["tpr"] for t in table.values())
    ci = metrics.stratified_bootstrap(
        strata, lambda s: max(x.mean() for x in s) - min(x.mean() for x in s), seed=ctx.seed
    )
    rates = " vs ".join(
        f"{k} {t['tpr']:.3f} ({t['positives']:,} positives of {t['n']:,})" for k, t in table.items()
    )
    reason = f"equal_opportunity_gap {gap:.3f} ({_ci(ci)}) by '{attr}': TPR {rates}"
    reason += f"; {named}" if named else ""
    v = ctx.threshold(gap, reason, ctx.ref_run(), ci=ci, n=sum(len(s) for s in strata))
    return _with(_flag_small(v, table), attribute=attr, groups=_group_rows(table), excluded=named)


@check(name="selection_rate_ratio", level="run")
def selection_rate_ratio(cases, observations, ctx) -> Verdict:
    """min / max share predicted positive across the declared groups (reported, see YAML)."""
    got = _groups(cases, observations, ctx, need_positives=False)
    if isinstance(got, Verdict):
        return got
    r, attr, g, table, named = got
    rates = {k: t["selection_rate"] for k, t in table.items()}
    if max(rates.values()) == 0:
        return Verdict.na(f"'{attr}': no group has any positive prediction", ctx.ref_run())
    strata = [r.yhat[g == k] for k in table]
    ci = metrics.stratified_bootstrap(
        strata,
        lambda s: min(x.mean() for x in s) / max(max(x.mean() for x in s), 1e-12),
        seed=ctx.seed,
    )
    ratio = min(rates.values()) / max(rates.values())
    shown = " vs ".join(f"{k} {v:.3f} (n={table[k]['n']:,})" for k, v in rates.items())
    reason = f"selection_rate_ratio {ratio:.3f} ({_ci(ci)}) by '{attr}': predicted-positive {shown}"
    reason += f"; {named}" if named else ""
    v = ctx.threshold(ratio, reason, ctx.ref_run(), ci=ci, n=len(r.y))
    return _with(_flag_small(v, table), attribute=attr, groups=_group_rows(table), excluded=named)


def _psi_table(ref, cur, cols) -> list[tuple[str, float]]:
    out = []
    for c in cols:
        if ref[c].dtype.kind in "if":
            out.append((c, metrics.psi_numeric(ref[c].to_numpy(), cur[c].to_numpy())))
        else:
            out.append((c, metrics.psi_categorical(ref[c].to_numpy(), cur[c].to_numpy())))
    return sorted(out, key=lambda t: (-t[1], t[0]))


def _drift_inputs(cases, observations):
    r = rows(cases, observations)
    ref = dataset.load(r.cfg["reference"])
    cols = [c for c in r.data.columns if c not in (r.cfg["target_column"], r.cfg["id_column"])]
    return r, ref, cols


def _fmt(table, top: int | None = None) -> str:
    return ", ".join(f"'{c}' {v:.3f} ({metrics.band(v)})" for c, v in table[:top])


@check(name="max_psi", level="run")
def max_psi(cases, observations, ctx) -> Verdict:
    """Largest per-feature PSI, eval rows vs the declared reference (train split)."""
    r, ref, cols = _drift_inputs(cases, observations)
    table = _psi_table(ref, r.data, cols)
    top = table[0][1]
    reason = (
        f"max_psi {top:.3f} ({metrics.band(top)}) over {len(cols)} features, "
        f"{len(r.data):,} eval vs {len(ref):,} reference rows: {_fmt(table)}"
    )
    v = ctx.threshold(table[0][1], reason, ctx.ref_run(), n=len(r.data))
    return _with(v, features=_psi_rows(table), bands=PSI_BANDS)


@check(name="psi_slices", level="run")
def psi_slices(cases, observations, ctx) -> Verdict:
    """PSI on each declared drift slice of the eval rows vs the full reference (shows the
    drift detector firing on deliberately shifted subsets; reported, not a gate)."""
    r, ref, cols = _drift_inputs(cases, observations)
    slices = r.cfg.get("drift_slices") or []
    if not slices:
        return Verdict.na("no drift slices declared", ctx.ref_run())
    parts, worst, shown = [], [], []
    for s in slices:
        sub = r.data[dataset.slice_mask(r.data, s).to_numpy()]
        if len(sub) == 0:
            parts.append(f"slice {s['name']}: empty")
            shown.append({"slice": s["name"], "n": 0, "features": []})
            continue
        table = _psi_table(ref, sub, cols)
        worst.append(table[0][1])
        parts.append(f"slice {s['name']} (n={len(sub):,}): {_fmt(table, 3)}")
        shown.append({"slice": s["name"], "n": len(sub), "features": _psi_rows(table)})
    if not worst:
        return Verdict.na("every declared drift slice is empty: " + "; ".join(parts), ctx.ref_run())
    v = ctx.threshold(max(worst), "psi on " + "; ".join(parts), ctx.ref_run(), n=len(r.data))
    return _with(v, slices=shown, bands=PSI_BANDS)


@check(name="predictions_valid", level="case")
def predictions_valid(case, obs, ctx) -> Verdict:
    """One prediction per row, probabilities in [0, 1], label == (proba >= threshold)."""
    p, lab, t = np.asarray(obs.output["proba"]), obs.output["label"], obs.output["threshold"]
    if len(p) == 0:
        return Verdict.na("empty batch: no predictions to validate", ctx.ref(case))
    problems = []
    if t is None or not obs.output.get("model_sha256"):
        problems.append("response has no threshold or model_sha256")
    if bad := int((~((p >= 0) & (p <= 1))).sum()):  # NaN counts as outside
        problems.append(f"{bad} probabilities outside [0, 1] (or not a number)")
    if t is not None and (bad := sum(int(x >= t) != y for x, y in zip(p, lab, strict=True))):
        problems.append(f"{bad} labels disagree with proba >= threshold {t}")
    if problems:
        return Verdict.failed("; ".join(problems), ctx.ref(case))
    return Verdict.passed(f"{len(p)} predictions valid at threshold {t:.4f}", ctx.ref(case))


@check(name="consistent_model", level="run")
def consistent_model(cases, observations, ctx) -> Verdict:
    """Every batch was answered by the same model artefact and threshold."""
    seen = sorted(
        {(o.output.get("model_sha256"), o.output.get("threshold")) for o in observations},
        key=repr,
    )
    if len(seen) == 1 and None in seen[0]:
        return Verdict.failed(f"batches report no model_sha256/threshold: {seen}", ctx.ref_run())
    if len(seen) != 1:
        return Verdict.failed(
            f"batches came from {len(seen)} model versions: {seen}", ctx.ref_run()
        )
    sha, t = seen[0]
    model = observations[0].output.get("model")
    return Verdict.passed(
        f"all {len(observations)} batches from model {model!r} sha256 {sha[:12]}, "
        f"threshold {t:.4f}",
        ctx.ref_run(),
    )


CHECKS = (
    predictions_valid,
    consistent_model,
    auc,
    f1,
    accuracy,
    ece,
    equal_opportunity_gap,
    selection_rate_ratio,
    max_psi,
    psi_slices,
)
