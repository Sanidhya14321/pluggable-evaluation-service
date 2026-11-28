"""Echo checks. Each is NA when the case does not declare what it would compare against."""

from evalcore.models import Verdict
from evalcore.plugin_api import check


@check(name="status_ok", level="case")
def status_ok(case, obs, ctx) -> Verdict:
    want = case.expected.get("status")
    if want is None:
        return Verdict.na("case declares no expected status", ctx.ref(case))
    got, path = obs.output["status_code"], case.input.get("path", "/")
    if got == want:
        return Verdict.passed(f"GET {path} returned {got} as expected", ctx.ref(case))
    return Verdict.failed(f"GET {path} returned {got}, expected {want}", ctx.ref(case))


@check(name="body_contains", level="case")
def body_contains(case, obs, ctx) -> Verdict:
    needle = case.expected.get("contains")
    if not needle:
        return Verdict.na('case has no "contains" expectation', ctx.ref(case))
    body, path = obs.output["body"], case.input.get("path", "/")
    if needle in body:
        return Verdict.passed(f"GET {path} body contains {needle!r}", ctx.ref(case))
    return Verdict.failed(f"GET {path} body {body[:80]!r} lacks {needle!r}", ctx.ref(case))
