"""Results of conformance checks. Same honesty rules as the app: a crash is ERROR, and ERROR
counts as fail. A manual check without a fresh confirmation is PENDING, which is not a pass."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

CheckStatus = Literal["pass", "fail", "error", "pending"]
RuleStatus = Literal["PASS", "FAIL", "ERROR", "MANUAL-PENDING"]


@dataclass
class CheckResult:
    type: str
    status: CheckStatus
    reason: str
    evidence: str = ""  # raw output the reason was written from (truncated when stored)

    @classmethod
    def ok(cls, type_: str, reason: str, evidence: str = "") -> CheckResult:
        return cls(type_, "pass", reason, evidence)

    @classmethod
    def bad(cls, type_: str, reason: str, evidence: str = "") -> CheckResult:
        return cls(type_, "fail", reason, evidence)


@dataclass
class RuleResult:
    id: str
    area: str
    requirement: str
    severity: str
    status: RuleStatus
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def reason(self) -> str:
        """The first non-passing check's reason (what the table shows)."""
        if not self.checks:
            return "rule has no checks: nothing proven"
        for c in self.checks:
            if c.status != "pass":
                return f"[{c.type}] {c.reason}"
        return "all checks pass"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["reason"] = self.reason
        return d


def rule_status(checks: list[CheckResult]) -> RuleStatus:
    """FAIL beats ERROR beats PENDING; a rule with no checks is an ERROR, never a pass."""
    states = {c.status for c in checks}
    if not checks:
        return "ERROR"
    if "fail" in states:
        return "FAIL"
    if "error" in states:
        return "ERROR"
    if "pending" in states:
        return "MANUAL-PENDING"
    return "PASS"


def exit_code(rules: list[RuleResult]) -> int:
    """0 only if every `must` rule passes (pending manual confirmations do not). Checking no
    rules at all (e.g. a --rule typo) proves nothing: 1."""
    if not rules:
        return 1
    return 0 if all(r.status == "PASS" for r in rules if r.severity == "must") else 1
