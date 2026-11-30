"""The ML connector keeps one connection per target origin (no TCP+TLS setup per batch)."""

import httpx

from plugins.ml import connector


def test_one_client_per_origin_is_reused(monkeypatch):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"predictions": []})

    a = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(connector, "_CLIENTS", {"https://ml.example": a})
    connector.post("https://ml.example/predict", params={"model": "gbm"}, json={})
    connector.post("https://ml.example/predict", params={"model": "gbm"}, json={})
    assert connector._CLIENTS == {"https://ml.example": a}  # same client, no new one
    assert seen == ["https://ml.example/predict?model=gbm"] * 2
    other = "https://ml2.example:8443"
    monkeypatch.setattr(httpx.Client, "post", lambda self, url, **kw: httpx.Response(200))
    connector.post(f"{other}/predict", json={})
    assert set(connector._CLIENTS) == {"https://ml.example", other}  # origins never share
