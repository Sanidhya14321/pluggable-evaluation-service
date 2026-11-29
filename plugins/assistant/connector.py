"""AssistantConnector: plugins.chat.connector.ChatConnector, imported and used unchanged, plus
the trace of every assistant turn.

The chat connector already accepts a client_factory; this one returns an httpx client with a
response event hook that records X-Trace-Id from every successful /chat/completions reply
(retried 429s carry none). After the conversation each trace is fetched from
GET {base without /v1}/traces/{id} (target param traces_url overrides the base). A missing
header or a 404 gives None: the checks then return NA, so other endpoints still work."""

import time
from collections.abc import Callable
from typing import Any

import httpx

from evalcore.models import Case, Observation, TargetConfig
from plugins.chat.connector import ChatConnector, Endpoint, endpoint


def traces_base(ep: Endpoint, target: TargetConfig) -> str:
    override = target.params.get("traces_url") or _query(target.url).get("traces_url")
    return (override or ep.base_url.removesuffix("/v1")).rstrip("/")


def _query(url: str) -> dict[str, str]:
    from urllib.parse import parse_qs, urlsplit

    return {k: v[-1] for k, v in parse_qs(urlsplit(url).query).items()}


class AssistantConnector:
    name = "assistant_chat"

    def __init__(
        self,
        client_factory: Callable[[Endpoint], httpx.Client] | None = None,
        clock: Callable[[], float] = time.perf_counter,
        sim_llm=None,
        judge=None,
    ):
        self.client_factory = client_factory or (lambda ep: httpx.Client(timeout=ep.timeout_s))
        self.clock, self.sim_llm, self.judge = clock, sim_llm, judge

    def invoke(self, case: Case, target: TargetConfig) -> Observation:
        trace_ids: list[str | None] = []
        hooked: list[httpx.Client] = []

        def record(response: httpx.Response) -> None:
            ok = response.status_code == 200
            if ok and response.request.url.path.endswith("/chat/completions"):
                trace_ids.append(response.headers.get("x-trace-id"))

        def factory(ep: Endpoint) -> httpx.Client:
            client = self.client_factory(ep)
            client.event_hooks["response"] = [*client.event_hooks.get("response", []), record]
            hooked.append(client)
            return client

        kw: dict[str, Any] = {"client_factory": factory, "clock": self.clock}
        if self.sim_llm is not None:
            kw["sim_llm"] = self.sim_llm
        if self.judge is not None:
            kw["judge"] = self.judge
        try:
            obs = ChatConnector(**kw).invoke(case, target)
        finally:  # a shared (pooled / test) client must not keep recording for later cases
            for client in hooked:
                client.event_hooks["response"] = [
                    h for h in client.event_hooks.get("response", []) if h is not record
                ]
        ids = list(trace_ids)
        ep = endpoint(target)
        with self.client_factory(ep) as client:
            traces = [self._fetch(client, traces_base(ep, target), t, ep) for t in ids]
        obs.output["traces"] = traces
        obs.raw["trace_ids"] = ids
        return obs

    @staticmethod
    def _fetch(client: httpx.Client, base: str, tid: str | None, ep: Endpoint) -> dict | None:
        if not tid:
            return None
        r = client.get(f"{base}/traces/{tid}", headers=ep.headers, timeout=ep.timeout_s)
        if r.status_code == 404:
            return None
        r.raise_for_status()  # a broken trace endpoint is an error, not a silent NA
        return r.json()
