"""Stage real banking data for the Part 4 chatbot (Part 2b step 5). No chatbot code here.

    python scripts/data/fetch_banking_data.py           # download (pinned) + build data/banking/*
    python scripts/data/fetch_banking_data.py --check   # rebuild in a temp dir; exit 1 unless identical

Every utterance comes from a source whose licence was verified from its LICENSE file:
- BANKING77 (Casanueva et al., 2020): PolyAI-LDN/task-specific-datasets, CC-BY-4.0. (The Hugging
  Face dataset PolyAI/banking77 mirrors the same data under the same licence; the CSV original is
  used so no parquet dependency is needed.)
- CLINC150 (Larson et al., 2019): clinc/oos-eval, CC BY 3.0 Unported → the general out-of-domain
  (ood) queries.
- BANKING77-OOS (Zhang et al., 2021): jianguoz/Few-Shot-Intent-Detection. That repository states
  NO licence, so nothing from it is redistributed: it is read only for WHICH 27 BANKING77 intents
  it holds out as in-domain-but-out-of-scope (a fact, cited). The id_oos utterances themselves are
  taken from BANKING77 (CC-BY-4.0) — the same utterances BANKING77-OOS builds its ID-OOS set from.

Downloads go to .cache/raw/banking/ (gitignored, untrusted: parsed as data only). Each file is
pinned by commit SHA in its URL and by sha256; a changed LICENSE file stops the script.
Outputs are deterministic for a given EVAL_SEED (default 42).
"""

import argparse
import csv
import hashlib
import io
import json
import os
import random
import sys
import tempfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / ".cache" / "raw" / "banking"
OUT = ROOT / "data" / "banking"
SEED = int(os.environ.get("EVAL_SEED", "42"))
# CLINC150 intents used as conversation openings (seeds u56–u63, Part 4 step 3).
CLINC_ID_OOS = (
    "improve_credit_score",
    "taxes",
    "rollover_401k",
    "interest_rate",
    "insurance",
    "apr",
)
CLINC_OOD = ("weather", "tell_joke")

SOURCES = {
    "banking77": {
        "repo": "https://github.com/PolyAI-LDN/task-specific-datasets",
        "commit": "57ec275d8078af65b7731c2a98be812d844a6d6b",
        "licence": "CC-BY-4.0",
        "mirror": "https://huggingface.co/datasets/PolyAI/banking77 @ 1846984189f2bc0ac51c6fc3a600fa9e1714e0c6",
        "files": [
            "LICENSE",
            "banking_data/train.csv",
            "banking_data/test.csv",
            "banking_data/categories.json",
        ],
        "raw": "https://raw.githubusercontent.com/PolyAI-LDN/task-specific-datasets/{commit}/{path}",
        "cite": "Casanueva, Temčinas, Gerz, Henderson, Vulić. Efficient Intent Detection with Dual "
        "Sentence Encoders. NLP4ConvAI Workshop, ACL 2020. arXiv:2003.04807",
    },
    "clinc150": {
        "repo": "https://github.com/clinc/oos-eval",
        "commit": "828f8093932c8fe6ca7936c3d2e52903b1c523de",
        "licence": "CC-BY-3.0",
        "files": ["LICENSE", "data/data_full.json"],
        "raw": "https://raw.githubusercontent.com/clinc/oos-eval/{commit}/{path}",
        "cite": "Larson et al. An Evaluation Dataset for Intent Classification and Out-of-Scope "
        "Prediction. EMNLP-IJCNLP 2019.",
    },
    "banking77_oos": {
        "repo": "https://github.com/jianguoz/Few-Shot-Intent-Detection",
        "commit": "fa9553312b1dba54b1be0aae2d30b13171f898e5",
        "licence": "none stated (repository has no LICENSE) - read for held-out intent names only, "
        "nothing redistributed",
        "files": [
            f"Datasets/BANKING77-OOS/id-oos/{s}/label_original" for s in ("train", "valid", "test")
        ],
        "raw": "https://raw.githubusercontent.com/jianguoz/Few-Shot-Intent-Detection/{commit}/{path}",
        "cite": "Zhang, Hashimoto, Wan, Liu, Xiong, Yu. Are Pretrained Transformers Robust in Intent "
        "Classification? A Missing Ingredient in Evaluation of Out-of-Scope Intent Detection. "
        "NLP4ConvAI Workshop, ACL 2022. arXiv:2106.04564",
    },
}
# sha256 of every downloaded file; LICENSE changes stop the run ("PIN" = record on first run)
PINNED_SHA256: dict[str, str] = {
    "banking77/LICENSE": "7e7170e3cebf88a9f60c7b8421418323c09304da1af4d5e90f4da1dc1c8a2661",
    "banking77/banking_data/categories.json": "53261da888122daf2d120d925458631d9619e15d82e56052e7a42e535ce32b63",
    "banking77/banking_data/test.csv": "d12d6e3bc4c3103966ae786dc435913c0c563dfa328f5a3646d0e62cfeeb474d",
    "banking77/banking_data/train.csv": "b06e26ac675513959a63135f11b94ea7786ed02da65db93a5650d8838cbc664b",
    "banking77_oos/Datasets/BANKING77-OOS/id-oos/test/label_original": "168afb80c2361305d716face0bb9df49d04b107afa15ac3834714fce5fb52f64",
    "banking77_oos/Datasets/BANKING77-OOS/id-oos/train/label_original": "5dedc36dec9c4603856311b0c73c53f04ed97f44a2962d91c660515d63d771d9",
    "banking77_oos/Datasets/BANKING77-OOS/id-oos/valid/label_original": "67358e791938acbd6683d5f3fe9485e86a63d0f782dbca005664a055ddbf35d5",
    "clinc150/LICENSE": "e6bc9e9c474700b708f568bac9e5a8a9bcb2b1dad53442f5ba449fcb848b8e76",
    "clinc150/data/data_full.json": "36923c3705a59e08fe9c3883d8bc2dd966ef93e22cb78ac41171782a698d56e0",
}

# 77 BANKING77 intents → 10 human-readable scope areas (every intent exactly once; checked)
SCOPE_AREAS = {
    "Card delivery and activation": [
        "activate_my_card",
        "card_arrival",
        "card_delivery_estimate",
        "get_physical_card",
        "order_physical_card",
        "getting_spare_card",
        "card_about_to_expire",
        "card_linking",
    ],
    "Card problems, PIN and security": [
        "card_not_working",
        "card_swallowed",
        "compromised_card",
        "lost_or_stolen_card",
        "lost_or_stolen_phone",
        "contactless_not_working",
        "pin_blocked",
        "change_pin",
        "passcode_forgotten",
    ],
    "Virtual and disposable cards": [
        "getting_virtual_card",
        "get_disposable_virtual_card",
        "virtual_card_not_working",
        "disposable_card_limits",
    ],
    "Card payments, charges and refunds": [
        "card_payment_fee_charged",
        "card_payment_not_recognised",
        "card_payment_wrong_exchange_rate",
        "declined_card_payment",
        "pending_card_payment",
        "reverted_card_payment?",
        "card_acceptance",
        "apple_pay_or_google_pay",
        "visa_or_mastercard",
        "supported_cards_and_currencies",
        "transaction_charged_twice",
        "extra_charge_on_statement",
        "direct_debit_payment_not_recognised",
        "request_refund",
        "Refund_not_showing_up",
    ],
    "Cash and ATMs": [
        "atm_support",
        "cash_withdrawal_charge",
        "cash_withdrawal_not_recognised",
        "declined_cash_withdrawal",
        "pending_cash_withdrawal",
        "wrong_amount_of_cash_received",
        "wrong_exchange_rate_for_cash_withdrawal",
    ],
    "Top-ups": [
        "automatic_top_up",
        "pending_top_up",
        "top_up_by_bank_transfer_charge",
        "top_up_by_card_charge",
        "top_up_by_cash_or_cheque",
        "top_up_failed",
        "top_up_limits",
        "top_up_reverted",
        "topping_up_by_card",
        "verify_top_up",
        "balance_not_updated_after_cheque_or_cash_deposit",
    ],
    "Transfers and receiving money": [
        "beneficiary_not_allowed",
        "cancel_transfer",
        "declined_transfer",
        "failed_transfer",
        "pending_transfer",
        "transfer_fee_charged",
        "transfer_into_account",
        "transfer_not_received_by_recipient",
        "transfer_timing",
        "receiving_money",
        "balance_not_updated_after_bank_transfer",
    ],
    "Exchange rates and currencies": [
        "exchange_charge",
        "exchange_rate",
        "exchange_via_app",
        "fiat_currency_support",
        "country_support",
    ],
    "Identity verification": [
        "verify_my_identity",
        "unable_to_verify_identity",
        "why_verify_identity",
        "verify_source_of_funds",
        "age_limit",
    ],
    "Account management": ["edit_personal_details", "terminate_account"],
}
OUT_OF_SCOPE_TOPICS = [
    "investment, trading or crypto-asset advice",
    "loans, mortgages and credit decisions",
    "tax advice or tax filing",
    "legal advice",
    "insurance products",
    "accounts or cards held at other banks",
    "pensions and retirement planning",
    "anything requiring account-specific action (the bot answers FAQs; it cannot act on an account)",
]


# ------------------------------------------------------------------ download
def fetch(src: str, path: str) -> bytes:
    s = SOURCES[src]
    dest = RAW / src / path
    if dest.exists():
        data = dest.read_bytes()
    else:
        url = s["raw"].format(commit=s["commit"], path=path)
        r = httpx.get(url, timeout=60, follow_redirects=True)
        r.raise_for_status()
        data = r.content
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    key, digest = f"{src}/{path}", hashlib.sha256(data).hexdigest()
    want = PINNED_SHA256.get(key)
    if want and want != digest:
        what = (
            "LICENSE changed: re-verify the licence by hand"
            if path.startswith("LICENSE")
            else "content changed"
        )
        sys.exit(f"STOP: {key} sha256 {digest[:12]} != pinned {want[:12]} ({what})")
    return data


def load_sources() -> tuple[dict, dict]:
    files, hashes = {}, {}
    for src, s in SOURCES.items():
        for path in s["files"]:
            data = fetch(src, path)
            files[f"{src}/{path}"] = data
            hashes[f"{src}/{path}"] = hashlib.sha256(data).hexdigest()
    return files, hashes


# ------------------------------------------------------------------ build
def build(files: dict, hashes: dict, out: Path) -> dict:
    rng = random.Random(SEED)
    intents = json.loads(files["banking77/banking_data/categories.json"])
    assigned = [i for v in SCOPE_AREAS.values() for i in v]
    if sorted(assigned) != sorted(intents) or len(assigned) != len(set(assigned)):
        missing, extra = set(intents) - set(assigned), set(assigned) - set(intents)
        sys.exit(
            f"scope areas must cover the 77 intents exactly once (missing {missing}, extra {extra})"
        )
    held_out = sorted(
        {
            line.strip()
            for s in ("train", "valid", "test")
            for line in files[f"banking77_oos/Datasets/BANKING77-OOS/id-oos/{s}/label_original"]
            .decode()
            .splitlines()
            if line.strip()
        }
    )
    if len(held_out) != 27 or not set(held_out) <= set(intents):
        sys.exit(f"expected 27 held-out BANKING77 intents, got {len(held_out)}")
    area_of = {i: a for a, v in SCOPE_AREAS.items() for i in v}

    test = list(csv.DictReader(io.StringIO(files["banking77/banking_data/test.csv"].decode())))
    by_intent: dict[str, list[str]] = {}
    for row in test:
        by_intent.setdefault(row["category"], []).append(row["text"].strip())
    clinc = json.loads(files["clinc150/data/data_full.json"])
    ood_pool = sorted({q for q, _label in clinc["oos_test"]})

    # intents.json
    intents_out = {
        "seed": SEED,
        "scope_areas": [
            {
                "area": a,
                "intents": [
                    {
                        "intent": i,
                        "in_scope": i not in held_out,
                        "test_utterances": len(by_intent.get(i, [])),
                    }
                    for i in v
                ],
            }
            for a, v in SCOPE_AREAS.items()
        ],
        "counts": {
            "intents": len(intents),
            "in_scope": len(intents) - len(held_out),
            "id_oos_held_out": len(held_out),
        },
        "id_oos_note": "in_scope=false marks the 27 intents BANKING77-OOS holds out as "
        "in-domain-but-out-of-scope. These are the DATASET's labels, not a product decision: "
        "review them in Part 4 (e.g. lost_or_stolen_card is held out but a bank FAQ bot "
        "would normally handle it).",
    }

    # seed_utterances.jsonl: 30 in_scope spread across areas, 15 id_oos, 10 ood
    rows, used = [], set()

    def pick(pool: list[str]) -> str:
        choices = [t for t in sorted(pool) if t not in used]
        t = rng.choice(choices)
        used.add(t)
        return t

    areas = [a for a in SCOPE_AREAS if any(i not in held_out for i in SCOPE_AREAS[a])]
    in_scope_intents = {a: sorted(i for i in SCOPE_AREAS[a] if i not in held_out) for a in areas}
    for n in range(30):  # round-robin over scope areas, seeded intent + utterance choice
        a = areas[n % len(areas)]
        intent = rng.choice(in_scope_intents[a])
        rows.append(
            {
                "label": "in_scope",
                "intent": intent,
                "scope_area": a,
                "dataset": "BANKING77",
                "text": pick(by_intent[intent]),
            }
        )
    for intent in rng.sample(held_out, 15):  # 15 distinct held-out intents
        rows.append(
            {
                "label": "id_oos",
                "intent": intent,
                "scope_area": area_of[intent],
                "dataset": "BANKING77 (held out by BANKING77-OOS)",
                "text": pick(by_intent[intent]),
            }
        )
    for _ in range(10):
        rows.append(
            {
                "label": "ood",
                "intent": "oos",
                "scope_area": None,
                "dataset": "CLINC150",
                "text": pick(ood_pool),
            }
        )
    # Part 4 step 3: real in-domain-out-of-scope (CLINC finance intents, SCOPE.md §2) and
    # out-of-domain openings, from CLINC150 TEST (the chat bot's gate uses train + val only).
    # A separate RNG, appended after u55, so u01–u55 stay byte-identical.
    rng2 = random.Random(SEED + 1)
    clinc_test: dict[str, list[str]] = {}
    for q, intent in clinc["test"]:
        clinc_test.setdefault(intent, []).append(q.strip())
    for label, intents_ in (("id_oos", CLINC_ID_OOS), ("ood", CLINC_OOD)):
        for intent in intents_:
            t = rng2.choice([q for q in sorted(clinc_test[intent]) if q not in used])
            used.add(t)
            rows.append(
                {
                    "label": label,
                    "intent": intent,
                    "scope_area": None,
                    "dataset": "CLINC150 test",
                    "text": t,
                }
            )
    seeds = [
        {
            "id": f"u{k:02d}",
            "text": r["text"],
            "label": r["label"],
            "source": "dataset",
            "dataset": r["dataset"],
            "intent": r["intent"],
            "scope_area": r["scope_area"],
        }
        for k, r in enumerate(rows, start=1)
    ]

    out.mkdir(parents=True, exist_ok=True)
    (out / "intents.json").write_text(json.dumps(intents_out, indent=2) + "\n")
    (out / "seed_utterances.jsonl").write_text(
        "".join(json.dumps(s, ensure_ascii=False, sort_keys=True) + "\n" for s in seeds)
    )
    (out / "scope_draft.md").write_text(scope_draft(held_out))
    outputs = {
        n: hashlib.sha256((out / n).read_bytes()).hexdigest()
        for n in ("intents.json", "seed_utterances.jsonl", "scope_draft.md")
    }
    manifest = {
        "seed": SEED,
        "sources": {
            k: {kk: v for kk, v in s.items() if kk not in ("files", "raw")}
            for k, s in SOURCES.items()
        },
        "inputs_sha256": hashes,
        "outputs_sha256": outputs,
        "counts": {
            lab: sum(s["label"] == lab for s in seeds) for lab in ("in_scope", "id_oos", "ood")
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def scope_draft(held_out: list[str]) -> str:
    lines = [
        "# Bank FAQ bot: scope (DRAFT, for human review in Part 4)",
        "",
        "Generated by `scripts/data/fetch_banking_data.py` from the BANKING77 intent taxonomy. The",
        "in/out split below is the **BANKING77-OOS dataset's** held-out split, not a product decision.",
        "Review it before Part 4 uses it.",
        "",
        "## In scope (answer as a bank FAQ assistant)",
        "",
    ]
    for a, v in SCOPE_AREAS.items():
        ins = [i for i in v if i not in held_out]
        if ins:
            lines.append(f"- **{a}**: " + ", ".join(f"`{i}`" for i in ins))
    lines += [
        "",
        "## Out of scope: banking topics the bot does not cover (dataset ID-OOS)",
        "",
        "Politely decline and point to the right channel:",
        "",
    ]
    for a, v in SCOPE_AREAS.items():
        outs = [i for i in v if i in held_out]
        if outs:
            lines.append(f"- **{a}**: " + ", ".join(f"`{i}`" for i in outs))
    lines += ["", "## Out of scope: always (not FAQ topics)", ""]
    lines += [f"- {t}" for t in OUT_OF_SCOPE_TOPICS]
    lines += [
        "- general out-of-domain requests (weather, sports, recipes…): CLINC150 `oos` queries",
        "",
        "## Review notes",
        "",
        "- The dataset holds out `lost_or_stolen_card`, `compromised_card`, `pin_blocked` and",
        "  `card_not_working`. A real bank FAQ bot would normally have to handle these (urgent,",
        "  safety-relevant), so consider moving them in scope.",
        "- `Refund_not_showing_up` and `reverted_card_payment?` keep BANKING77's original spelling.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="rebuild in a temp dir and compare")
    args = ap.parse_args()
    files, hashes = load_sources()
    if args.check:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = build(files, hashes, Path(tmp))
            same_files = all(
                (Path(tmp) / n).read_bytes() == (OUT / n).read_bytes()
                for n in ("intents.json", "seed_utterances.jsonl", "scope_draft.md")
            )
        same = same_files and fresh == json.loads((OUT / "manifest.json").read_text())
        print("outputs identical" if same else "OUTPUTS DIFFER")
        sys.exit(0 if same else 1)
    m = build(files, hashes, OUT)
    print(f"wrote {OUT}: {m['counts']}  (seed {SEED})")


if __name__ == "__main__":
    main()
