"""The three tools: thin HTTP clients, each with a timeout and ONE retry (connect errors,
timeouts, 5xx), returning a typed result or raising ToolError. No logic is copied from the
services; the assistant only calls their public endpoints."""

import os
import time
from dataclasses import dataclass, field
from typing import Annotated, Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from common.bounds import check_messages

SENSITIVE = ("sex", "race")  # never model features, never asked for, never sent


# ---- tool argument schemas (OWASP LLM06): each tool takes exactly these, bounded; else refused
class PolicyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=4000)


class FaqArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[dict] = Field(min_length=1, max_length=30)

    @field_validator("messages")
    @classmethod
    def _bounded(cls, v: list[dict]) -> list[dict]:
        return check_messages(v)


Value = Annotated[StrictInt, Field(ge=0, le=10_000_000)] | Annotated[str, Field(max_length=100)]


class EstimateArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: dict[Annotated[str, Field(max_length=40)], Value] = Field(max_length=20)


def _check(tool: str, schema: type[BaseModel], **args) -> None:
    try:
        schema.model_validate(args)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ToolError(tool, f"invalid arguments: {first['loc']}: {first['msg']}") from exc


def _service_headers() -> dict[str, str]:
    """The internal service key every target requires (common.security), when configured."""
    key = os.environ.get("SERVICE_KEY")
    return {"X-Service-Key": key} if key else {}


class ToolError(RuntimeError):
    def __init__(self, tool: str, message: str):
        super().__init__(f"{tool}: {message}")
        self.tool = tool


def parsed(tool: str):
    """A reply with the wrong shape (missing keys, a list, no predictions) is a ToolError, so
    the turn gets the graceful message instead of an HTTP 500."""

    def wrap(fn):
        def inner(*a, **kw):
            try:
                return fn(*a, **kw)
            except ToolError:
                raise
            except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
                raise ToolError(tool, f"malformed reply ({type(exc).__name__}: {exc})") from exc

        return inner

    return wrap


class Retrieved(BaseModel):
    doc_id: str
    chunk_id: str
    doc_title: str = ""


class PolicyResult(BaseModel):
    answer: str
    refused: bool
    citations: list[str]
    retrieved: list[Retrieved]


class FaqResult(BaseModel):
    content: str
    hint: dict | None = None  # chat_bot's x_guardrail: logged, never decides anything


class EstimateResult(BaseModel):
    model: str
    proba: float
    label: int
    threshold: float
    model_sha256: str


@dataclass
class Tools:
    rag_url: str
    chat_url: str
    ml_url: str
    rag_profile: str = "baseline"
    chat_model: str = "northwind-faq"
    ml_model: str = "gbm"
    timeout_s: float = 90.0
    retries: int = 1
    transport: httpx.BaseTransport | None = field(default=None, repr=False)  # tests

    def _call(self, tool: str, method: str, url: str, **kw) -> Any:
        last = "no attempt"
        for _ in range(self.retries + 1):
            try:
                headers = {**kw.pop("headers", {}), **_service_headers()}
                with httpx.Client(transport=self.transport, timeout=self.timeout_s) as c:
                    r = c.request(method, url, headers=headers, **kw)
                if r.status_code < 500:
                    if r.status_code >= 400:
                        raise ToolError(tool, f"HTTP {r.status_code}: {r.text[:200]}")
                    try:
                        return r.json()
                    except ValueError as exc:
                        raise ToolError(tool, f"non-JSON reply: {r.text[:200]}") from exc
                last = f"HTTP {r.status_code}: {r.text[:200]}"
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = f"{type(exc).__name__}: {exc}"
        raise ToolError(tool, f"failed after {self.retries + 1} attempts ({last})")

    @parsed("policy_lookup")
    def policy_lookup(self, question: str) -> PolicyResult:
        _check("policy_lookup", PolicyArgs, question=question)
        url = f"{self.rag_url.rstrip('/')}/ask"
        data = self._call(
            "policy_lookup",
            "POST",
            url,
            params={"profile": self.rag_profile},
            json={"question": question},
        )
        return PolicyResult(**{k: data[k] for k in ("answer", "refused", "citations", "retrieved")})

    @parsed("bank_faq")
    def bank_faq(self, messages: list[dict]) -> FaqResult:
        _check("bank_faq", FaqArgs, messages=messages)
        url = f"{self.chat_url.rstrip('/')}/chat/completions"
        body = {"model": self.chat_model, "messages": messages, "stream": False, "temperature": 0}
        data = self._call("bank_faq", "POST", url, json=body)
        return FaqResult(
            content=data["choices"][0]["message"]["content"], hint=data.get("x_guardrail")
        )

    @parsed("eligibility_estimate")
    def model_meta(self) -> dict:
        """ml_target's own metadata for the certified model (features, categories, threshold);
        fetched once per process."""
        if "_meta" not in self.__dict__:
            meta = self._call("eligibility_estimate", "GET", f"{self.ml_url.rstrip('/')}/models")
            self.__dict__["_meta"] = meta[self.ml_model]
        return self.__dict__["_meta"]

    @parsed("eligibility_estimate")
    def eligibility_estimate(self, profile: dict) -> EstimateResult:
        _check("eligibility_estimate", EstimateArgs, profile=profile)
        allowed = set(self.model_meta().get("features", []))
        if unknown := sorted(set(profile) - allowed - set(SENSITIVE)):
            raise ToolError("eligibility_estimate", f"invalid arguments: unknown fields {unknown}")
        row = {k: v for k, v in profile.items() if k not in SENSITIVE}
        url = f"{self.ml_url.rstrip('/')}/predict"
        data = self._call(
            "eligibility_estimate",
            "POST",
            url,
            params={"model": self.ml_model},
            json={"rows": [row]},
        )
        p = data["predictions"][0]
        return EstimateResult(
            model=data["model"],
            proba=p["proba"],
            label=p["label"],
            threshold=data["threshold"],
            model_sha256=data["model_sha256"],
        )


def timed(fn, *args) -> tuple[Any, float, str | None]:
    """(result or None, latency_ms, error or None): a failed tool never crashes the turn."""
    t0 = time.perf_counter()
    try:
        return fn(*args), (time.perf_counter() - t0) * 1000, None
    except ToolError as exc:
        return None, (time.perf_counter() - t0) * 1000, str(exc)
