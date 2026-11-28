"""The plugin contract: Connector protocol, Check base + @check decorator, Plugin bundle and
the CheckContext every check receives. Plugins import from here; the core never imports them."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

import numpy as np

from evalcore import decide, stats
from evalcore.models import Case, Observation, TargetConfig, Verdict

Level = Literal["case", "run"]

# Run-level metrics the runner computes for every plugin; gate them in thresholds YAML.
BUILTIN_METRICS: dict[str, tuple[str, int]] = {
    "latency_p50_ms": ("latency_ms", 50),
    "latency_p95_ms": ("latency_ms", 95),
    "ttft_p50_ms": ("ttft_ms", 50),
    "ttft_p95_ms": ("ttft_ms", 95),
}


@runtime_checkable
class Connector(Protocol):
    """Calls the target for one case. Measure latency with time.perf_counter; put the full
    response in `raw`. Do not catch exceptions — the runner records them as `error`."""

    name: str

    def invoke(self, case: Case, target: TargetConfig) -> Observation: ...


class Check(ABC):
    """level="case": evaluate(case, observation, ctx) once per case.
    level="run":  evaluate(cases, observations, ctx) once, over successful observations."""

    name: str
    level: Level

    @abstractmethod
    def evaluate(self, subject: Any, observed: Any, ctx: "CheckContext") -> Verdict: ...


class FunctionCheck(Check):
    """A Check backed by a plain function — what @check produces."""

    def __init__(self, name: str, level: Level, fn: Callable[..., Verdict]):
        if level not in ("case", "run"):
            raise ValueError(f"level must be 'case' or 'run', got {level!r}")
        self.name, self.level, self.fn = name, level, fn

    def evaluate(self, subject: Any, observed: Any, ctx: "CheckContext") -> Verdict:
        return self.fn(subject, observed, ctx)

    def __repr__(self) -> str:
        return f"<check {self.name} ({self.level})>"


def check(name: str, level: Level = "case") -> Callable[[Callable[..., Verdict]], FunctionCheck]:
    """`@check(name="x", level="case")  def x(case, obs, ctx) -> Verdict: ...`"""

    def wrap(fn: Callable[..., Verdict]) -> FunctionCheck:
        return FunctionCheck(name, level, fn)

    return wrap


@dataclass(frozen=True)
class Plugin:
    name: str
    version: str
    connector: Connector
    checks: Sequence[Check] = ()

    def __post_init__(self) -> None:
        names = [c.name for c in self.checks]
        if len(names) != len(set(names)):
            raise ValueError(f"plugin {self.name}: duplicate check names {names}")
        if clash := set(names) & set(BUILTIN_METRICS):
            raise ValueError(f"plugin {self.name}: {sorted(clash)} are built-in metric names")


@dataclass
class CheckContext:
    """Handed to every check: evidence pointers, its thresholds, seeded randomness."""

    run_id: str
    check_name: str
    threshold_cfg: dict[str, Any] | None
    seed: int
    rng: np.random.Generator = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed)

    def ref(self, case: Case) -> str:
        """Evidence pointer for one case, e.g. run/42/case/q17."""
        return f"run/{self.run_id}/case/{case.id}"

    def ref_run(self) -> str:
        return f"run/{self.run_id}/check/{self.check_name}"

    def bootstrap(
        self, stat_fn: Callable[[np.ndarray], float], data: Sequence[Any]
    ) -> tuple[float, tuple[float, float]]:
        """(point estimate, seeded 95% bootstrap CI, n=1000)."""
        return float(stat_fn(np.asarray(data))), stats.bootstrap_ci(data, stat_fn, seed=self.seed)

    def threshold(
        self,
        value: float,
        reason: str,
        evidence: str,
        *,
        ci: tuple[float, float] | None = None,
        n: int | None = None,
    ) -> Verdict:
        """pass/fail against this check's min/max from thresholds YAML. Raises (→ error) if
        no threshold is configured or value is NaN."""
        return decide.apply_threshold(
            value,
            self.threshold_cfg,
            check_name=self.check_name,
            reason=reason,
            evidence=evidence,
            ci=ci,
            n=n,
        )
