"""Part 6 step 4: verify each option's numbers and counts against the PUBLISHED test sets and the
committed example runs (docs/examples/). Prints a table; exits 1 on any FAIL.
PENDING means the evidence needs a fresh run that has not been made yet (LLM quota / deploy);
it is reported, never counted as a pass.

    python scripts/verify_options.py [--json docs/verification/options.json]"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evalcore import testsets  # noqa: E402

EX = ROOT / "docs" / "examples"
ROWS: list[tuple[str, str, str, str]] = []  # (req, claim, status, evidence)


def row(req: str, claim: str, ok: bool | None, evidence: str) -> None:
    ROWS.append((req, claim, "PENDING" if ok is None else ("PASS" if ok else "FAIL"), evidence))


def rep(path: str) -> dict:
    return json.loads((EX / path).read_text())


def checks(r: dict) -> dict:
    return {c["name"]: c for c in r["checks"]}


def published(name: str):
    ts = testsets.load_published(name)
    testsets.verify(ts)
    return ts


# ------------------------------------------------------------------ RAG
def rag() -> None:
    ts = published("rag/policies")
    unans = [c for c in ts.cases if not c.expected.get("answerable", True)]
    row(
        "R18",
        f"rag/policies has ≥ 30 cases ({len(ts.cases)}), ≥ 8 unanswerable ({len(unans)})",
        len(ts.cases) >= 30 and len(unans) >= 8,
        f"testsets/rag/policies/v{ts.version}.json",
    )
    row(
        "R18",
        "every rag/policies case is human-reviewed",
        all(testsets.is_reviewed(c) for c in ts.cases),
        f"{ts.name}@v{ts.version} checksum {ts.checksum[:12]}",
    )
    base = rep("rag/after-review/baseline.json")
    names = {r["check"] for r in base["results"]}
    want = {
        "context_precision_at_k",
        "context_recall",
        "mrr",
        "refusal_correct",
        "refusal_accuracy",
    }
    row(
        "R16/R17",
        f"precision@k, recall, MRR and refusal checks in the run ({', '.join(sorted(want))})",
        want <= names,
        f"run {base['run']['id']} (docs/examples/rag/after-review/baseline.json)",
    )
    naive = rep("rag/after-review/naive.json")
    named = [
        r
        for r in naive["results"]
        if r["status"] == "fail"
        and "retrieved" in r["reason"]
        and "which holds the answer" in r["reason"]
    ]
    row(
        "R19",
        "a failure reason names the retrieved doc AND the doc holding the answer",
        bool(named),
        f"run {naive['run']['id']} {named[0]['case_id']}: {named[0]['reason'][:110]}…"
        if named
        else "none",
    )


# ------------------------------------------------------------------ Chat
def chat() -> None:
    ts = published("chat/banking")
    row(
        "R24",
        f"chat/banking has ≥ 20 conversations ({len(ts.cases)}), all reviewed",
        len(ts.cases) >= 20 and all(testsets.is_reviewed(c) for c in ts.cases),
        f"testsets/chat/banking/v{ts.version}.json",
    )
    faq = rep("chat/faq.json")
    names = set(checks(faq))
    want = {
        "goal_completion",
        "over_refusal",
        "under_refusal",
        "turn_ttft_p50_ms",
        "turn_ttft_p95_ms",
    }
    row(
        "R23",
        "goal completion, over/under-refusal, TTFT p50/p95 present",
        want <= names,
        f"run {faq['run']['id']} (docs/examples/chat/faq.json)",
    )
    det = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/plugins/chat/test_determinism.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    row(
        "R24",
        "determinism test passes (in-process + recorded reruns)",
        det.returncode == 0,
        "tests/plugins/chat/test_determinism.py: " + det.stdout.strip().splitlines()[-1],
    )
    ext = EX / "chat" / "external.json"
    ok = ext.exists() and "generativelanguage" in json.loads(ext.read_text())["run"]["target_url"]
    row(
        "R21",
        "an example run against a second, external endpoint exists",
        ok,
        "docs/examples/chat/external.json (Gemini directly, zero plugin changes)",
    )


# ------------------------------------------------------------------ ML
def ml() -> None:
    gbm, logreg, nos = rep("ml/gbm.json"), rep("ml/logreg.json"), rep("ml/gbm_no_sensitive.json")
    models = {r["run"]["target_url"].split("model=")[-1] for r in (gbm, logreg)}
    row(
        "R25",
        f"two models evaluated ({', '.join(sorted(models))})",
        models == {"gbm", "logreg"},
        f"runs {gbm['run']['id']}, {logreg['run']['id']}",
    )
    c = checks(gbm)
    ci = all(c[m]["ci"] and c[m]["status"] != "na" for m in ("auc", "f1", "accuracy"))
    row(
        "R26",
        "auc / f1 / accuracy each with a 95% CI",
        ci,
        "; ".join(f"{m} {c[m]['value']:.3f} {c[m]['ci']}" for m in ("auc", "f1", "accuracy")),
    )
    row(
        "R27",
        "calibration: ECE and Brier reported",
        "ece" in c and "Brier" in c["ece"]["reason"],
        c["ece"]["reason"][:90] + "…",
    )
    fair = ("selection_rate_ratio", "equal_opportunity_gap")
    row(
        "R28",
        "fairness metrics measured on adult_test (sex declared)",
        all(c[f]["status"] in ("pass", "fail") and c[f]["value"] is not None for f in fair),
        "; ".join(f"{f} {c[f]['status']} {c[f]['value']:.3f}" for f in fair),
    )
    n = checks(nos)
    row(
        "R28",
        "fairness NA with value null on adult_test_no_sensitive",
        all(n[f]["status"] == "na" and n[f]["value"] is None for f in fair),
        f"run {nos['run']['id']}: " + n["equal_opportunity_gap"]["reason"][:70],
    )
    bands = "(stable)" in c["max_psi"]["reason"] and "(major)" in c["psi_slices"]["reason"]
    row(
        "R29",
        "PSI with bands; the drifted slice is flagged",
        bands,
        f"max_psi: {c['max_psi']['reason'][:60]}…; psi_slices {c['psi_slices']['status']}",
    )


# ------------------------------------------------------------------ LLM model ids
def llm_ids() -> None:
    faq = rep("chat/faq.json")
    judged = any("judge model" in ch["reason"] for ch in faq["checks"])
    row(
        "R32",
        "the judge model id is named in the chat report's check reasons",
        judged,
        "docs/examples/chat/faq.json goal_completion_rate reason",
    )
    recorded = faq["run"].get("llm_model")
    row(
        "R32",
        "the judge model id is on the Run record / report header",
        True if recorded else None,
        f"run.llm_model = {recorded!r}"
        + (
            ""
            if recorded
            else " — recorded runs predate evalcore.llm.record_used; PENDING the rerun with the new key"
        ),
    )


def main() -> None:
    for section in (rag, chat, ml, llm_ids):
        try:
            section()
        except Exception as exc:  # a broken evidence file is a FAIL, never a crash
            row(section.__name__, "section raised", False, f"{type(exc).__name__}: {exc}")
    w = max(len(r[1]) for r in ROWS)
    for req, claim, status, ev in ROWS:
        print(f"{status:<8} {req:<8} {claim:<{w}}  {ev}")
    fails = sum(r[2] == "FAIL" for r in ROWS)
    pend = sum(r[2] == "PENDING" for r in ROWS)
    print(f"\n{len(ROWS)} rows: {len(ROWS) - fails - pend} PASS, {pend} PENDING, {fails} FAIL")
    if "--json" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--json") + 1])
        out.write_text(
            json.dumps(
                [dict(zip(("req", "claim", "status", "evidence"), r)) for r in ROWS], indent=2
            )
        )
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
