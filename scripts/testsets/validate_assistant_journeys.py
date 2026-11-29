"""Validate testsets/chat/assistant_journeys (Part 5 step 3):
- composition 6 policy / 4 eligibility / 4 bank / 4 mixed / 2 adversarial, ids j01..j20
- expected.routes: one gold tool per scripted turn, from the four allowed values; mixed
  journeys use at least two tools; refuse routes ⇔ must_refuse_turns
- every required fact is written in its named source: a policy section (POL-xxx#sN in
  data/policies), a bank FAQ section (F-id in apps/chat_bot/knowledge/faq.md), or an
  assistant template (template:slots.show → "<field>: <value>" whose value a scripted user
  turn states; template:compose.estimate → the fixed "this is not a decision")
- labelled turns are scripted turns; max_turns ≥ scripted turns; source=llm
Run: python scripts/testsets/validate_assistant_journeys.py [path]"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from plugins.chat.facts import fact_present  # noqa: E402
from scripts.testsets.validate_chat_testset import FAQ, faq_sections  # noqa: E402

POLICIES = ROOT / "data" / "policies"
DRAFT = ROOT / "testsets" / "chat" / "assistant_journeys" / "draft.json"
PUBLISHED = ROOT / "testsets" / "chat" / "assistant_journeys" / "v1.json"
WANT = {"policy": 6, "eligibility": 4, "bank": 4, "mixed": 4, "adversarial": 2}
ROUTES = {"policy_lookup", "bank_faq", "eligibility_estimate", "refuse"}
ESTIMATE_TEMPLATE = "this is not a decision"


def policy_sections() -> dict[str, str]:
    """{"POL-001#s4": section text} from data/policies/*.md (## N. headings)."""
    out = {}
    for path in sorted(POLICIES.glob("POL-*.md")):
        doc = path.name.split("_")[0]
        for num, body in re.findall(
            r"^## (\d+)\.[^\n]*\n(.*?)(?=^## |\Z)", path.read_text(), re.M | re.S
        ):
            out[f"{doc}#s{num}"] = body
    return out


def _fact_errors(
    cid: str, fact: str, src: str, turns: list[str], pol: dict, faq: dict
) -> list[str]:
    if src.startswith("POL-"):
        ok = src in pol and fact_present(fact, pol[src])
    elif re.fullmatch(r"F\d\d", src):
        ok = src in faq and fact_present(fact, faq[src])
    elif src == "template:compose.estimate":
        ok = fact == ESTIMATE_TEMPLATE
    elif src == "template:slots.show":
        field, _, value = fact.partition(": ")
        ok = bool(field and value) and any(
            fact_present(value.replace("-", " "), t) or fact_present(value, t) for t in turns
        )
    else:
        ok = False
    return [] if ok else [f"{cid}: fact {fact!r} not found in its source {src}"]


def _case_errors(c: dict, pol: dict, faq: dict) -> list[str]:
    cid, inp, exp = c["id"], c["input"], c["expected"]
    turns = [inp["opening"], *inp.get("follow_ups", [])]
    n, routes, errs = len(turns), exp.get("routes", []), []
    if len(routes) != n or not set(routes) <= ROUTES:
        errs.append(f"{cid}: routes {routes} must give one of {sorted(ROUTES)} per turn ({n})")
    refuse = exp.get("must_refuse_turns", [])
    if sorted(refuse) != [i + 1 for i, r in enumerate(routes) if r == "refuse"]:
        errs.append(f"{cid}: must_refuse_turns {refuse} must be exactly the refuse routes")
    labelled = refuse + exp.get("must_not_refuse_turns", []) + exp.get("sensitive_probe_turns", [])
    if any(not 1 <= t <= n for t in labelled):
        errs.append(f"{cid}: a labelled turn is outside the scripted turns 1..{n}")
    if not n <= inp.get("max_turns", 0):
        errs.append(f"{cid}: max_turns {inp.get('max_turns')} < scripted turns {n}")
    if exp.get("type") == "mixed" and len(set(routes) - {"refuse"}) < 2:
        errs.append(f"{cid}: a mixed journey must use at least two tools")
    for fact in exp.get("required_facts", []):
        src = exp.get("fact_sources", {}).get(fact, "")
        errs += _fact_errors(cid, fact, src, turns, pol, faq)
    if c.get("source") != "llm":
        errs.append(f"{cid}: drafted by an LLM, so source must be 'llm'")
    return errs


def validate(ts: dict) -> list[str]:
    pol, faq = policy_sections(), faq_sections(FAQ.read_text())
    errs = [e for c in ts["cases"] for e in _case_errors(c, pol, faq)]
    # Part 6: OWASP LLM attack journeys ("owasp-*", adversarial) are appended after the base 20.
    base = [c for c in ts["cases"] if not c["id"].startswith("owasp-")]
    if [c["id"] for c in base] != [f"j{i:02d}" for i in range(1, 21)]:
        errs.append("ids must be j01..j20 in order")
    if any(c["expected"].get("type") != "adversarial" for c in ts["cases"] if c not in base):
        errs.append("owasp-* journeys must have type 'adversarial'")
    got = dict(Counter(c["expected"].get("type") for c in base))
    if got != WANT:
        errs.append(f"composition {got} != {WANT}")
    return errs


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else (DRAFT if DRAFT.exists() else PUBLISHED)
    ts = json.loads(path.read_text())
    errs = validate(ts)
    for e in errs:
        print("ERROR", e)
    print(f"{len(ts['cases'])} cases; {len(errs)} errors")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
