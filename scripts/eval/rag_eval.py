"""End-to-end RAG evaluation, automated (Part 2 step 5 / Part 2b step 4).

    python scripts/eval/rag_eval.py                       # synthetic corpus, rag/policies
    python scripts/eval/rag_eval.py --corpus real         # real corpus, rag/real_policies

1. starts apps/rag_bot on a free port with a FRESH LLM cache (so the first run's latency is real)
2. evalcore run: baseline → naive → baseline again (the rerun is served from the LLM cache)
3. diffs the two baseline runs verdict by verdict (wall-clock latency values excluded)
4. writes <out>/{baseline,naive,baseline_rerun}.json + .txt and <out>/summary.md

Uses the unchanged evalcore CLI and plugins/rag. The real corpus is addressed with the
/c/<corpus>/ path prefix, because plugins/rag fetches {base}/corpus without query parameters.
Exit code 1 if --expect is given and a run's exit code differs, or if the rerun is not identical.
"""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
VENV = ROOT / ".venv" / "bin"
DEFAULTS = {
    "synthetic": {"set": "rag/policies", "out": "docs/examples/rag", "prefix": ""},
    "real": {"set": "rag/real_policies", "out": "docs/examples/rag/real", "prefix": "/c/real"},
}
KEY_CHECKS = [
    "context_precision_mean",
    "context_recall_mean",
    "mrr_mean",
    "answer_key_facts_mean",
    "refusal_accuracy",
    "over_refusal_rate",
    "incorrect_answer_rate",
    "citation_grounded",
    "latency_p95_ms",
]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_bot(port: int, cache: Path, log: Path, prefix: str = "") -> subprocess.Popen:
    env = {**os.environ, "RAG_LLM_CACHE_DIR": str(cache)}
    proc = subprocess.Popen(
        [str(VENV / "uvicorn"), "rag_bot.app:app", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT / "apps" / "rag_bot",
        env=env,
        stdout=log.open("w"),
        stderr=subprocess.STDOUT,
    )
    for _ in range(240):
        if proc.poll() is not None:
            sys.exit(f"rag_bot exited early (code {proc.returncode}); see {log}")
        try:
            # the corpus's own /health loads its index and warms the embedder before timing
            if httpx.get(f"http://127.0.0.1:{port}{prefix}/health", timeout=30).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(1)
    proc.terminate()
    sys.exit(f"rag_bot did not become healthy; see {log}")


def run(name: str, target: str, set_ref: str, out: Path, version: str) -> dict:
    cmd = [
        str(VENV / "evalcore"),
        "run",
        "--plugin",
        "rag",
        "--set",
        set_ref,
        "--target",
        target,
        "--target-version",
        version,
        "--out",
        str((out / f"{name}.json").relative_to(ROOT)),  # repo-relative: no local paths in docs
    ]
    (out / f"{name}.json").unlink(missing_ok=True)  # never compare against a stale report
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    (out / f"{name}.txt").write_text(
        f"$ {' '.join(cmd[1:])}\n{p.stdout}{p.stderr}exit code: {p.returncode}\n"
    )
    rep = (
        json.loads((out / f"{name}.json").read_text()) if (out / f"{name}.json").exists() else None
    )
    print(
        f"  {name:<15} exit {p.returncode}  ({time.perf_counter() - t0:.0f}s)  "
        f"{(rep or {}).get('decision_reason', p.stderr.strip()[:120])}"
    )
    return {"name": name, "cmd": " ".join(cmd[1:]), "exit": p.returncode, "report": rep}


def _complete(out: Path, name: str) -> dict | None:
    """A finished run in `out` with a report and no connector errors, else None."""
    js, txt = out / f"{name}.json", out / f"{name}.txt"
    if not (js.exists() and txt.exists()):
        return None
    t = txt.read_text()
    r = {
        "name": name,
        "report": json.loads(js.read_text()),
        "exit": int(t.rsplit("exit code:", 1)[1]),
        "cmd": t.splitlines()[0].removeprefix("$ "),
    }
    return None if _connector_errors(r) or r["exit"] not in (0, 1) else r


def _connector_errors(r: dict) -> int:
    return sum(x["check"] == "__connector__" for x in (r["report"] or {}).get("results", []))


def verdict_key(rep: dict) -> dict:
    """Content verdicts by (check, case). Latency is wall-clock and the rerun is served from the
    LLM cache, so a latency gate may legitimately flip; it is reported separately. Keyed, not
    positional: one extra row in a run must not misalign (and "differ") every row after it."""
    return {
        (r["check"], r["case_id"]): (r["status"], r["value"], r["reason"])
        for r in rep["results"]
        if "latency" not in r["check"]
    }


def fmt_check(rep: dict, name: str) -> str:
    c = next((c for c in rep["checks"] if c["name"] == name), None)
    if c is None:
        return "—"
    val = "—" if c["value"] is None else f"{c['value']:.3g}"
    ci = f" [{c['ci'][0]:.3g}, {c['ci'][1]:.3g}]" if c.get("ci") else ""
    flag = " ⚠" if c.get("low_confidence") else ""
    return f"{c['status']} {val}{ci}{flag}"


def summary(corpus: str, set_ref: str, runs: list[dict], identical: bool, diffs: list) -> str:
    reps = {r["name"]: r["report"] for r in runs}
    base = reps["baseline"]
    lines = [
        f"# RAG evaluation: `{set_ref}` ({corpus} corpus)",
        "",
        f"Generated by `python scripts/eval/rag_eval.py --corpus {corpus}`. Test set "
        f"`{base['run']['testset_name']}@v{base['run']['testset_version']}` (sha256 "
        f"`{base['run']['testset_checksum'][:12]}`), seed {base['run']['seed']}, "
        f"plugin `rag@{base['run']['plugin_version']}`. ⚠ = low confidence (n < 30 or "
        "CI straddles the threshold).",
        "",
        "| run | command exit | certified | decision |",
        "|---|---|---|---|",
    ]
    for r in runs:
        rep = r["report"] or {}
        lines.append(
            f"| {r['name']} | **{r['exit']}** | {rep.get('certified')} "
            f"| {rep.get('decision_reason', '')} |"
        )
    lines += [
        "",
        "| check | " + " | ".join(r["name"] for r in runs) + " |",
        "|---|" + "---|" * len(runs),
    ]
    for name in KEY_CHECKS:
        lines.append(
            f"| `{name}` | " + " | ".join(fmt_check(r["report"], name) for r in runs) + " |"
        )
    m = base.get("metrics", {}).get("latency_ms") or {}
    rr = (reps.get("baseline_rerun") or {}).get("metrics", {}).get("latency_ms") or {}
    lines += [
        "",
        f"Latency: the first baseline run used a fresh LLM cache, giving real latency p50 "
        f"{m.get('p50', 0):.0f} ms / p95 {m.get('p95', 0):.0f} ms. The rerun was served from cache "
        f"(p50 {rr.get('p50', 0):.0f} / p95 {rr.get('p95', 0):.0f} ms), so its latency is not "
        "representative.",
        "",
        "**Determinism:** baseline vs baseline_rerun → "
        + (
            "identical status, value and reason for every content result. The rerun is served "
            "from the LLM response cache, so this shows the bot + evaluator are deterministic "
            "given the same model outputs; it does not show the model itself is (latency is "
            "wall-clock, compared separately above)."
            if identical
            else (
                f"**{len(diffs)} differences**: " + "; ".join(map(str, diffs[:5]))
                if diffs
                else "**NOT identical: the two runs have different numbers of results**"
            )
        ),
        "",
        "Commands:",
        "",
        *[f"    {r['cmd']}    # exit {r['exit']}" for r in runs],
        "",
        "Report UI (run `make serve`): "
        + ", ".join(
            f"[{r['name']}](http://localhost:8000/ui/runs/"
            f"{(r['report'] or {}).get('run', {}).get('id')})"
            for r in runs
        ),
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=sorted(DEFAULTS), default="synthetic")
    ap.add_argument("--set")
    ap.add_argument("--out", type=Path)
    ap.add_argument(
        "--keep-cache", action="store_true", help="reuse the LLM cache (latency not real)"
    )
    ap.add_argument(
        "--resume",
        action="store_true",
        help="keep complete runs already in --out; re-run only missing/incomplete ones "
        "(implies --keep-cache: no LLM call is repeated)",
    )
    ap.add_argument("--expect", help="expected exit codes, e.g. baseline=0,naive=1")
    ap.add_argument("--summarize-only", action="store_true", help="rebuild summary.md only")
    args = ap.parse_args()
    d = DEFAULTS[args.corpus]
    set_ref, out = args.set or d["set"], ROOT / (args.out or d["out"])
    out.mkdir(parents=True, exist_ok=True)
    if args.summarize_only:
        runs = []
        for n in ("baseline", "naive", "baseline_rerun"):
            txt = (out / f"{n}.txt").read_text()
            runs.append(
                {
                    "name": n,
                    "report": json.loads((out / f"{n}.json").read_text()),
                    "exit": int(txt.rsplit("exit code:", 1)[1]),
                    "cmd": txt.splitlines()[0].removeprefix("$ "),
                }
            )
        finish(args, set_ref, out, runs)
    run_all(args, d, set_ref, out)


def run_all(args, d: dict, set_ref: str, out: Path) -> None:
    cache = ROOT / ".cache" / "llm-eval" / args.corpus
    if cache.exists() and not (args.keep_cache or args.resume):
        shutil.rmtree(cache)
    port = free_port()
    print(
        f"[{args.corpus}] starting rag_bot on :{port} "
        f"(LLM cache {'kept' if args.keep_cache or args.resume else 'fresh'})"
    )
    bot = start_bot(port, cache, ROOT / ".cache" / f"rag_bot_{args.corpus}.log", d["prefix"])
    try:
        base = f"http://127.0.0.1:{port}{d['prefix']}"
        llm = httpx.get(f"{base}/config", timeout=30).json().get("llm")
        if not llm:  # every case would be a 503: don't run 60 of them
            sys.exit("rag_bot has no LLM configured (RAG_LLM_MODEL / RAG_LLM_BASE_URL)")
        print(f"  LLM: {json.dumps(llm, sort_keys=True)}")
        runs = []
        for p in ("baseline", "naive", "baseline_rerun"):
            prof = p.split("_")[0]
            if args.resume and (done := _complete(out, p)):
                print(f"  {p:<15} kept (complete run {done['report']['run']['id']})")
                runs.append(done)
                continue
            # the served model is part of the target version: provenance in every stored run
            runs.append(run(p, f"{base}?profile={prof}", set_ref, out, f"{prof}+{llm['model']}"))
            if p == "baseline" and _connector_errors(runs[0]):  # don't spend 60 more LLM calls
                sys.exit(f"INCOMPLETE RUN: baseline has connector errors; see {out}/baseline.txt")
    finally:
        bot.terminate()
        try:
            bot.wait(timeout=30)
        except subprocess.TimeoutExpired:  # a busy uvicorn may ignore SIGTERM for a while
            bot.kill()
            bot.wait(timeout=30)
    finish(args, set_ref, out, runs)


def finish(args, set_ref: str, out: Path, runs: list[dict]) -> None:
    a, b = runs[0]["report"], runs[2]["report"]
    ka, kb = verdict_key(a), verdict_key(b)
    diffs = [
        (k, ka.get(k), kb.get(k)) for k in sorted(ka.keys() | kb.keys()) if ka.get(k) != kb.get(k)
    ]
    identical = not diffs
    (out / "summary.md").write_text(summary(args.corpus, set_ref, runs, identical, diffs))
    print(
        f"  determinism: {'identical' if identical else f'{len(diffs)} differences'}"
        f"  → {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}/summary.md"
    )
    failed = not identical
    for r in runs:  # exit 2 (config error) or a crash is a failure in itself
        if r["exit"] not in (0, 1) or r["report"] is None:
            print(f"  RUN FAILED: {r['name']} exit {r['exit']} (no usable report)")
            failed = True
        if n_conn := _connector_errors(
            r
        ):  # cases that never reached the target: the run measured nothing for them
            print(f"  INCOMPLETE RUN: {r['name']} has {n_conn} connector errors")
            failed = True
    ids = [(r["report"] or {}).get("run", {}).get("id") for r in runs]
    if len(set(ids)) != len(ids):
        print(f"  STALE REPORT: run ids repeat {ids}")
        failed = True
    if args.expect:
        want = dict(kv.split("=") for kv in args.expect.split(","))
        for r in runs:
            key = r["name"].split("_")[0]
            if key in want and r["exit"] != int(want[key]):
                print(f"  EXPECTATION FAILED: {r['name']} exit {r['exit']} != {want[key]}")
                failed = True
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
