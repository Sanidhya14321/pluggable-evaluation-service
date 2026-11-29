"""scripts/eval/rag_eval.py: a stale or missing report must never pass as 'identical'."""

import importlib.util
from argparse import Namespace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rag_eval", ROOT / "scripts" / "eval" / "rag_eval.py")
re_ = importlib.util.module_from_spec(spec)
spec.loader.exec_module(re_)


def _rep(run_id):
    res = [{"check": "mrr", "case_id": "q1", "status": "pass", "value": 1.0, "reason": "r"}]
    return {
        "run": {
            "id": run_id,
            "testset_name": "s",
            "testset_version": 1,
            "testset_checksum": "c" * 64,
            "seed": 42,
            "plugin_version": "0",
        },
        "certified": True,
        "decision_reason": "ok",
        "checks": [],
        "results": res,
        "metrics": {},
    }


def _runs(ids, exits=(0, 1, 0)):
    return [
        {"name": n, "report": _rep(i), "exit": e, "cmd": "run"}
        for n, i, e in zip(("baseline", "naive", "baseline_rerun"), ids, exits, strict=True)
    ]


def _finish(tmp_path, runs):
    with pytest.raises(SystemExit) as e:
        re_.finish(Namespace(corpus="synthetic", expect=None), "s", tmp_path, runs)
    return e.value.code


def test_fresh_identical_runs_pass(tmp_path):
    assert _finish(tmp_path, _runs(["a", "b", "c"])) == 0


def test_repeated_run_id_means_a_stale_report_and_fails(tmp_path):
    # the rerun's report is the baseline's file read again: verdicts "match" trivially
    assert _finish(tmp_path, _runs(["a", "b", "a"])) == 1


def test_config_error_exit_2_fails_even_if_reports_match(tmp_path):
    assert _finish(tmp_path, _runs(["a", "b", "c"], exits=(0, 1, 2))) == 1


def test_connector_errors_make_the_run_incomplete_even_if_identical(tmp_path):
    # quota exhausted: every case 502s in BOTH baseline runs, so they "match" - still a failure
    runs = _runs(["a", "b", "c"])
    for r in runs:
        r["report"]["results"].append(
            {
                "check": "__connector__",
                "case_id": "q1",
                "status": "error",
                "value": None,
                "reason": "502",
            }
        )
    assert _finish(tmp_path, runs) == 1


def test_one_extra_row_is_one_difference_not_a_cascade():
    a, b = _rep("a"), _rep("b")
    a["results"].insert(
        0,
        {
            "check": "__connector__",
            "case_id": "q0",
            "status": "error",
            "value": None,
            "reason": "502",
        },
    )
    ka, kb = re_.verdict_key(a), re_.verdict_key(b)
    assert [k for k in ka.keys() | kb.keys() if ka.get(k) != kb.get(k)] == [("__connector__", "q0")]


def test_resume_keeps_only_complete_runs(tmp_path):
    import json

    def write(name, conn, code=1):
        rows = [{"check": "__connector__" if conn else "x", "case_id": "q1", "status": "error"}]
        (tmp_path / f"{name}.json").write_text(json.dumps({"run": {"id": name}, "results": rows}))
        (tmp_path / f"{name}.txt").write_text(f"$ run {name}\nexit code: {code}\n")

    write("baseline", conn=False, code=0)
    write("naive", conn=True)
    write("baseline_rerun", conn=False, code=2)
    assert re_._complete(tmp_path, "baseline")["exit"] == 0
    assert re_._complete(tmp_path, "naive") is None  # connector errors: run it again
    assert re_._complete(tmp_path, "baseline_rerun") is None  # exit 2 is not a result
    assert re_._complete(tmp_path, "missing") is None
