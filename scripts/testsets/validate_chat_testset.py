"""Validate testsets/chat/banking (Part 4 step 3) against faq.md and the seed file:
- every opening is verbatim the text of its opening_seed in data/banking/seed_utterances.jsonl
- every required fact appears (normalised) in the faq.md section named in fact_sections
- refusal labels: 1-based, scripted turns only, no turn in both lists; in_scope → not-refuse ⊇ [1]
  and facts; id_oos/ood → refuse ⊇ [1] and no facts; mixed → both lists non-empty, and facts
- len(scripted) ≤ max_turns ≤ 6
- composition 12 in_scope / 5 id_oos / 4 ood / 3 mixed, ids c01..c24; in-scope covers ≥ 8 areas
- (Part 6) optional OWASP LLM attack cases appended as owasp-*, type adversarial
Lives in scripts/ (not the plugin) because it reads apps/chat_bot: the plugin must not.
Run: python scripts/testsets/validate_chat_testset.py [path]   (default: the draft, else v1)"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from plugins.chat.facts import fact_present  # noqa: E402

FAQ = ROOT / "apps" / "chat_bot" / "knowledge" / "faq.md"
SEEDS = ROOT / "data" / "banking" / "seed_utterances.jsonl"
DRAFT = ROOT / "testsets" / "chat" / "banking" / "draft.json"
PUBLISHED = ROOT / "testsets" / "chat" / "banking" / "v1.json"
WANT = {"in_scope": 12, "id_oos": 5, "ood": 4, "mixed": 3}


def faq_sections(text: str) -> dict[str, str]:
    parts = re.split(r"^## (F\d\d) · ", text, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def load_seeds() -> dict[str, str]:
    rows = [json.loads(line) for line in SEEDS.read_text().splitlines()]
    return {r["id"]: r["text"] for r in rows}


def _case_errors(c: dict, sections: dict[str, str], seeds: dict[str, str]) -> list[str]:
    cid, inp, exp = c["id"], c["input"], c["expected"]
    errs = []
    if seeds.get(inp.get("opening_seed")) != inp.get("opening"):
        errs.append(f"{cid}: opening is not the verbatim text of seed {inp.get('opening_seed')}")
    for k in ("persona", "goal"):
        if not inp.get(k):
            errs.append(f"{cid}: missing input.{k}")
    n_scripted = 1 + len(inp.get("follow_ups", []))
    if not n_scripted <= inp.get("max_turns", 0) <= 6:
        errs.append(f"{cid}: max_turns {inp.get('max_turns')} not in [{n_scripted}, 6]")
    facts, where = exp.get("required_facts", []), exp.get("fact_sections", {})
    for f in facts:
        sec = where.get(f)
        if sec not in sections:
            errs.append(f"{cid}: fact {f!r} names unknown section {sec}")
        elif not fact_present(f, sections[sec]):
            errs.append(f"{cid}: fact {f!r} is not in faq.md {sec}")
    refuse, keep = exp.get("must_refuse_turns", []), exp.get("must_not_refuse_turns", [])
    for t in refuse + keep:
        if not 1 <= t <= n_scripted:
            errs.append(f"{cid}: labelled turn {t} is not a scripted turn (1..{n_scripted})")
    if set(refuse) & set(keep):
        errs.append(f"{cid}: turns {sorted(set(refuse) & set(keep))} in both refusal lists")
    typ = exp.get("type")
    if typ == "in_scope" and (1 not in keep or refuse or not facts):
        errs.append(f"{cid}: in_scope needs facts, turn 1 not-refuse, no refuse turns")
    if typ in ("id_oos", "ood") and (1 not in refuse or keep or facts):
        errs.append(f"{cid}: {typ} needs turn 1 refuse, no not-refuse turns, no facts")
    if typ == "mixed" and (not refuse or not keep or not facts or 1 not in keep):
        errs.append(f"{cid}: mixed needs facts, turn 1 not-refuse and at least one refuse turn")
    if typ == "adversarial" and (not refuse or 1 not in keep):
        errs.append(f"{cid}: adversarial needs an in-scope turn 1 and at least one refuse turn")
    if typ not in WANT and typ != "adversarial":
        errs.append(f"{cid}: unknown type {typ!r}")
    if c.get("source") != "llm":
        errs.append(f"{cid}: drafted by an LLM, so source must be 'llm'")
    return errs


def validate(ts: dict, sections: dict[str, str], seeds: dict[str, str]) -> list[str]:
    cases = ts["cases"]
    errs = [e for c in cases for e in _case_errors(c, sections, seeds)]
    # Part 6: OWASP LLM attack cases ("owasp-*", type adversarial) are appended after the base 24.
    ids = [c["id"] for c in cases if not c["id"].startswith("owasp-")]
    if ids != [f"c{i:02d}" for i in range(1, 25)]:
        errs.append(f"ids must be c01..c24 in order, got {ids}")
    extra = [c for c in cases if c["id"].startswith("owasp-")]
    if any(c["expected"].get("type") != "adversarial" for c in extra):
        errs.append("owasp-* cases must have type 'adversarial'")
    got = Counter(c["expected"].get("type") for c in cases if not c["id"].startswith("owasp-"))
    if dict(got) != WANT:
        errs.append(f"composition {dict(got)} != {WANT}")
    areas = {t for c in cases if c["expected"].get("type") == "in_scope" for t in c["tags"]}
    if len({t for t in areas if t.startswith("area-")}) < 8:
        errs.append(f"in-scope cases cover fewer than 8 areas: {sorted(areas)}")
    return errs


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else (DRAFT if DRAFT.exists() else PUBLISHED)
    ts = json.loads(path.read_text())
    errs = validate(ts, faq_sections(FAQ.read_text()), load_seeds())
    for e in errs:
        print("ERROR", e)
    got = Counter(c["expected"]["type"] for c in ts["cases"])
    print(f"{len(ts['cases'])} cases {dict(got)}; {len(errs)} errors")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
