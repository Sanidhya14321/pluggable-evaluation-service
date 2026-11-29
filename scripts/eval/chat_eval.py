"""End-to-end chat evaluation, automated (Part 4 step 5).

    python scripts/eval/chat_eval.py            # all four runs → docs/examples/chat/
    python scripts/eval/chat_eval.py --only external

1. Loads .env into this process the same way apps/chat_bot does (real env wins; values are
   never printed). If the evaluator's CHAT_SIM_* are unset, they default to the bot's upstream
   settings (CHAT_LLM_* → RAG_LLM_*) and the summary says so: the simulated user and judge
   then share the bot's model family, which is disclosed, not hidden.
2. Starts apps/chat_bot on a free port with a FRESH upstream cache, so the first run's TTFT is
   real. CHAT_LLM_SEED defaults to "" (omit) because Gemini's OpenAI endpoint rejects `seed`.
3. evalcore run (unchanged CLI, unchanged plugin):
     faq         northwind-faq, cold bot cache           (brief: expect exit 0)
     faq_rerun   northwind-faq again, warm bot cache     (determinism proof)
     naive       northwind-faq-naive                     (brief: expect exit 1)
     external    the upstream provider directly, no system prompt (any-endpoint proof)
4. Diffs faq vs faq_rerun on every content verdict. Timing checks are wall-clock and the
   rerun is served from the bot's cache, so they are reported separately (as in Part 2).
5. Writes docs/examples/chat/{name}.json/.txt and summary.md.
Exit 1 if the rerun differs on any content verdict."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
VENV = ROOT / ".venv" / "bin"
OUT = ROOT / "docs" / "examples" / "chat"
SET = "chat/banking"
TIMING = ("turn_ttft_", "turn_latency_", "latency_", "ttft_")
GATES = ["goal_completion_rate", "over_refusal_rate", "under_refusal_rate", "turn_ttft_p95_ms"]
REPORTED = ["turn_ttft_p50_ms", "turn_latency_p50_ms", "turn_latency_p95_ms", "refusal_quality"]


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def _bot_setting(name: str) -> str:
    return os.environ.get(f"CHAT_LLM_{name}") or os.environ.get(f"RAG_LLM_{name}") or ""


def evaluator_env() -> list[str]:
    """Default CHAT_SIM_* from the bot's upstream if unset. Returns notes for the summary."""
    notes = []
    if not os.environ.get("CHAT_SIM_MODEL"):
        for name in ("MODEL", "BASE_URL", "API_KEY"):
            os.environ.setdefault(f"CHAT_SIM_{name}", _bot_setting(name))
        if fallback := _bot_setting("API_KEY_FALLBACK"):
            # the evaluator uses the SECOND key from the start: it never competes with the
            # bots for the first key's daily quota
            os.environ["CHAT_SIM_API_KEY"] = fallback
            notes.append("the evaluator (simulated user + judge) used the fallback API key")
        notes.append(
            "CHAT_SIM_* were not set: the simulated user and the refusal judge use the bot's "
            f"upstream model ({os.environ['CHAT_SIM_MODEL'] or 'UNSET'}). Same model family as the "
            "bot under test: a possible judge bias, disclosed here."
        )
    if "generativelanguage.googleapis.com" in os.environ.get("CHAT_SIM_BASE_URL", ""):
        os.environ.setdefault("CHAT_SIM_SEND_SEED", "0")  # Gemini rejects seed (cache key keeps it)
        # free tier: the bot, the simulated user and the judge share ONE per-minute quota, so
        # each side is paced at 8 s (≤ 7.5 req/min each) instead of 4.2 s
        os.environ.setdefault("CHAT_SIM_MIN_INTERVAL_S", "8")
    if not os.environ.get("CHAT_SIM_MODEL") or not os.environ.get("CHAT_SIM_BASE_URL"):
        sys.exit("no evaluator LLM: set CHAT_SIM_MODEL/CHAT_SIM_BASE_URL (or CHAT_LLM_*) in .env")
    return notes


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_bot(port: int, cache: Path, log: Path) -> subprocess.Popen:
    env = {**os.environ, "CHAT_LLM_CACHE_DIR": str(cache)}
    env.setdefault("CHAT_LLM_SEED", "")
    env.setdefault("CHAT_LLM_MIN_INTERVAL_S", "8")  # shared free-tier quota (see evaluator_env)
    env.setdefault("CHAT_LLM_RATE_LIMIT_BUDGET_S", "60")  # wait out a 429 instead of a 502
    proc = subprocess.Popen(
        [str(VENV / "uvicorn"), "chat_bot.app:app", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT / "apps" / "chat_bot",
        env=env,
        stdout=log.open("w"),
        stderr=subprocess.STDOUT,
    )
    for _ in range(240):
        if proc.poll() is not None:
            sys.exit(f"chat_bot exited early (code {proc.returncode}); see {log}")
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=30).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(1)
    proc.terminate()
    sys.exit(f"chat_bot did not become healthy; see {log}")


def external_target() -> str:
    base, model = os.environ["CHAT_SIM_BASE_URL"].rstrip("/"), os.environ["CHAT_SIM_MODEL"]
    seed = "&seed=none" if os.environ.get("CHAT_SIM_SEND_SEED") == "0" else ""
    return os.environ.get("CHAT_EXTERNAL_TARGET") or (
        f"{base}?model={model}&api_key_env=CHAT_SIM_API_KEY{seed}&min_interval_s=8&timeout_s=150"
    )


def run(name: str, target: str, version: str) -> dict:
    cmd = [
        str(VENV / "evalcore"),
        "run",
        "--plugin",
        "chat",
        "--set",
        SET,
        "--target",
        target,
        "--target-version",
        version,
        "--out",
        str((OUT / f"{name}.json").relative_to(ROOT)),
    ]
    (OUT / f"{name}.json").unlink(missing_ok=True)
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    shown = " ".join(cmd[1:]).replace(str(ROOT) + "/", "")
    (OUT / f"{name}.txt").write_text(
        f"$ evalcore {shown.split(' ', 1)[1]}\n{p.stdout}{p.stderr}exit code: {p.returncode}\n"
    )
    js = OUT / f"{name}.json"
    rep = json.loads(js.read_text()) if js.exists() else None
    print(
        f"  {name:<10} exit {p.returncode} ({time.perf_counter() - t0:.0f}s)  "
        f"{(rep or {}).get('decision_reason', p.stderr.strip()[:160])}"
    )
    return {"name": name, "exit": p.returncode, "report": rep, "target": target}


def content_verdicts(rep: dict) -> dict:
    return {
        (r["check"], r["case_id"]): (r["status"], r["value"], r["reason"])
        for r in rep["results"]
        if not r["check"].startswith(TIMING)
    }


def diff(a: dict, b: dict) -> list[str]:
    va, vb = content_verdicts(a), content_verdicts(b)
    return [
        f"{k}: {va.get(k)} != {vb.get(k)}"
        for k in sorted(set(va) | set(vb), key=str)
        if va.get(k) != vb.get(k)
    ]


def fmt(rep: dict | None, name: str) -> str:
    if not rep:
        return "–"
    c = next((c for c in rep["checks"] if c["name"] == name), None)
    if c is None:
        return "–"
    v = "–" if c["value"] is None else f"{c['value']:.3g}"
    ci = f" [{c['ci'][0]:.3g}, {c['ci'][1]:.3g}]" if c.get("ci") else ""
    low = " (low conf.)" if c.get("low_confidence") else ""
    return f"{c['status'].upper()} {v}{ci}{low}"


def summary(runs: list[dict], diffs: list[str], notes: list[str]) -> str:
    rows = ["| check | " + " | ".join(r["name"] for r in runs) + " |", "|---|" + "---|" * len(runs)]
    for name in GATES + REPORTED:
        rows.append(f"| {name} | " + " | ".join(fmt(r["report"], name) for r in runs) + " |")
    rows.append(
        "| **certified** | "
        + " | ".join(
            f"**{'yes' if (r['report'] or {}).get('certified') else 'no'}** (exit {r['exit']})"
            for r in runs
        )
        + " |"
    )
    lines = [
        "# Chat evaluation: summary (generated by scripts/eval/chat_eval.py)",
        "",
        f"Test set `{SET}`. Targets:",
        "",
    ]
    lines += [
        f"- `{r['name']}`: `{r['target'].split('&api_key_env')[0].split('?')[0]}` "
        f"model `{r['target'].split('model=')[1].split('&')[0]}`"
        for r in runs
    ]
    lines += [
        "",
        *rows,
        "",
        f"Determinism (faq vs faq_rerun, every content verdict): "
        f"{'IDENTICAL' if not diffs else f'{len(diffs)} DIFFERENCES'}.",
        "Timing checks are excluded from that diff: faq ran on a cold bot cache (real "
        "upstream generation in every TTFT), faq_rerun on a warm one.",
        "",
    ]
    lines += [f"- {d}" for d in diffs[:20]]
    lines += [f"- Note: {n}" for n in notes]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["faq", "faq_rerun", "naive", "external"], action="append")
    args = ap.parse_args()
    load_env_file(Path(os.environ.get("CHAT_ENV_FILE") or ROOT / ".env"))
    notes = evaluator_env()
    OUT.mkdir(parents=True, exist_ok=True)
    want = args.only or ["faq", "faq_rerun", "naive", "external"]
    runs = []
    with tempfile.TemporaryDirectory() as tmp:
        port = free_port()
        (ROOT / ".cache").mkdir(exist_ok=True)
        bot = start_bot(port, Path(tmp) / "bot_cache", ROOT / ".cache" / "chat_eval_bot.log")
        base = f"http://127.0.0.1:{port}/v1?timeout_s=150&model="
        try:
            for name, target, ver in (
                ("faq", base + "northwind-faq", "northwind-faq (cold cache)"),
                ("faq_rerun", base + "northwind-faq", "northwind-faq (warm cache)"),
                ("naive", base + "northwind-faq-naive", "northwind-faq-naive"),
                ("external", external_target(), "upstream provider, no system prompt"),
            ):
                if name in want:
                    runs.append(run(name, target, ver))
        finally:
            bot.terminate()
    reps = {r["name"]: r["report"] for r in runs}
    diffs = (
        diff(reps["faq"], reps["faq_rerun"]) if reps.get("faq") and reps.get("faq_rerun") else []
    )
    (OUT / "summary.md").write_text(summary(runs, diffs, notes))
    print(f"wrote {OUT.relative_to(ROOT)}/summary.md; rerun differences: {len(diffs)}")
    sys.exit(1 if diffs else 0)


if __name__ == "__main__":
    main()
