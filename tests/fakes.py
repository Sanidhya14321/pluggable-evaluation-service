"""A stub plugin used by core tests. Loaded through a real EntryPoint in test_registry, so
it exercises discovery exactly as an installed plugin would."""

from evalcore.models import Observation, Verdict
from evalcore.plugin_api import Plugin, check


class FakeConnector:
    """output = case.input["x"]; latency/ttft from case.input; raises for ids in fail_ids."""

    name = "fake"

    def __init__(self, fail_ids=frozenset()):
        self.fail_ids = set(fail_ids)

    def invoke(self, case, target):
        if case.id in self.fail_ids:
            raise ConnectionError("target down")
        x = case.input.get("x")
        return Observation(
            output=x,
            raw={"x": x, "url": target.url},
            latency_ms=float(case.input.get("ms", 10)),
            ttft_ms=case.input.get("ttft"),
        )


@check(name="x_positive", level="case")
def x_positive(case, obs, ctx) -> Verdict:
    if obs.output is None:
        return Verdict.na("case has no x", ctx.ref(case))
    if obs.output > 0:
        return Verdict.passed(f"x={obs.output} > 0", ctx.ref(case))
    return Verdict.failed(f"x={obs.output} is not > 0", ctx.ref(case))


@check(name="boom", level="case")
def boom(case, obs, ctx) -> Verdict:
    raise RuntimeError("check exploded")


@check(name="x_sum", level="run")
def x_sum(cases, observations, ctx) -> Verdict:
    xs = [o.output for o in observations if o.output is not None]
    if not xs:
        return Verdict.na("no x values", ctx.ref_run())
    return ctx.threshold(float(sum(xs)), f"sum of x over {len(xs)} cases", ctx.ref_run())


def make(*checks, fail_ids=frozenset()) -> Plugin:
    return Plugin("fake", "0.0.1", FakeConnector(fail_ids), checks or (x_positive,))


plugin = make()
