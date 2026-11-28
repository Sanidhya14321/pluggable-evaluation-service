# Technical notes

## Core contract
| Piece | Where |
|---|---|
| `Case`, `TestSet`, `TargetConfig`, `Observation`, `Verdict` | `evalcore/models.py` (pydantic) |
| `TestSetRecord`, `Run`, `Result` tables | `evalcore/db.py` (SQLModel) |
| `Connector`, `Check`, `@check`, `Plugin`, `CheckContext` | `evalcore/plugin_api.py` |
| entry-point discovery (`evalcore.plugins`) | `evalcore/registry.py` |
| run loop, built-in latency metrics, `execute()` | `evalcore/runner.py` |
| thresholds → status → certified | `evalcore/decide.py` |
| p50/p95, seeded bootstrap | `evalcore/stats.py` |

## Decisions
- **Verdict is the metric.** A run-level check returns a `Verdict` carrying `value` and `ci`.
  `Metric` is an alias, so the documented interface holds without a second type.
- **The runner is the only catch-all.**
  - A connector exception is recorded as a `__connector__` error for that case, and every
    case-level check on that case becomes `error`.
  - A check exception, a non-`Verdict` return, or a `Verdict` that fails re-validation becomes
    `error`.
  - The runner rejects an Observation with NaN, inf or negative latency at the connector
    boundary, so one bad sample can't crash the whole run.
- **Built-in run metrics.** Latency and TTFT p50/p95 are computed for every run (`metrics_json`).
  They become gated checks (`latency_p95_ms`, …) only when the thresholds YAML names them. With
  no samples, the metric is `null` and a configured gate is NA.
- **The decision is stored on the Run** (`decision_json`). The report shows the decision as made
  at run time, even if the thresholds change later.
- **Test set integrity uses two witnesses.**
  - The published file is read-only, and its checksum is verified on load.
  - The file must match its `name@version`.
  - The database keeps a copy of every published set. `execute()` refuses to run when the two
    disagree, which catches a file rewritten with a fresh checksum.
- **Review is pinned to content.** `review` records `reviewed_hash`, the sha256 of the case
  without reviewer fields. Editing a case afterwards, in a draft or a fork, makes it unreviewed
  again.
- **The report UI** is FastAPI + Jinja with no JS build. Run page → failing check → failing case.

## Assumptions
- **Checksum scope:** canonical JSON of the cases, with reviewer metadata (`reviewed`,
  `reviewed_by`, `reviewed_hash`) excluded, as the brief specifies. Case order counts.
  Reviewing never changes the checksum.
  Set metadata is outside the checksum, because the brief defines it over cases. It is
  protected in other ways:
  - `name` and `version` must match the file path.
  - `plugin` is checked against the database copy and against the requested plugin.
  - `description` and `published_at` are informational only.
- **Case-level aggregation:** pass rate = `pass / (pass + fail + error)`, with NA left out of
  both numerator and denominator. Any `error` makes the check `error`, whatever
  `min_pass_rate` is. An error summary carries no value; the counts explain it.
- **`min_pass_rate` must be in (0, 1].** A value of 0 or less would certify a check that fails
  every case, so it is rejected at load time.
- **The threshold boundary passes:** `value == min` or `value == max` counts as pass.
- **Certification:** no required check is `fail` or `error`, and at least one required check is
  `pass`. Required checks that are NA are left out of certification. A run where everything is
  NA is **not** certified. `low_confidence` (n < 30, or the CI straddles the threshold) is shown
  but does not block certification.
- **Unconfigured checks are required.** A check that has no `min` or `max` configured and calls
  `ctx.threshold()` raises, so the result is `error`. A configured check that produced no
  results fails, which catches a renamed or removed check.
- **Config errors are exit 2 / HTTP 400:** unknown plugin, unpublished or tampered set,
  database copy disagreeing with the file, and missing, malformed or dishonest thresholds YAML.
- **Exit codes:** 2 means the run could not start. It is distinct from 1, "not certified".
- **Concurrency:** runs are serialised with a process-wide lock, because seeding and LLM-usage
  tracking are global. This is acceptable for synchronous `POST /runs`.

## Trade-offs / cuts
- `SQLModel.metadata.create_all` instead of migrations.
- A percentile bootstrap rather than BCa: it is simple and seeded.
- Echo bodies over 1 MB raise, so the result is `error` rather than a body silently truncated
  before checking. The stored raw evidence keeps a 4000-character preview plus the full length.

## Option A: RAG (`apps/rag_bot`, `plugins/rag`)

### Decisions
- **Chunking by structure.** One `## N. Heading` section is one chunk, with the id
  `<doc_id>#s<N>` and the title and heading prepended. The corpus gives 40 docs and 135 chunks; the
  longest is about 42 tokens, so the 350-token split rule never fires. `data/chunks.jsonl` is
  committed, and a test fails if it drifts from a fresh ingest.
- **BM25 is stemmed (Porter2).** Without stemming, "how many days to submit expenses" ranked the
  deadline section #13 in BM25 ("submit/expenses" vs "submitted/Expense"), and 3rd overall.
- **BM25 only ranks chunks that match.** Chunks with a BM25 score ≤ 0 get no BM25 rank and no
  RRF contribution. Ranking them anyway broke ties by chunk_id, so for "bereavement" (zero matches)
  hybrid returned POL-001/002/003… alphabetically. The gap between two zero-match ranks (1/100 −
  1/190) outweighed real dense differences.
- **The retrieval gate is tuned on a dev set, not the test set.** `apps/rag_bot/tuning/` holds 15
  answerable and 10 unanswerable questions, disjoint from the test set in both questions and
  topics. **Rule, used for every corpus:** `min_relevance` = the lowest answerable dev similarity
  minus a 0.035 margin, rounded down to 0.01. The margin exists because 15 dev questions is a
  small sample.
  - **Synthetic:** 0.635 → **0.60**. It refuses 0/15 answerable and stops 6/10 unanswerable.
    (An earlier version of this note called 0.60 "the highest value that refuses 0/15". That was
    wrong: 0.61–0.63 also refuse 0. 0.60 comes from the margin rule.)
  - **Real:** 0.718 → **0.68**. It stops **0/10** unanswerable dev questions, which score
    0.688–0.767 because 1,167 real chunks cover many adjacent topics. On real data the gate is
    effectively off.
  bge-small similarities overlap on both corpora (synthetic: bereavement leave 0.735 vs real
  questions around 0.64), so the model's refusal is the main defence. The gate is a cost and
  safety filter.
- **Profiles change config only.** `baseline` is hybrid, top-5, gate on, citation check on. `naive`
  is dense, top-2, no gate, no citation check. Both go through the same `pipeline.answer()`.
- **Plugin metrics are layered.** Run-level means (with a seeded bootstrap CI), refusal accuracy,
  over-refusal and citation grounding are the required gates. The per-case versions are
  `required: false` drill-downs, so a failing metric is still two clicks from the cases behind it.
- **The plugin ships `corpus.json`** (chunk → doc → title, generated from chunks.jsonl, sync-tested).
  Reasons can then name the document that holds the answer even when it wasn't retrieved, and the
  plugin works in the evalcore image, which doesn't include `apps/`.

- **Corpus-agnostic by design, not tuned to the sample.**
  - Ingest handles md/txt/pdf/docx, any heading style and nesting, metadata or filename-derived
    ids, and splitting by length. The sample corpus still produces a byte-identical `chunks.jsonl`.
  - Citations accept any doc id, `[id]` or `【id】`, and several ids in one bracket.
  - The plugin learns chunk and document names from the target's `GET /corpus` rather than from
    the bundled sample, and errors when a test set's gold ids don't exist in the target.
  - What does **not** transfer automatically is `min_relevance`. It is corpus- and model-specific
    and must be re-tuned on a dev set for each new corpus (`tuning/gate.py --dev`).
- **Observed real-model output quirks** (gpt-oss-120b on Groq), now handled:
  - lenticular-bracket citations `【POL-036#s3】`, which were refused as ungrounded before the fix;
  - narrow no-break spaces (`30\u202fdays`);
  - non-breaking hyphens (`Tier‑1`).
  Key facts are compared after NFKC, dash and quote normalisation.

### Assumptions
- **Key-fact matching** is normalised substring matching after lower-casing. It also equates
  ₹/Rs/INR forms, Indian digit grouping (1,50,000), number words up to "ninety-nine" and
  "per cent"/%. An answer that refuses scores 0 key facts on an answerable case.
- **`citation_grounded` is NA when the bot refused** (nothing to ground). The refusal itself is
  judged by `refusal_correct` and `over_refusal_rate`.
- **Rank-aware precision** follows Ragas: the mean of precision@i over the positions that hold a
  gold chunk, so missing gold chunks are left to recall. Plain precision@k is reported in the reason.
- **Refusal detection:** the exact refusal sentence, or a reply that contains it and cites
  nothing, counts as `model_declined`.
- **Test set name `rag/policies` is nested.** It works for review, publish and run. The core's
  `testset list` and API startup mirroring only look one level deep, so it appears there after
  its first run. Left unchanged, because Part 2 must not touch `evalcore/`.


### Multi-corpus (Part 2b)
- **One service, several corpora.** `config.yaml → corpora:` gives each corpus its own source
  dir, chunks file, index dir, corpus hash, organisation name and `min_relevance`. Profiles are
  shared, and `min_relevance` comes from the corpus. The corpus is chosen by env `CORPUS`, by
  `?corpus=`, or by the `/c/<corpus>/…` path prefix.
- **Why the prefix exists:** `plugins/rag` (frozen in Part 2b) fetches `{base}/corpus` without
  query parameters. With `?corpus=real`, gold ids would be validated against the *default*
  corpus and every case would fail loudly with a connector error. With `--target
  http://host/c/real?profile=…`, `/ask` and `/corpus` both resolve to the real corpus, with zero
  plugin changes.
- **Chunker:**
  - Fully numbered documents (the synthetic corpus) keep `#s<N>` ids and their v1 text format, so
    the synthetic `chunks.jsonl` is byte-identical and a test enforces it.
  - Other documents get heading-path slug ids (`GL-001#4-procedures/hotels/…`) and a
    `Title > Section > Subsection` prefix.
  - Long sections split as `-pN`, with about 50 tokens of overlap.
  - Slug-style chunks under 25 tokens merge into the previous chunk of the same top-level section.
    Merging is not applied to numbered documents, because many synthetic sections are under 25
    tokens and merging them would change certified ids.
- **Real corpus report:** 60 docs, 1,167 chunks; length median ≈139, p95 ≈360, max 423 (body ≤
  350 + 50 overlap, plus the breadcrumb).
- **Known risk:** slug ids can be long (up to about 170 characters). The model must copy them
  exactly to cite, and a typo makes the citation ungrounded. Step 4 shows whether that happens.
- **Why real data isn't the certification set:** it has no clean gold labels at scale. The
  documents are conditional and overlapping, and GitLab's text can't be redistributed, so its
  test set is reviewed separately.


## Option C (Part 3): ML classifiers
### Assumptions and deviations
- **Local first, deployment later (user decision, 2026-11-29).** CLAUDE.md says the next option
  waits until the previous one is deployed. The user chose to get every option working end to
  end locally first and deploy all of them at the end, so Option C started with the RAG bot
  undeployed.
- **Package layout.** The brief names `apps/ml_target/data.py`. The code lives in
  `apps/ml_target/ml_target/` (a nested package), the same layout as `rag_bot`, so the service
  runs as `uvicorn ml_target.app:app` from `apps/ml_target`.
- **No OpenML fallback.** OpenML "adult" v2 merges the official train and test files, so the
  held-out `adult.test` split can't be rebuilt from it. `scripts/fetch_adult.py` fails loudly if
  UCI is unreachable.
- **Provenance id.** Every cleaned row keeps `row_id` (`train:<line>` / `test:<line>`). This is
  how "no test rows in train/valid" is checked. Adult contains identical rows across the two
  files, so a content comparison would wrongly flag them.
- **Missing values.** `?` becomes the category `"missing"` in workclass, occupation and
  native-country. The numeric columns have no `?`.
- **Sensitive vs protected.** `sensitive_attributes: [sex]` is what fairness is measured by.
  `protected: [sex, race]` are never model features. `relationship` (Husband / Wife) stays a
  feature even though it is a proxy for sex: fairness is measured, not assumed.
- **Hashes.** The manifest stores `file_sha256` (the parquet bytes, which depend on the pinned
  pandas/pyarrow versions) and `content_sha256` (the data as CSV, which doesn't).
- **One validation split, four uses (as the brief specifies).** The 6,513 validation rows choose
  gbm's hyperparameters, its boosting rounds (early stopping on validation log loss), its
  isotonic calibration and both models' F1 thresholds. Reusing one split this way makes the
  validation metrics optimistic. They are reported only as training diagnostics; certification
  uses the held-out `adult.test`.
- **Early stopping on validation.** HGB's own `early_stopping` holds out part of the *training*
  data. Instead, gbm is fitted for up to 500 rounds, `staged_predict_proba` scores each round's
  validation log loss (patience 20), and the model is refitted with the best round count.
- **Calibration** uses `CalibratedClassifierCV(FrozenEstimator(model), method="isotonic")`
  fitted on validation. `cv="prefit"` is deprecated in scikit-learn 1.9.
- **`gbm_fair` (optional) is not built.** Fairlearn is not installed and the brief marks it
  optional. Fairness is measured on gbm and logreg as they are.
- **Artefacts are reproducible byte for byte.** Two trainings gave identical `model.joblib`
  sha256s, probabilities and thresholds, with pinned library versions. The model classes live in
  `ml_target/models.py`, so pickles from `python -m ml_target.train` can be loaded by the
  service.
- **Serving (`ml_target.app`).**
  - **Startup:** each model's `model.joblib` sha256 is checked against its `metadata.json`. A
    mismatch or a missing file refuses to start.
  - **Schema:** `/predict` accepts exactly the 10 features. `sex` and `race` are optional and
    ignored. Anything else (`fnlwgt`, `income`, …) is rejected with 422, so the label can't be
    sent by accident.
  - **Unknown categories:** a category not seen in training maps to `"missing"` for both models
    and is counted in the response. Without this, one-hot logreg would see an all-zero vector
    while gbm saw "missing".
  - **Labels:** `label = proba >= threshold`, using the threshold chosen on validation.
- **The image trains its own models** at build time from the sha256-verified UCI files (the
  root `.dockerignore` excludes local `models/`). Measured 2026-11-29 (Apple `container`,
  linux/arm64) against a local macOS build:
  - the same validation metrics and selected hyperparameters;
  - **gbm:** identical probabilities on 2,000 validation rows;
  - **logreg:** identical labels, but probabilities differ by at most 1.8e-11 and the threshold
    by about 1e-12. That is linear-algebra rounding (macOS Accelerate vs OpenBLAS).
  - The artefact sha256s differ between platforms, so a report's `model_sha256` says exactly
    which build was evaluated. Compare runs only within one build.
