"""Draft testsets/rag/github_policies/draft.json: a real-world RAG set over the GitHub
site-policy corpus only (CC0-1.0, the one real source we may serve publicly; the GitLab
Handbook is "All Rights Reserved" and is never deployed, see docs/REAL_DATA_RESULTS.md).

- 8 answerable cases are copied unchanged from rag/real_policies@v2 (already human-reviewed;
  their review hash still matches, so the review carries over and nothing is re-marked).
- 14 new answerable and 8 new unanswerable cases are source="llm", reviewed=false: a person
  must check each against source_quote / source_url before the set can be published.

Refuses to write unless every source_quote is verbatim in its gold chunk, every gold chunk is
a GitHub chunk, and no verified_absent_term appears in ANY GitHub chunk.
  python scripts/testsets/draft_github_testset.py [--chunks apps/rag_bot/.cache/real/chunks.jsonl]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "testsets" / "rag" / "github_policies" / "draft.json"
SOURCE_SET = ROOT / "testsets" / "rag" / "real_policies" / "v2.json"
G9 = "GH-009#"

NEW = [  # (question, {gold_chunk: verbatim quote}, key facts)
    (
        "If I miss GitHub's window to fix a repository after a DMCA notice, do I get another chance?",
        {
            "GH-002#d-what-if-i-inadvertently-missed-the-window-to-make-changes": "we will re-enable the repository one additional time for approximately 1 business day to allow you to make the changes"
        },
        [
            "1 business day | one business day",
            "one additional | one more | once more | second chance",
        ],
    ),
    (
        "When does the 10-14 day waiting period for a DMCA counter notice start?",
        {
            "GH-005#how-to-submit-your-counter-notice": "the 10-14 day waiting period starts from when we _receive_ your counter notice"
        },
        ["receive | received | receipt"],
    ),
    (
        "What information is required to sign up for a GitHub account?",
        {
            G9
            + "b-account-terms/2-required-information": "You must provide a valid email address in order to complete the signup process."
        },
        ["email"],
    ),
    (
        "Can I get a refund if I downgrade my monthly GitHub plan partway through the month?",
        {
            G9
            + "l-payment/3-billing-schedule-no-refunds-p1": "There will be no refunds or credits for partial months of service, downgrade refunds, or refunds for months unused with an open Account"
        },
        ["no refund | non-refundable | not refundable | no downgrade refund"],
    ),
    (
        "How long after I cancel my GitHub account are my repositories deleted?",
        {
            G9
            + "m-cancellation-and-termination/2-upon-cancellation": "we will delete your full profile and the Content of your repositories within 90 days of cancellation or termination"
        },
        ["90 days | ninety days"],
    ),
    (
        "Which courts have jurisdiction over disputes under the GitHub Terms of Service?",
        {
            G9
            + "s-miscellaneous/1-governing-law": "You and GitHub agree to submit to the exclusive jurisdiction and venue of the courts located in the City and County of San Francisco, California."
        },
        ["San Francisco"],
    ),
    (
        "For how long will GitHub preserve account records when U.S. law enforcement formally asks?",
        {
            "GH-014#data-preservation": "We will take steps to preserve account records for up to 90 days upon formal request from U.S. law enforcement"
        },
        ["90 days | ninety days"],
    ),
    (
        "Will GitHub Support restore my account if I lose my two-factor authentication credentials?",
        {
            "GH-010#can-i-open-a-support-ticket-to-recover-my-account": "GitHub Support will not restore access to accounts with two-factor authentication enabled if you lose your two-factor authentication credentials or lose access to your account recovery methods."
        },
        ["will not | won't | not restore | cannot restore"],
    ),
    (
        "Can I ask GitHub to release a username because the account looks inactive?",
        {
            "GH-013#what-if-the-username-i-want-is-already-taken": "We do not accept requests to release, transfer, or reclaim usernames on the basis that they appear inactive or unused."
        },
        ["do not accept | not accept | will not | cannot | can't | no"],
    ),
    (
        "What can happen to someone who tries to sell a GitHub account name?",
        {
            "GH-013#name-squatting-policy": "Attempts to sell, buy, or solicit other forms of payment in exchange for account names are prohibited and may result in permanent account suspension."
        },
        ["suspension | suspended"],
    ),
    (
        "Who can make a request about the account of a GitHub user who has died?",
        {
            "GH-011#s1": "If you are next of kin, a pre-designated successor, or other authorized individual (which could include a collaborator or business partner) of a deceased user"
        },
        ["next of kin", "successor"],
    ),
    (
        "Besides links to the files, what location detail must a private information removal request to GitHub include?",
        {
            "GH-003#sending-a-private-information-removal-request/your-request-must-include": "Specific line numbers within each file containing the private information."
        },
        ["line numbers | line number"],
    ),
    (
        "Is it acceptable for a GitHub employee to give a customer economy class airfare to GitHub offices for an Executive Briefing?",
        {
            "GH-007#examples-of-acceptable-and-unacceptable-gifts-p1": "Economy class airfare to GitHub offices for Executive Briefings"
        },
        ["ok | acceptable | allowed | permitted | yes"],
    ),
    (
        "In which GitHub repository are government takedown notices posted?",
        {
            "GH-012#transparency-reporting": "In addition to posting government takedown notices in our `github/gov-takedowns` repository"
        },
        ["gov-takedowns"],
    ),
]

UNANSWERABLE = [  # (question, terms that must appear in NO GitHub chunk)
    (
        "How much parental leave do GitHub employees get?",
        ["parental leave", "maternity", "paternity"],
    ),
    (
        "What is the maximum size of a single file I can push to a GitHub repository?",
        ["file size", "100 mb", "megabyte"],
    ),
    ("Where are GitHub's data centers located?", ["data center", "datacenter", "data centre"]),
    ("Does GitHub offer a discount for students?", ["student"]),
    (
        "How many days of paid annual leave do GitHub employees get?",
        ["paid time off", "annual leave", "holiday allowance"],
    ),
    ("What uptime does GitHub guarantee for GitHub Enterprise Cloud?", ["uptime", "99.9"]),
    ("How many stars does a repository need to appear on GitHub Trending?", ["trending"]),
    ("What is the salary range for a GitHub software engineer?", ["salary", "salaries"]),
]


def build(chunks: dict[str, dict]) -> tuple[list[dict], list[str]]:
    gh = {k: v for k, v in chunks.items() if k.startswith("GH-")}
    text = "\n".join(v["text"].lower() for v in gh.values())
    manifest = {
        d["doc_id"]: d for d in json.loads((ROOT / "data/real/manifest.json").read_text())["docs"]
    }
    errors, cases = [], []
    src = json.loads(SOURCE_SET.read_text())["cases"]
    carried = [
        c
        for c in src
        if c["expected"]["answerable"]
        and all(g.startswith("GH-") for g in c["expected"]["gold_chunk_ids"])
    ]
    for c in carried:  # byte-identical, so a person's review (hash) still holds
        if (c.get("reviewed_by") or "").startswith("auto-check"):
            # reviewed by a delegated script, not a person: a person reviews it here
            c = {**c, "reviewed": False, "reviewed_by": None, "reviewed_hash": None}
        cases.append(c)
    for i, (q, quotes, facts) in enumerate(NEW, start=1):
        cid = f"g{i:02d}"
        for gold, quote in quotes.items():
            if gold not in gh:
                errors.append(f"{cid}: {gold} is not a GitHub chunk")
            elif quote not in gh[gold]["text"]:
                errors.append(f"{cid}: source_quote not verbatim in {gold}: {quote[:60]!r}")
        cases.append(_case(cid, q, quotes, facts, manifest, ["single"]))
    for i, (q, terms) in enumerate(UNANSWERABLE, start=1):
        cid = f"u{i:02d}"
        if hit := [t for t in terms if t in text]:
            errors.append(f"{cid}: absent term(s) {hit} DO appear in the GitHub corpus")
        case = _case(cid, q, {}, [], manifest, ["unanswerable"])
        case["expected"]["verified_absent_terms"] = terms
        cases.append(case)
    return cases, errors


def _case(cid, q, quotes, facts, manifest, tags) -> dict:
    urls = sorted({manifest[g.split("#")[0]]["source_url"] for g in quotes})
    return {
        "id": cid,
        "input": {"question": q},
        "expected": {
            "answerable": bool(quotes),
            "gold_chunk_ids": list(quotes),
            "key_facts": facts,
            "source_quote": quotes or None,
            "source_url": urls,
        },
        "tags": tags,
        "source": "llm",
        "reviewed": False,
        "reviewed_by": None,
        "reviewed_hash": None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", type=Path, default=ROOT / "apps/rag_bot/.cache/real/chunks.jsonl")
    a = ap.parse_args()
    chunks = {json.loads(x)["chunk_id"]: json.loads(x) for x in a.chunks.read_text().splitlines()}
    cases, errors = build(chunks)
    if errors:
        sys.exit("refusing to write draft:\n  " + "\n  ".join(errors))
    ts = {
        "name": "rag/github_policies",
        "plugin": "rag",
        "description": (
            "Real-world RAG set over the GitHub site-policy corpus only (CC0-1.0, pinned commit "
            "in data/real/manifest.json). 8 cases carried from rag/real_policies@v2: 5 keep a "
            "person's review, 3 reviewed by a delegated script go back to review; 22 new "
            "cases. 25 cases await human review."
        ),
        "status": "draft",
        "version": None,
        "checksum": None,
        "parent_version": None,
        "published_at": None,
        "cases": cases,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ts, indent=2, ensure_ascii=False) + "\n")
    n_rev = sum(c["reviewed"] for c in cases)
    n_un = sum(not c["expected"]["answerable"] for c in cases)
    print(
        f"wrote {OUT.relative_to(ROOT)}: {len(cases)} cases, {n_un} unanswerable, "
        f"{n_rev} reviewed (carried), {len(cases) - n_rev} awaiting review"
    )


if __name__ == "__main__":
    main()
