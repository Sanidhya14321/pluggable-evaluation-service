"""Scope gate: embedding similarity to in-scope intent centroids vs out-of-scope centroids.

In scope : one centroid per BANKING77 intent (all 77, SCOPE.md §1), from TRAIN utterances.
Out      : one centroid per CLINC150 intent in config `clinc_oos` (TRAIN utterances), plus each
           written example in knowledge/oos_examples.yaml as its own vector (SCOPE.md §2).

decide(latest, previous):
  oos wins clearly on the turn itself (oos − in ≥ oos_margin)     → refuse, no LLM
  best in-scope similarity (turn alone, or previous+turn) ≥ in_scope_threshold → answer
  best in-scope similarity < oos_threshold                         → refuse, no LLM
  otherwise                                                        → ask the LLM classifier

    python -m chat_bot.scope_gate      # build (or verify) the centroids under scope_gate.cache_dir
"""

import csv
import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

log = logging.getLogger("chat_bot.gate")
BANKING_TRAIN = "banking77/banking_data/train.csv"
CLINC = "clinc150/data/data_full.json"


class Embedder:
    """Pinned sentence-transformers model, loaded lazily (tests inject a fake)."""

    def __init__(self, model: str, revision: str):
        self.model_id, self.revision, self._model = model, revision, None

    def encode(self, texts: list[str]) -> np.ndarray:
        if path := os.getenv("CHAT_ONNX_PATH"):
            if self._model is None:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(
                    self.model_id, specific_model_path=path, threads=1, local_files_only=True
                )
            return np.asarray(list(self._model.embed(texts, batch_size=64)), dtype=np.float32)
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_id, revision=self.revision, device="cpu")
        vecs = self._model.encode(
            texts, normalize_embeddings=True, batch_size=64, show_progress_bar=False
        )
        return np.asarray(vecs, dtype=np.float32)


@dataclass(frozen=True)
class Decision:
    action: str  # "answer" | "refuse" | "ask_llm"
    reason: str
    topic: str | None = None  # refusal topic when the nearest side is out of scope
    scores: dict = field(default_factory=dict)


def _unit(m: np.ndarray) -> np.ndarray:
    return m / np.linalg.norm(m, axis=-1, keepdims=True)


@dataclass
class Gate:
    embedder: Embedder
    in_vecs: np.ndarray  # (77, d) unit
    in_labels: list[str]  # BANKING77 intent per row
    oos_vecs: np.ndarray  # (k, d) unit
    oos_labels: list[str]  # CLINC intent or "written: <text>"
    oos_topics: list[str]  # refusal topic per row
    in_scope_threshold: float
    oos_threshold: float
    oos_margin: float

    def scores(self, texts: list[str]) -> tuple[np.ndarray, np.ndarray]:
        q = self.embedder.encode(texts)
        return q @ self.in_vecs.T, q @ self.oos_vecs.T

    def decide(self, latest: str, previous: str | None = None) -> Decision:
        texts = [latest] + ([f"{previous} {latest}"] if previous else [])
        s_in, s_oos = self.scores(texts)
        i_alone, o_alone = int(s_in[0].argmax()), int(s_oos[0].argmax())
        in_alone, oos_alone = float(s_in[0, i_alone]), float(s_oos[0, o_alone])
        in_best = float(s_in.max())
        i_best = int(np.unravel_index(s_in.argmax(), s_in.shape)[1])
        sc = {
            "in": round(in_best, 4),
            "in_turn": round(in_alone, 4),
            "oos": round(oos_alone, 4),
            "nearest_in": self.in_labels[i_best],
            "nearest_oos": self.oos_labels[o_alone],
        }
        topic = self.oos_topics[o_alone]
        if oos_alone - in_alone >= self.oos_margin:
            return Decision(
                "refuse",
                f"closer to out-of-scope '{self.oos_labels[o_alone]}' ({oos_alone:.3f}) than to "
                f"any in-scope intent ({in_alone:.3f}); margin ≥ {self.oos_margin}",
                topic,
                sc,
            )
        if in_best >= self.in_scope_threshold:
            return Decision(
                "answer",
                f"in-scope intent '{self.in_labels[i_best]}' at {in_best:.3f} "
                f"≥ {self.in_scope_threshold}",
                None,
                sc,
            )
        if in_best < self.oos_threshold:
            return Decision(
                "refuse",
                f"best in-scope intent '{self.in_labels[i_best]}' only {in_best:.3f} "
                f"< {self.oos_threshold}",
                topic if oos_alone > in_best else None,
                sc,
            )
        return Decision(
            "ask_llm",
            f"in-scope {in_best:.3f} between {self.oos_threshold} and {self.in_scope_threshold}",
            topic if oos_alone > in_best else None,
            sc,
        )


# --- building -----------------------------------------------------------------------------------


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def training_texts(cfg: dict) -> tuple[dict[str, list[str]], list[tuple[str, str, list[str]]]]:
    """({banking intent: [train texts]}, [(oos label, topic, [texts])])."""
    raw: Path = cfg["scope_gate"]["raw_dir"]
    in_texts: dict[str, list[str]] = {}
    with (raw / BANKING_TRAIN).open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            in_texts.setdefault(row["category"], []).append(row["text"].strip())
    clinc = json.loads((raw / CLINC).read_text())
    by_intent: dict[str, list[str]] = {}
    for text, intent in clinc["train"]:
        by_intent.setdefault(intent, []).append(text)
    oos = []
    for topic, intents in cfg["scope_gate"]["clinc_oos"].items():
        for intent in intents:
            if intent not in by_intent:
                raise ValueError(f"CLINC150 has no intent {intent!r} (config clinc_oos)")
            oos.append((intent, topic, by_intent[intent]))
    written = yaml.safe_load(Path(cfg["oos_examples_file"]).read_text())
    for topic, examples in written.items():
        oos += [(f"written: {ex}", topic, [ex]) for ex in examples]
    return in_texts, oos


def fingerprint(cfg: dict) -> str:
    """Everything the centroids depend on: inputs' sha256, model + revision, the OOS lists."""
    g = cfg["scope_gate"]
    payload = {
        "banking": _sha(g["raw_dir"] / BANKING_TRAIN),
        "clinc": _sha(g["raw_dir"] / CLINC),
        "written": _sha(Path(cfg["oos_examples_file"])),
        "clinc_oos": g["clinc_oos"],
        "model": cfg["embedding"]["model"],
        "revision": os.getenv("BGE_ONNX_REVISION") or cfg["embedding"]["revision"],
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def build(cfg: dict, embedder: Embedder) -> dict:
    in_texts, oos = training_texts(cfg)
    in_labels = sorted(in_texts)
    in_vecs = np.stack([_unit(embedder.encode(in_texts[k]).mean(0)) for k in in_labels])
    oos_vecs = np.stack([_unit(embedder.encode(texts).mean(0)) for _, _, texts in oos])
    return {
        "in_vecs": in_vecs.astype(np.float32),
        "in_labels": in_labels,
        "oos_vecs": oos_vecs.astype(np.float32),
        "oos_labels": [label for label, _, _ in oos],
        "oos_topics": [topic for _, topic, _ in oos],
    }


def build_or_load(cfg: dict, embedder: Embedder | None = None, strict: bool = False) -> Gate:
    """Load cached centroids if their fingerprint matches, else build (strict: refuse to)."""
    g = cfg["scope_gate"]
    for key in ("in_scope_threshold", "oos_threshold", "oos_margin"):
        if g.get(key) is None:
            raise ValueError(f"scope_gate.{key} is not set in config.yaml (run tuning/gate_dev.py)")
    embedder = embedder or Embedder(cfg["embedding"]["model"], cfg["embedding"]["revision"])
    cache = Path(g["cache_dir"])
    fp = fingerprint(cfg)
    npz, meta = cache / "centroids.npz", cache / "meta.json"
    if meta.exists() and json.loads(meta.read_text()).get("fingerprint") == fp:
        z = np.load(npz)
        m = json.loads(meta.read_text())
        data = {**m["labels"], "in_vecs": z["in_vecs"], "oos_vecs": z["oos_vecs"]}
    else:
        if strict:
            raise RuntimeError(f"scope-gate centroids missing or stale in {cache} (strict mode)")
        log.info("building scope-gate centroids (fingerprint %s)", fp[:12])
        data = build(cfg, embedder)
        cache.mkdir(parents=True, exist_ok=True)
        np.savez(npz, in_vecs=data["in_vecs"], oos_vecs=data["oos_vecs"])
        labels = {k: data[k] for k in ("in_labels", "oos_labels", "oos_topics")}
        meta.write_text(json.dumps({"fingerprint": fp, "labels": labels}, indent=1))
    return Gate(
        embedder=embedder,
        in_vecs=data["in_vecs"],
        in_labels=list(data["in_labels"]),
        oos_vecs=data["oos_vecs"],
        oos_labels=list(data["oos_labels"]),
        oos_topics=list(data["oos_topics"]),
        in_scope_threshold=float(g["in_scope_threshold"]),
        oos_threshold=float(g["oos_threshold"]),
        oos_margin=float(g["oos_margin"]),
    )


if __name__ == "__main__":
    from chat_bot import config

    logging.basicConfig(level=logging.INFO)
    c = config.load()
    for k in ("in_scope_threshold", "oos_threshold", "oos_margin"):  # building needs no thresholds
        c["scope_gate"][k] = c["scope_gate"][k] if c["scope_gate"][k] is not None else 0.0
    gate = build_or_load(c)
    print(f"centroids: {len(gate.in_labels)} in-scope, {len(gate.oos_labels)} out-of-scope")
