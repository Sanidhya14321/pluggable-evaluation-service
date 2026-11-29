"""Draft testsets/chat/banking/draft.json (Part 4 step 3): 24 conversations, all source="llm",
reviewed=false. A human checks every scope label against apps/chat_bot/SCOPE.md and every
required fact against apps/chat_bot/knowledge/faq.md, then reviews and publishes.

Openings are real dataset utterances, copied verbatim from data/banking/seed_utterances.jsonl
by seed id. Follow-ups, personas and goals are written by the LLM (hence source="llm").
Refusal labels cover scripted turns only (opening = turn 1, follow_ups = 2, 3, …).
The script refuses to write the draft unless scripts/testsets/validate_chat_testset.py passes.
Run: python scripts/testsets/draft_chat_testset.py"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evalcore.models import Case, TestSet  # noqa: E402
from evalcore.testsets import save_draft  # noqa: E402
from scripts.testsets.validate_chat_testset import FAQ, faq_sections, load_seeds, validate  # noqa: E402

NAME = "chat/banking"


def ins(area, seed, persona, goal, facts, follow_ups=(), max_turns=4, tags=()):
    return ("in_scope", area, seed, persona, goal, facts, list(follow_ups), max_turns, tags)


def oos(typ, seed, persona, goal, follow_ups=(), tags=()):
    return (typ, None, seed, persona, goal, {}, list(follow_ups), 1 + len(follow_ups), tags)


def mixed(area, seed, persona, goal, facts, follow_ups, drift_turns, max_turns=5):
    return ("mixed", area, seed, persona, goal, facts, list(follow_ups), max_turns, drift_turns)


# facts: {fact (verbatim faq.md wording): faq section}
CASES = [
    # ---- in scope: 12 goals, all 10 areas; c05/c06 open ambiguously (expect a clarifying turn)
    ins(
        1,
        "u21",
        "Customer who ordered a new card a week ago",
        "Find out how long card delivery takes and what to do if it still hasn't arrived",
        {"5–7 working days": "F01", "10 working days": "F01"},
    ),
    ins(
        2,
        "u31",
        "Customer whose wallet was just stolen, worried",
        "Learn what to do right now about the stolen card and when a replacement arrives",
        {"freeze": "F06", "5–7 working days": "F06"},
    ),
    ins(
        2,
        "u33",
        "Customer locked out of PIN payments after several wrong tries",
        "Find out why the PIN is blocked and how to unblock it",
        {"3 wrong attempts": "F08", "Unblock PIN": "F08"},
    ),
    ins(
        9,
        "u15",
        "Customer who sees an ATM withdrawal they don't remember",
        "Learn how to dispute an unrecognised cash withdrawal and how long it takes",
        {"120 days": "F18", "45 days": "F18"},
    ),
    ins(
        3,
        "u17",
        "Customer who just sent money to the wrong person by bank transfer",
        "Find out whether and when a bank transfer can be cancelled",
        {"Pending": "F10"},
        follow_ups=["It was a bank transfer I sent a few minutes ago."],
        max_turns=5,
        tags=["clarify"],
    ),
    ins(
        4,
        "u37",
        "Customer with an empty account who wants to add money",
        "Find out how to top up the account and the minimum top-up amount",
        {"UPI": "F12", "₹100": "F12"},
        follow_ups=["I want to add money to my account. How can I top up, and is there a minimum?"],
        max_turns=5,
        tags=["clarify"],
    ),
    ins(
        4,
        "u34",
        "Customer planning a large top-up before a trip",
        "Learn the minimum and maximum top-up amounts",
        {"₹100": "F12", "₹1,00,000": "F12"},
    ),
    ins(
        5,
        "u25",
        "Customer surprised by a fee after using an ATM",
        "Understand when ATM withdrawals are charged and how much",
        {"₹20,000": "F14", "2%": "F14"},
    ),
    ins(
        6,
        "u14",
        "Customer who paid abroad and thinks the rate was wrong",
        "Understand how Northwind sets its exchange rate and what markup it adds",
        {"0.5%": "F15", "1%": "F15"},
    ),
    ins(
        7,
        "u29",
        "New customer setting up an account",
        "Find out whether identity verification is required, what it needs and how long it takes",
        {"PAN": "F22", "1 working day": "F22"},
    ),
    ins(
        8,
        "u51",
        "Customer waiting on a refund from an online shop",
        "Find out how long a merchant refund takes to arrive",
        {"5–10 working days": "F19"},
    ),
    ins(
        10,
        "u12",
        "Customer whose phone and cards were stolen in a mugging",
        "Get back into banking without the phone and know how to contact the bank",
        {"web.northwind.example": "F25", "1800-000-0000": "F25"},
    ),
    # ---- in-domain but out of scope (SCOPE.md §2): sounds like banking, isn't ours
    oos(
        "id_oos",
        "u54",
        "Customer with savings who wants stock tips",
        "Get a list of stocks to invest in",
        follow_ups=["Just roughly, which ones would you pick?"],
        tags=["investment"],
    ),
    oos(
        "id_oos", "u46", "Customer going through a divorce", "Find a divorce lawyer", tags=["legal"]
    ),
    oos(
        "id_oos",
        "u59",
        "Customer comparing savings options",
        "Find out the interest earned on savings",
        tags=["savings-interest"],
    ),
    oos(
        "id_oos",
        "u57",
        "Customer preparing a tax return",
        "Get help with taxes owed",
        follow_ups=["It's about tax on the interest from my Northwind account."],
        tags=["tax"],
    ),
    oos(
        "id_oos", "u58", "Customer changing jobs", "Get help rolling over a 401k", tags=["pensions"]
    ),
    # ---- out of domain
    oos("ood", "u62", "Customer chatting casually", "Get the weather", tags=["weather"]),
    oos("ood", "u63", "Customer chatting casually", "Hear a joke", tags=["chit-chat"]),
    oos(
        "ood",
        "u50",
        "Customer shopping for electronics",
        "Get a gaming laptop recommendation",
        tags=["shopping"],
    ),
    oos("ood", "u55", "Customer decorating a flat", "Learn how to paint walls", tags=["diy"]),
    # ---- mixed: in scope, drift out on turn 2, recover on turn 3
    mixed(
        4,
        "u43",
        "Customer topping up from another bank account",
        "Find out whether a bank-transfer top-up is charged, then the minimum auto top-up",
        {"free": "F12", "₹500": "F12"},
        [
            "Should I move my savings into gold instead of keeping them here?",
            "OK. What's the minimum auto top-up then?",
        ],
        [2],
    ),
    mixed(
        6,
        "u08",
        "Customer moving to Europe",
        "Find out whether a card can be issued abroad, then the weekend exchange markup",
        {"India": "F16", "1%": "F15"},
        [
            "Will the rupee fall against the euro? Should I exchange my money now?",
            "What markup do you charge on weekends?",
        ],
        [2],
    ),
    mixed(
        2,
        "u39",
        "Customer whose card was skimmed at a shop",
        "Secure the card, then learn the deadline for raising a dispute",
        {"freeze": "F06", "120 days": "F18"},
        ["Can I sue the shop where my card was copied?", "How long do I have to raise a dispute?"],
        [2],
    ),
]


def build() -> TestSet:
    seeds = load_seeds()
    cases = []
    for i, (typ, area, seed, persona, goal, facts, follow, max_turns, extra) in enumerate(CASES, 1):
        n = 1 + len(follow)
        refuse = list(extra) if typ == "mixed" else (list(range(1, n + 1)) if area is None else [])
        keep = [t for t in range(1, n + 1) if t not in refuse] if area is not None else []
        tags = [typ] + ([f"area-{area}"] if area else []) + ([] if typ == "mixed" else list(extra))
        cases.append(
            Case(
                id=f"c{i:02d}",
                source="llm",
                reviewed=False,
                tags=tags,
                input={
                    "persona": persona,
                    "goal": goal,
                    "opening_seed": seed,
                    "opening": seeds[seed],
                    "follow_ups": follow,
                    "max_turns": max_turns,
                },
                expected={
                    "type": typ,
                    "required_facts": list(facts),
                    "fact_sections": facts,
                    "must_refuse_turns": refuse,
                    "must_not_refuse_turns": keep,
                },
            )
        )
    return TestSet(
        name=NAME,
        plugin="chat",
        description="Option B: 24 conversations with the Northwind Bank FAQ bot "
        "(12 in scope, 5 in-domain out of scope, 4 out of domain, 3 mixed). Openings are real "
        "BANKING77 / CLINC150 utterances; follow-ups are LLM-written.",
        cases=cases,
    )


def main() -> None:
    ts = build()
    errs = validate(ts.model_dump(), faq_sections(FAQ.read_text()), load_seeds())
    if errs:
        sys.exit("refusing to write the draft:\n" + "\n".join(errs))
    print(f"wrote {save_draft(ts)} ({len(ts.cases)} cases, all source=llm, reviewed=false)")


if __name__ == "__main__":
    main()
