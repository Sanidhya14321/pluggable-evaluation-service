from types import SimpleNamespace

import pytest

from evalcore import decide


def _thr(value, cfg, **kw):
    return decide.apply_threshold(value, cfg, check_name="m", reason="r", evidence="run/1", **kw)


def _row(check, status):
    return SimpleNamespace(
        check_name=check, status=status, value=None, ci_low=None, ci_high=None,
        low_confidence=False, reason="r",
    )  # fmt: skip


def test_threshold_boundary_passes():
    assert _thr(0.8, {"min": 0.8}).status == "pass"
    assert _thr(500.0, {"max": 500}).status == "pass"
    assert _thr(0.7999, {"min": 0.8}).status == "fail"
    assert _thr(5.0, {"min": 1, "max": 4}).status == "fail"


def test_threshold_reason_names_bound():
    assert "violates >= 0.8" in _thr(0.5, {"min": 0.8}).reason


def test_low_confidence_small_n_or_straddle():
    assert _thr(0.9, {"min": 0.8}, n=10).low_confidence
    assert _thr(0.9, {"min": 0.8}, n=100, ci=(0.75, 0.95)).low_confidence
    assert not _thr(0.9, {"min": 0.8}, n=100, ci=(0.85, 0.95)).low_confidence


def test_missing_threshold_or_nan_raises():
    with pytest.raises(decide.ThresholdError):
        _thr(0.9, {})
    with pytest.raises(decide.ThresholdError):
        _thr(float("nan"), {"min": 0.1})


def test_error_counts_as_fail_even_with_zero_bar():
    rows = [_row("c", "pass"), _row("c", "error")]
    d = decide.decide(rows, {"c": {"min_pass_rate": 0.0}}, {"c": "case"}, seed=1)
    assert d.checks[0].status == "error" and not d.certified


def test_non_required_failure_does_not_block():
    rows = [_row("a", "pass"), _row("b", "fail")]
    th = {"a": {}, "b": {"required": False}}
    d = decide.decide(rows, th, {"a": "case", "b": "case"}, seed=1)
    assert d.certified


def test_required_na_does_not_block_but_nothing_passing_does():
    rows = [_row("a", "pass"), _row("b", "na")]
    assert decide.decide(rows, {}, {"a": "case", "b": "case"}, seed=1).certified
    rows = [_row("b", "na")]
    assert not decide.decide(rows, {}, {"b": "case"}, seed=1).certified


def test_load_thresholds_validates(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text("checks:\n  a: {min: 1}\n  b:\n")
    assert decide.load_thresholds(p) == {"a": {"min": 1}, "b": {}}
    p.write_text("checks:\n  a: {minimum: 1}\n")
    with pytest.raises(decide.ThresholdError, match="unknown keys"):
        decide.load_thresholds(p)
    with pytest.raises(decide.ThresholdError, match="not found"):
        decide.load_thresholds(tmp_path / "missing.yaml")


@pytest.mark.parametrize(
    "body, match",
    [
        ("a: {min_pass_rate: 0}", "min_pass_rate must be in"),
        ("a: {min_pass_rate: -1}", "min_pass_rate must be in"),
        ("a: {min_pass_rate: 1.5}", "min_pass_rate must be in"),
        ("a: {min_pass_rate: high}", "finite number"),
        ("a: {max: .nan}", "finite number"),
        ("a: {min: true}", "finite number"),
        ("a: 500", "expected a mapping"),
        ("a: {required: 'yes'}", "required must be"),
        ("a: {min: 5, max: 1}", "min 5 > max 1"),
    ],
)
def test_dishonest_or_malformed_thresholds_rejected(tmp_path, body, match):
    p = tmp_path / "t.yaml"
    p.write_text("checks:\n  " + body + "\n")
    with pytest.raises(decide.ThresholdError, match=match):
        decide.load_thresholds(p)


def test_error_summary_carries_no_value():
    rows = [_row("c", "pass"), _row("c", "error")]
    s = decide.decide(rows, {}, {"c": "case"}, seed=1).checks[0]
    assert s.status == "error" and s.value is None and s.ci is None


@pytest.mark.parametrize("body", ["- a\n- b\n", "checks: [unclosed\n", "just a string\n"])
def test_malformed_yaml_is_a_threshold_error(tmp_path, body):
    p = tmp_path / "t.yaml"
    p.write_text(body)
    with pytest.raises(decide.ThresholdError):
        decide.load_thresholds(p)
