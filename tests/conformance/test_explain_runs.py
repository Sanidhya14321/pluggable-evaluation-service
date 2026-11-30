"""explain_runs: names each component's failing checks and connector errors, read-only."""

import json
from datetime import UTC, datetime

from sqlmodel import Session

from conformance.tools import explain_runs
from evalcore import db
from evalcore.db import Release, Result, Run


def _seed(path) -> str:
    url = f"sqlite:///{path}"
    eng = db.get_engine(url)
    now = datetime.now(UTC)
    with Session(eng) as s:
        s.add(
            Run(
                id="r1",
                plugin="rag",
                plugin_version="1",
                testset_name="rag/policies",
                testset_version=2,
                testset_checksum="c",
                target_url="https://rag",
                target_version="rag_bot@abc",
                config_hash="h",
                seed=42,
                started_at=now,
                finished_at=now,
                certified=False,
                metrics_json=json.dumps({"latency_ms": {"p50": 10, "p95": 20, "n": 3}}),
            )
        )
        s.add(
            Run(
                id="r2",
                plugin="chat",
                plugin_version="1",
                testset_name="chat/banking",
                testset_version=2,
                testset_checksum="c",
                target_url="https://chat",
                target_version=None,
                config_hash="h",
                seed=42,
                started_at=now,
                finished_at=now,
                certified=False,
            )
        )
        s.flush()
        s.add(
            Result(
                run_id="r1",
                check_name="__connector__",
                level="case",
                case_id="q1",
                status="error",
                reason="connector 'rag-http' failed: 401 service key required",
                evidence="run/r1/case/q1",
            )
        )
        comps = [{"name": "rag", "required": True, "run_id": "r1"}]
        s.add(
            Release(
                id="rel",
                name="n",
                manifest_hash="m",
                created_at=now,
                certified=False,
                components_json=json.dumps({"reason": "rag not certified", "components": comps}),
            )
        )
        s.commit()
    eng.dispose()
    return url


def test_explains_the_latest_release_and_lists_rule7_gaps(tmp_path, monkeypatch, capsys):
    url = _seed(tmp_path / "e.db")
    monkeypatch.setenv("CONFORMANCE_DATABASE_URL", url)
    assert explain_runs.main() == 0
    out = capsys.readouterr().out
    assert "latest release rel" in out and "rag not certified" in out
    assert "p95=20" in out and "error __connector__" in out
    assert "connector: connector 'rag-http' failed: 401 service key required" in out
    assert "runs lacking reproducibility fields (R83): 1" in out and "'r2'" in out


def test_no_database_is_not_a_crash(monkeypatch, capsys):
    monkeypatch.delenv("CONFORMANCE_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert explain_runs.main() == 0 and "no database configured" in capsys.readouterr().out
