"""Sends one case's batch of rows to POST {base}/predict and returns the predictions.

Target URL: http://host:8002?model=gbm (query params from the URL win over target.params).
Every column except the target and the id column is sent (sex/race are part of the record;
the service declares that it ignores them). The label is never sent. Row ids are sent as
"ids" and must come back on the predictions in the same order: the alignment check in
checks.rows() then compares what the TARGET returned with the pinned data.

Connections: one kept-alive client per target origin, as a real caller would hold. Each
batch's latency is still its full request/response time; only the first batch also pays
TCP+TLS setup (2026-11-30: a new connection per batch added ~3 round trips between the
Singapore evaluator and the Sydney target to every batch)."""

import time
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from evalcore.models import Case, Observation, TargetConfig
from plugins.ml import dataset

_CLIENTS: dict[str, httpx.Client] = {}  # scheme://host:port → kept-alive client


def post(url: str, **kw) -> httpx.Response:
    """POST over the kept-alive client for this URL's origin."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    client = _CLIENTS.get(origin)
    if client is None:
        client = _CLIENTS[origin] = httpx.Client()
    return client.post(url, **kw)


def split_target(target: TargetConfig) -> tuple[str, dict[str, str]]:
    parts = urlsplit(target.url)
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    base = urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
    return base, {**{k: str(v) for k, v in target.params.items()}, **query}


def payload_rows(case: Case) -> tuple[list[str], list[dict]]:
    cfg = case.input["config"]
    df = dataset.batch(case.input)
    feats = df.drop(columns=[cfg["target_column"], cfg["id_column"]])
    return df[cfg["id_column"]].tolist(), feats.to_dict("records")


class MlHttpConnector:
    name = "ml-http"

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        base, params = split_target(target)
        ids, rows = payload_rows(case)
        t0 = time.perf_counter()
        r = post(
            f"{base}/predict",
            params=params,
            json={"rows": rows, "ids": ids},
            headers=target.headers,
            timeout=target.timeout_s,
        )
        latency = (time.perf_counter() - t0) * 1000
        r.raise_for_status()
        body = r.json()
        preds = body["predictions"]
        if len(preds) != len(rows):
            raise ValueError(f"sent {len(rows)} rows, got {len(preds)} predictions")
        echoed = [p.get("id") for p in preds]
        if None in echoed:
            raise ValueError("target did not echo row ids; cannot verify prediction order")
        return Observation(
            output={
                "row_ids": echoed,
                "proba": [float(p["proba"]) for p in preds],
                "label": [int(p["label"]) for p in preds],
                "model": body.get("model"),
                "model_sha256": body.get("model_sha256"),
                "threshold": body.get("threshold"),
            },
            raw=body,
            latency_ms=latency,
        )
