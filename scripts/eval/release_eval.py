"""Release certification end to end (Part 5 step 5), automated.

    python scripts/eval/release_eval.py

1. Loads .env like the services (values never printed).
2. Starts rag_bot :8001, ml_target :8002, chat_bot :8003 and the assistant :8004, with seed
   omitted (Gemini) and shared-quota pacing. Their persistent caches are kept.
3. Exports the manifest variables: service URLs, and version labels that identify each build
   (git tree hash of the app directory, model sha for ml, and the assistant's label includes
   its three tools' labels). Runs ALWAYS use committed code: the script refuses if apps/ has
   uncommitted changes, so a label never names code that differs from what ran.
4. evalcore release --manifest releases/local-full.yaml, then releases/local-core.yaml (which
   reuses the full release's runs: same checksum + target_version + config hash).
5. Writes docs/examples/release/{full,core}.json + .txt."""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.eval import assistant_eval, chat_eval  # noqa: E402

VENV = ROOT / ".venv" / "bin"
OUT = ROOT / "docs" / "examples" / "release"
PORTS = {"rag": 8001, "ml": 8002, "chat": 8003, "assistant": 8004}
# Pace by load: during the rag components only rag_bot calls the LLM (4.2 s, as when it
# certified); chat_bot, the assistant and the evaluator share the quota in their components.
PACE = "8"
RAG_PACE = "4.2"


def tree(path: str) -> str:
    return subprocess.run(
        ["git", "rev-parse", f"HEAD:{path}"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()[:12]


def release(name: str, manifest: str, force: bool = False) -> int:
    out = OUT / f"{name}.json"
    cmd = [
        str(VENV / "evalcore"),
        "release",
        "--manifest",
        manifest,
        "--out",
        str(out.relative_to(ROOT)),
    ] + (["--force-rerun"] if force else [])
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    (OUT / f"{name}.txt").write_text(
        f"$ evalcore release --manifest {manifest}\n{p.stdout}{p.stderr}exit code: {p.returncode}\n"
    )
    print(
        f"  {name:<5} exit {p.returncode} ({time.perf_counter() - t0:.0f}s)\n{p.stdout}{p.stderr}",
        flush=True,
    )
    return p.returncode


def main() -> None:
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "apps", "plugins", "evalcore", "configs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        sys.exit(f"commit first: version labels name committed trees, but these changed:\n{dirty}")
    chat_eval.load_env_file(Path(os.environ.get("CHAT_ENV_FILE") or ROOT / ".env"))
    os.environ.setdefault("LLM_REASONING_EFFORT", "minimal")  # see .env.example
    os.environ.setdefault("CHAT_SIM_MIN_INTERVAL_S", PACE)
    chat_eval.evaluator_env()
    OUT.mkdir(parents=True, exist_ok=True)
    logs = ROOT / ".cache"
    common = {"RAG_LLM_SEED": "", "CHAT_LLM_SEED": "", "ASSISTANT_LLM_SEED": ""}
    url = {k: f"http://127.0.0.1:{p}" for k, p in PORTS.items()}
    procs = []
    try:
        procs.append(
            assistant_eval.start(
                "rag_bot",
                "rag_bot.app:app",
                "apps/rag_bot",
                PORTS["rag"],
                {**common, "RAG_LLM_MIN_INTERVAL_S": RAG_PACE, "RAG_LLM_RATE_LIMIT_BUDGET_S": "15"},
                logs / "rel_rag.log",
            )
        )
        procs.append(
            assistant_eval.start(
                "ml_target",
                "ml_target.app:app",
                "apps/ml_target",
                PORTS["ml"],
                {},
                logs / "rel_ml.log",
            )
        )
        procs.append(
            assistant_eval.start(
                "chat_bot",
                "chat_bot.app:app",
                "apps/chat_bot",
                PORTS["chat"],
                {**common, "CHAT_LLM_MIN_INTERVAL_S": PACE, "CHAT_LLM_RATE_LIMIT_BUDGET_S": "60"},
                logs / "rel_chat.log",
            )
        )
        procs.append(
            assistant_eval.start(
                "assistant",
                "assistant.app:app",
                "apps/assistant",
                PORTS["assistant"],
                {
                    **common,
                    "ASSISTANT_LLM_MIN_INTERVAL_S": PACE,
                    "ASSISTANT_LLM_RATE_LIMIT_BUDGET_S": "60",
                    "RAG_URL": url["rag"],
                    "CHAT_URL": f"{url['chat']}/v1",
                    "ML_URL": url["ml"],
                },
                logs / "rel_assistant.log",
            )
        )
        gbm = httpx.get(f"{url['ml']}/health", timeout=10).json()["models"]["gbm"][:12]
        versions = {
            "RAG_VERSION": f"rag_bot@{tree('apps/rag_bot')}",
            "ML_VERSION": f"gbm@{gbm}",
            "CHAT_VERSION": f"chat_bot@{tree('apps/chat_bot')}",
        }
        versions["ASSISTANT_VERSION"] = (
            f"assistant@{tree('apps/assistant')}+{versions['RAG_VERSION']}"
            f"+{versions['CHAT_VERSION']}+{versions['ML_VERSION']}"
        )
        os.environ.update(versions)
        os.environ.update(
            {
                "RAG_TARGET": url["rag"],
                "ML_TARGET": url["ml"],
                "CHAT_TARGET": f"{url['chat']}/v1",
                "ASSISTANT_TARGET": f"{url['assistant']}/v1",
            }
        )
        print("versions:", versions, flush=True)
        codes = {
            # force: never reuse a run made under other settings (e.g. an aborted attempt);
            # the core release then reuses THESE runs (same checksum + version + config)
            # not forced: each component reuses its latest clean run with the same key, and a
            # component whose latest run errored is rerun (release.find_reusable)
            "full": release("full", "releases/local-full.yaml", force="--force" in sys.argv),
            "core": release("core", "releases/local-core.yaml"),
        }
    finally:
        for proc in procs:
            proc.terminate()
    print("exit codes:", codes)


if __name__ == "__main__":
    main()
