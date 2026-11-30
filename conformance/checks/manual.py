"""manual: a person confirms. Passes only with a confirmation younger than the expiry (default
7 days); otherwise PENDING, which never counts as a pass."""

from datetime import UTC, datetime, timedelta

from conformance.model import CheckResult

T = "manual"


def run(spec, ctx) -> CheckResult:
    rule = spec["_rule"]
    days = ctx.defaults.get("manual_expiry_days", 7)
    conf = ctx.confirmations.get(rule)
    if not conf:
        return CheckResult(T, "pending", f"awaiting confirmation: {spec['prompt']}")
    at = datetime.fromisoformat(conf["at"])
    age = datetime.now(UTC) - at
    who = f"{conf['by']} on {at:%Y-%m-%d %H:%M} UTC"
    if age < -timedelta(minutes=5):  # a future date would never expire; allow clock skew
        return CheckResult(
            T, "pending", f"confirmation by {who} is dated in the future; re-confirm"
        )
    if age > timedelta(days=days):
        return CheckResult(
            T, "pending", f"confirmation by {who} expired ({age.days} days > {days}); re-confirm"
        )
    return CheckResult.ok(T, f"confirmed by {who}: {conf.get('note', '')}".strip(), str(conf))
