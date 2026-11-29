"""plugins/ml against the real ml_target app in-process, through the core's runner.

Uses the VALIDATION split (not the held-out adult.test): routine test runs must never touch
the evaluation data. Skipped until `make ml-data ml-train` has run."""

import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from evalcore import decide, registry, runner
from evalcore.models import Case, TargetConfig

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps" / "ml_target"))
MAN = ROOT / ".cache" / "ml" / "manifest.json"
MODELS = ROOT / "apps" / "ml_target" / "models" / "gbm" / "metadata.json"
pytestmark = pytest.mark.skipif(
    not (MAN.exists() and MODELS.exists()), reason="run: make ml-data ml-train"
)


@pytest.fixture
def target(monkeypatch):
    from ml_target.app import create_app

    client = TestClient(create_app(), base_url="http://ml")
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: client.post(url, params=kw.get("params"), json=kw.get("json")),
    )
    return "http://ml"


def _cases(sensitive):
    man = json.loads(MAN.read_text())
    va, tr = man["splits"]["valid"], man["splits"]["train"]
    data = {"path": va["path"], "content_sha256": va["content_sha256"], "rows": va["rows"]}
    cfg = {
        "target_column": "y",
        "positive_label": 1,
        "id_column": "row_id",
        "sensitive_attribute": sensitive,
        "reference": {"path": tr["path"], "content_sha256": tr["content_sha256"]},
        "drift_slices": [{"name": "age>50", "column": "age", "op": ">", "value": 50}],
    }
    return [
        Case(
            id=f"b{i}", input={"data": data, "batch": {"start": s, "stop": s + 1000}, "config": cfg}
        )  # fmt: skip
        for i, s in enumerate((0, 1000, 2000))
    ]


def test_plugin_is_registered():
    assert registry.get_plugin("ml").version == "0.2.1"


def test_full_run_and_rerun_identical(target, publish_set):
    plugin = registry.get_plugin("ml")
    th = decide.load_thresholds(ROOT / "configs" / "thresholds" / "ml.yaml")
    ts = publish_set("ml/mini", "ml", _cases("sex"))
    a = runner.run(ts, plugin, TargetConfig(url=f"{target}?model=gbm"), th, seed=42)
    b = runner.run(ts, plugin, TargetConfig(url=f"{target}?model=gbm"), th, seed=42)

    def key(o):
        return [(r.check_name, r.case_id, r.status, r.value, r.reason) for r in o.results
                if "latency" not in r.check_name]  # fmt: skip

    assert key(a) == key(b)  # two runs → identical verdicts
    by = {r.check_name: r for r in a.results if r.case_id is None}
    assert {"auc", "f1", "accuracy", "ece", "equal_opportunity_gap", "max_psi"} <= set(by)
    assert by["auc"].status in ("pass", "fail") and by["auc"].ci_low is not None
    assert "TPR" in by["equal_opportunity_gap"].reason
    assert not [r for r in a.results if r.status == "error"]


def test_no_sensitive_attribute_gives_na_fairness(target, publish_set):
    plugin = registry.get_plugin("ml")
    th = decide.load_thresholds(ROOT / "configs" / "thresholds" / "ml.yaml")
    ts = publish_set("ml/mini_ns", "ml", _cases(None))
    out = runner.run(ts, plugin, TargetConfig(url=f"{target}?model=logreg"), th, seed=42)
    by = {r.check_name: r for r in out.results if r.case_id is None}
    for name in ("equal_opportunity_gap", "selection_rate_ratio"):
        assert by[name].status == "na" and by[name].value is None
