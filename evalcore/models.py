"""Core value objects (pydantic): Case, TestSet, TargetConfig, Observation, Verdict.

Persistence lives in evalcore/db.py."""

import json
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Status = Literal["pass", "fail", "na", "error"]
STATUSES: tuple[str, ...] = ("pass", "fail", "na", "error")
DATA_MAX_BYTES = 64_000  # structured evidence is for display; the raw observation is stored apart

# Case fields that record *who reviewed*, not *what is tested*: excluded from the checksum.
REVIEW_FIELDS = frozenset({"reviewed", "reviewed_by", "reviewed_hash"})


class Case(BaseModel):
    """One test case. Every case starts unreviewed; only a human marks it reviewed.
    `reviewed_hash` pins the content that was reviewed: editing a case afterwards
    (in a draft or a fork) makes it unreviewed again."""

    id: str = Field(min_length=1)
    input: dict[str, Any] = Field(default_factory=dict)
    expected: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    source: Literal["human", "llm"] = "human"
    reviewed: bool = False
    reviewed_by: str | None = None
    reviewed_hash: str | None = None


class TestSet(BaseModel):
    """A named, versioned collection of cases. Published sets are frozen by checksum."""

    __test__ = False  # stop pytest trying to collect this class

    name: str = Field(min_length=1)
    plugin: str = Field(min_length=1)
    description: str = ""
    status: Literal["draft", "published"] = "draft"
    version: int | None = None
    checksum: str | None = None
    parent_version: int | None = None
    published_at: str | None = None
    cases: list[Case] = Field(default_factory=list)


class TargetConfig(BaseModel):
    """Where and what the system under test is."""

    url: str
    version: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)  # plugin-specific knobs
    timeout_s: float = 30.0


class Observation(BaseModel):
    """What a connector saw. `raw` is the full response — the evidence the report links to.
    `error` is set (by the runner) when the connector raised; output is then None."""

    output: Any = None
    raw: dict[str, Any] = Field(default_factory=dict)
    latency_ms: float | None = None
    ttft_ms: float | None = None
    error: str | None = None


class Verdict(BaseModel):
    """Outcome of one check on one case (level=case) or on a whole run (level=run).

    Four states only. `na` and `error` never carry a value: NA is never 0.

    `data` is optional structured evidence for the report UI (e.g. the table a reason was
    written from). It restates what the check measured; it never changes the status."""

    model_config = ConfigDict(frozen=True)

    status: Status
    reason: str = Field(min_length=1)
    evidence: str = Field(min_length=1)
    value: float | None = None
    ci: tuple[float, float] | None = None
    low_confidence: bool = False
    data: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _no_value_without_measurement(self) -> "Verdict":
        if self.status in ("na", "error") and (self.value is not None or self.ci is not None):
            raise ValueError(f"a '{self.status}' verdict cannot carry a value (NA is never 0)")
        nums = [self.value] if self.value is not None else []
        nums += list(self.ci or ())
        if any(not math.isfinite(x) for x in nums):
            raise ValueError("verdict value/ci must be finite (got NaN or inf)")
        if self.data is not None:
            if self.status in ("na", "error"):
                raise ValueError(f"a '{self.status}' verdict cannot carry data (nothing measured)")
            try:
                size = len(json.dumps(self.data, allow_nan=False))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"verdict data must be finite, JSON-serialisable: {exc}") from exc
            if size > DATA_MAX_BYTES:
                raise ValueError(f"verdict data is {size:,} bytes (max {DATA_MAX_BYTES:,})")
        return self

    @classmethod
    def passed(cls, reason: str, evidence: str, **kw: Any) -> "Verdict":
        return cls(status="pass", reason=reason, evidence=evidence, **kw)

    @classmethod
    def failed(cls, reason: str, evidence: str, **kw: Any) -> "Verdict":
        return cls(status="fail", reason=reason, evidence=evidence, **kw)

    @classmethod
    def na(cls, reason: str, evidence: str) -> "Verdict":
        return cls(status="na", reason=reason, evidence=evidence)

    @classmethod
    def error(cls, reason: str, evidence: str) -> "Verdict":
        return cls(status="error", reason=reason, evidence=evidence)


# A run-level aggregate is a Verdict carrying value/ci; the alias keeps the documented name.
Metric = Verdict
