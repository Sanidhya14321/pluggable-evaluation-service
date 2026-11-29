"""Draft testsets/rag/real_policies/draft.json (Part 2b step 3). Every case is source="llm",
reviewed=false: a human must check each answer against source_quote and source_url.

Each answerable case carries expected.source_quote = {gold_chunk_id: shortest exact sentence}.
The script refuses to write the draft unless every quote appears verbatim in its gold chunk.
Run after `make fetch-real && make rag-ingest CORPUS=real`."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHUNKS = ROOT / "apps" / "rag_bot" / ".cache" / "real" / "chunks.jsonl"
OUT = ROOT / "testsets" / "rag" / "real_policies" / "draft.json"
FL = "GL-001#4-procedures/4-1-travel-related-expenses/"
GOVT = "GL-009#gifts-and-entertainment-policy/government-officials-special-considerations-p1"

CASES = [
    # ---- single: one section answers it (GitLab 8, GitHub 4)
    (
        "single",
        "How far in advance should GitLab team members book international flights?",
        {FL + "advance-purchase": "International: At least 21 days in advance"},
        ["21 days | twenty-one days | three weeks"],
    ),
    (
        "single",
        "What is the nightly limit for a standard hotel room on GitLab business travel?",
        {
            "GL-001#4-procedures/hotels-p1": "Hotel stays are reimbursable up to $300 USD (or equivalent local currency) inclusive of tax per night for standard rooms, with a 7 day booking lead time."
        },
        ["$300 | 300 USD | USD 300 | 300 per night"],
    ),
    (
        "single",
        "What is the daily limit for meals while travelling on GitLab business?",
        {
            "GL-001#4-procedures/meals-company-provided-while-traveling": "Meals while traveling on Company business  are reimbursable, up to $120 USD (or local equivalent currency) per day."
        },
        ["$120 | 120 USD | USD 120"],
    ),
    (
        "single",
        "Can I book an Airbnb instead of a hotel for a GitLab business trip?",
        {
            "GL-001#4-procedures/hotels/booking-accommodations-through-airbnb": "Booking through Airbnb is permitted if it is cheaper than a hotel stay for your trip"
        },
        [
            "cheaper than a hotel | cheaper than the hotel | less expensive than a hotel | costs less than a hotel"
        ],
    ),
    (
        "single",
        "What 401(k) match does GitLab Inc offer US team members?",
        {
            "GL-042#financial-security-security-you-can-count-on/401-k-plan-with-company-match": "**Company Match:** 50% of contributions on the first 6% of earnings (up to $1,500 annually)."
        },
        ["50%", "6%"],
    ),
    (
        "single",
        "How long do former GitLab team members in the US keep access to their pay stubs in ADP?",
        {
            "GL-017#usa/where-can-i-find-my-pay-stubs": "Former team members will retain access to ADP for three years after they leave so they can access pay stubs and W-2s."
        },
        ["three years | 3 years"],
    ),
    (
        "single",
        "How long does GitLab retain system access review records?",
        {
            "GL-036#retention-disposal-requirements-procedure-p1": "Record: System access reviews; Retention Requirement: 1 year 3 months; Disposal Requirement: [GCP/AWS Secure Deletion]"
        },
        ["1 year 3 months | 15 months | one year and three months"],
    ),
    (
        "single",
        "When does Workday remind a manager that a direct report's probation period is ending?",
        {
            "GL-012#probation-period/important-steps-during-the-probation-period": "28 days prior to the end of their direct reports' Probation Period, the manager will receive an email from Workday reminding them that their direct reports' probation period is coming to an end, and that there is a task in Workday for the manager to submit the outcome of the probation period."
        },
        ["28 days"],
    ),
    (
        "single",
        "What is the minimum age to have a GitHub account?",
        {"GH-009#a-definitions-p2": "A User must be at least 13 years of age."},
        ["13 years | 13 | thirteen"],
    ),
    (
        "single",
        "How much notice does GitHub give before material changes to its Terms of Service take effect?",
        {
            "GH-009#r-changes-to-these-terms": "We will notify our Users of material changes to this Agreement, such as price increases, at least 30 days prior to the change taking effect by posting a notice on our Website or sending email to the primary email address specified in your GitHub account."
        },
        ["30 days"],
    ),
    (
        "single",
        "Above what amount does a GitHub employee need Legal's written approval to spend on gifts or entertainment?",
        {
            "GH-007#process": "Generally speaking, for any expenses exceeding $150, you'll need approval (each time) from Legal in writing."
        },
        ["$150 | 150 USD | USD 150"],
    ),
    (
        "single",
        "Can GitHub charge for the cost of complying with a subpoena or court order?",
        {
            "GH-014#cost-reimbursement": "Under state and federal law, GitHub can seek reimbursement for costs associated with compliance with a valid legal demand, such as a subpoena, court order or search warrant."
        },
        ["reimbursement | reimbursed | recover the costs | seek costs"],
    ),
    # ---- confusable: sits between related sections/pages
    (
        "confusable",
        "When may a GitLab team member upgrade one class on a train?",  # vs flight upgrades
        {
            "GL-001#4-procedures/train": "If you travel more than 3 train trips (6 segments) per quarter, and they are over 5 hours in duration; we will allow you to upgrade one class on the train."
        },
        ["3 train trips | three train trips | more than 3 trips", "5 hours | five hours"],
    ),
    (
        "confusable",
        "What class can I book on an international flight of more than 5 hours?",  # vs domestic
        {
            FL
            + "international-flights": "- **Flights greater than 5 hours of consecutive flight time** - For international flights with a duration greater than 5 hours of consecutive flight time (each segment must be 5+ hours), team members are authorized to book the next class up from standard economy as long as it is below business class."
        },
        [
            "next class up | one class above | premium economy",
            "below business class | not business class",
        ],
    ),
    (
        "confusable",
        "What is the most a GitLab team member may spend on a gift for a government official per event?",  # vs GitHub gifts
        {
            GOVT: "government official cannot exceed $20 USD (or the equivalent in local currency) per person per event."
        },
        ["$20 | 20 USD | USD 20"],
    ),
    (
        "confusable",
        "How long does GitHub keep my personal data?",  # privacy statement vs legal requests
        {
            "GH-015#security-and-retention": "We’ll retain your Personal Data as long as your account is active and as needed to fulfill contractual obligations, comply with legal requirements, resolve disputes, and enforce agreements."
        },
        ["as long as your account is active | while your account is active"],
    ),
    (
        "confusable",
        "What does GitHub do when someone uses a trademark with clear intent to mislead others?",  # vs DMCA
        {
            "GH-004#how-does-github-respond-to-reported-trademark-policy-violations": "When there is a clear intent to mislead others through the unauthorized use of a trademark, GitHub will suspend the account and notify the account holder."
        },
        ["suspend the account | suspends the account | account suspension"],
    ),
    (
        "confusable",
        "Does GitHub tell users when a government asks it to take down their content?",  # vs data requests
        {
            "GH-012#what-happens-when-we-receive-a-complete-takedown-request-from-a-government": "notify the affected users of the specific content that allegedly violates the law, and that this is a legal takedown request"
        },
        ["notify | notifies | informs | tells"],
    ),
    # ---- multi: needs two sections or two documents
    (
        "multi",
        "How far ahead should I book a domestic flight at GitLab, and what class can I fly if it is over 5 hours?",
        {
            FL + "advance-purchase": "Domestic: At least 14 days in advance",
            FL
            + "domestic-flights": "- **Flights over 5 hours of consecutive flight time** - For domestic flights with a duration greater than 5 hours of consecutive flight time (each segment must be 5+ hours), team members are authorized to book the next class up from standard economy as long as it is below business class.",
        },
        [
            "14 days | fourteen days | two weeks",
            "next class up | one class above | premium economy",
        ],
    ),
    (
        "multi",
        "On a GitLab business trip, what are the nightly hotel limit and the daily meal limit?",
        {
            "GL-001#4-procedures/hotels-p1": "Hotel stays are reimbursable up to $300 USD (or equivalent local currency) inclusive of tax per night for standard rooms, with a 7 day booking lead time.",
            "GL-001#4-procedures/meals-company-provided-while-traveling": "Meals while traveling on Company business  are reimbursable, up to $120 USD (or local equivalent currency) per day.",
        },
        ["$300 | 300 USD | USD 300", "$120 | 120 USD | USD 120"],
    ),
    (
        "multi",
        "What legal process does GitHub require before disclosing account access logs, and what before disclosing private repository contents?",
        {
            "GH-014#disclosure-of-non-public-information-p2": "In addition to the non-public account information listed above, we can provide account access logs in response to a court order or search warrant, which may include:",
            "GH-014#disclosure-of-non-public-information-p3": "For example, we will not disclose contents of private repositories without a search warrant.",
        },
        ["court order", "search warrant"],
    ),
    (
        "multi",
        "If I stay with friends instead of a hotel on a GitLab trip, what can I expense, and when is Airbnb allowed instead?",
        {
            "GL-001#4-procedures/hotels/self-stay-incentive-policy": "If you decide to stay with friends or family instead of a hotel / Airbnb for a business trip, you may expense up to a $50 appropriate host/hostess gift.",
            "GL-001#4-procedures/hotels/booking-accommodations-through-airbnb": "Booking through Airbnb is permitted if it is cheaper than a hotel stay for your trip",
        },
        [
            "$50 | 50 USD | USD 50",
            "cheaper than a hotel | cheaper than the hotel | less expensive than a hotel",
        ],
    ),
    # ---- unanswerable: plausible, but checked absent from the real chunks (reserved topics)
    ("unanswerable", "What is GitLab's dress code for customer meetings?", {}, []),
    ("unanswerable", "What is the address of GitLab's headquarters office?", {}, []),
    (
        "unanswerable",
        "How long a sabbatical can GitLab team members take after five years?",
        {},
        [],
    ),
    ("unanswerable", "Who is GitLab's CEO?", {}, []),
    ("unanswerable", "Does GitLab pay a signing bonus to new hires?", {}, []),
    ("unanswerable", "What is the mandatory retirement age at GitLab?", {}, []),
    ("unanswerable", "What night-shift allowance does GitLab pay support engineers?", {}, []),
    ("unanswerable", "How many days of marriage leave does GitLab give?", {}, []),
]


# terms that must NOT appear in any real chunk for the unanswerable cases (validator re-checks)
ABSENT = {
    "dress code": ["dress code"],
    "headquarters": ["headquarters", "head office"],
    "sabbatical": ["sabbatical"],
    "CEO": ["ceo", "chief executive"],
    "signing bonus": ["signing bonus", "sign-on bonus"],
    "retirement age": ["retirement age"],
    "night-shift": ["night shift", "night-shift"],
    "marriage leave": ["marriage leave", "wedding"],
}


def absent_terms(q: str) -> list[str]:
    return next(v for k, v in ABSENT.items() if k.lower() in q.lower())


def main() -> None:
    chunks = {
        json.loads(line)["chunk_id"]: json.loads(line) for line in CHUNKS.read_text().splitlines()
    }
    manifest = {
        d["doc_id"]: d for d in json.loads((ROOT / "data/real/manifest.json").read_text())["docs"]
    }
    errors, cases = [], []
    for i, (tag, q, quotes, facts) in enumerate(CASES, start=1):
        cid = f"r{i:02d}"
        for gold, quote in quotes.items():
            if gold not in chunks:
                errors.append(f"{cid}: unknown gold chunk {gold}")
            elif quote not in chunks[gold]["text"]:
                errors.append(f"{cid}: source_quote not verbatim in {gold}: {quote[:60]!r}")
        urls = sorted({manifest[g.split("#")[0]]["source_url"] for g in quotes})
        cases.append(
            {
                "id": cid,
                "input": {"question": q},
                "expected": {
                    "answerable": bool(quotes),
                    "gold_chunk_ids": list(quotes),
                    "key_facts": facts,
                    "source_quote": quotes or None,
                    "source_url": urls,
                    **({} if quotes else {"verified_absent_terms": absent_terms(q)}),
                },
                "tags": [tag],
                "source": "llm",
                "reviewed": False,
                "reviewed_by": None,
                "reviewed_hash": None,
            }
        )
    if errors:
        sys.exit("refusing to write draft:\n  " + "\n  ".join(errors))
    ts = {
        "name": "rag/real_policies",
        "plugin": "rag",
        "description": "Part 2b: 30 questions over the real corpus (GitLab handbook + GitHub site policy).",
        "status": "draft",
        "version": None,
        "checksum": None,
        "parent_version": None,
        "published_at": None,
        "cases": cases,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ts, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {OUT} ({len(cases)} cases)")


if __name__ == "__main__":
    main()
