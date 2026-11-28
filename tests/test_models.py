import pytest
from pydantic import ValidationError

from evalcore.models import Case, Observation, Verdict


def test_na_with_numeric_value_is_rejected():
    with pytest.raises(ValidationError, match="NA is never 0"):
        Verdict(status="na", reason="not applicable", evidence="run/1/case/a", value=0.0)


def test_error_with_value_is_rejected():
    with pytest.raises(ValidationError):
        Verdict(status="error", reason="boom", evidence="run/1/case/a", value=1.0)


def test_na_constructor_has_no_value():
    v = Verdict.na("no gold label", "run/1/case/a")
    assert v.status == "na" and v.value is None and v.ci is None


def test_only_four_states():
    with pytest.raises(ValidationError):
        Verdict(status="maybe", reason="r", evidence="e")


@pytest.mark.parametrize("field", ["reason", "evidence"])
def test_reason_and_evidence_must_be_non_empty(field):
    kw = {"reason": "r", "evidence": "e", field: ""}
    with pytest.raises(ValidationError):
        Verdict.passed(**kw)


def test_verdict_is_immutable():
    v = Verdict.passed("ok", "run/1")
    with pytest.raises(ValidationError):
        v.status = "fail"


def test_new_cases_default_to_unreviewed():
    c = Case(id="x")
    assert (c.reviewed, c.reviewed_by, c.source) == (False, None, "human")


def test_observation_error_shape():
    o = Observation(error="ConnectionError: down")
    assert o.output is None and o.latency_ms is None


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_values_rejected(bad):
    with pytest.raises(ValidationError, match="finite"):
        Verdict.passed("r", "e", value=bad)
    with pytest.raises(ValidationError, match="finite"):
        Verdict.passed("r", "e", value=1.0, ci=(0.0, bad))
