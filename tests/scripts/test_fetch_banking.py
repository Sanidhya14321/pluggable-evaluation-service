"""data/banking (staged for Part 4): composition, labels and provenance of the committed files;
byte-identical rebuild behind RUN_NETWORK_TESTS."""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "banking"
spec = importlib.util.spec_from_file_location(
    "fb", ROOT / "scripts" / "data" / "fetch_banking_data.py"
)
fb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fb)

SEEDS = [json.loads(line) for line in (D / "seed_utterances.jsonl").read_text().splitlines()]
INTENTS = json.loads((D / "intents.json").read_text())


def test_seed_composition_and_fields():
    assert Counter(s["label"] for s in SEEDS) == {"in_scope": 30, "id_oos": 21, "ood": 12}
    assert all(s["source"] == "dataset" for s in SEEDS)
    assert all(
        set(s) == {"id", "text", "label", "source", "dataset", "intent", "scope_area"}
        for s in SEEDS
    )
    assert len({s["text"] for s in SEEDS}) == len(SEEDS)  # no duplicate utterances
    assert [s["id"] for s in SEEDS] == [f"u{i:02d}" for i in range(1, 64)]


def test_part4_seeds_appended_without_moving_u01_to_u55():
    # sha256 of the first 55 lines as committed in Part 2b step 5
    head = "".join(
        line + "\n" for line in (D / "seed_utterances.jsonl").read_text().splitlines()[:55]
    )
    assert (
        hashlib.sha256(head.encode()).hexdigest()
        == "6467cc27bc559d986a9d9daf10ba9d85476c169ce010a11e11221c26378e1d5d"
    )
    extra = SEEDS[55:]
    assert [s["intent"] for s in extra] == list(fb.CLINC_ID_OOS + fb.CLINC_OOD)
    assert all(s["dataset"] == "CLINC150 test" for s in extra)


def test_in_scope_spread_and_labels_consistent_with_intents():
    in_scope = {i["intent"] for a in INTENTS["scope_areas"] for i in a["intents"] if i["in_scope"]}
    held_out = {
        i["intent"] for a in INTENTS["scope_areas"] for i in a["intents"] if not i["in_scope"]
    }
    assert len(in_scope) == 50 and len(held_out) == 27 and len(INTENTS["scope_areas"]) == 10
    for s in SEEDS[:55]:
        if s["label"] == "in_scope":
            assert s["intent"] in in_scope and s["dataset"] == "BANKING77"
        elif s["label"] == "id_oos":
            assert s["intent"] in held_out
        else:
            assert s["intent"] == "oos" and s["dataset"] == "CLINC150"
    assert len({s["scope_area"] for s in SEEDS if s["label"] == "in_scope"}) == 10


def test_every_intent_in_exactly_one_scope_area():
    names = [i for v in fb.SCOPE_AREAS.values() for i in v]
    assert len(names) == len(set(names)) == 77


def test_manifest_pins_outputs_and_licences():
    m = json.loads((D / "manifest.json").read_text())
    for name, digest in m["outputs_sha256"].items():
        assert hashlib.sha256((D / name).read_bytes()).hexdigest() == digest, name
    assert m["sources"]["banking77"]["licence"] == "CC-BY-4.0"
    assert m["sources"]["clinc150"]["licence"] == "CC-BY-3.0"
    assert "nothing redistributed" in m["sources"]["banking77_oos"]["licence"]
    assert m["seed"] == 42


def test_scope_draft_flags_dataset_labels_for_review():
    text = (D / "scope_draft.md").read_text()
    assert "DRAFT" in text and "lost_or_stolen_card" in text and "Review notes" in text


@pytest.mark.skipif(not os.environ.get("RUN_NETWORK_TESTS"), reason="set RUN_NETWORK_TESTS=1")
def test_rebuild_is_byte_identical():
    r = subprocess.run(
        [sys.executable, "scripts/data/fetch_banking_data.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and "outputs identical" in r.stdout
