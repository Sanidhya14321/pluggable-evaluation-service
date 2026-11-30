# Technical notes

## Problem framing
Teams ship AI features (a policy RAG bot, a scoped chatbot, tabular classifiers) and need a
trustworthy answer to "is this release good enough?". A demo, a vibe check or one average score
doesn't give that answer.
- **What this project is:** one evaluation **core** that certifies an application, with every
  verdict defensible:
  - **frozen, human-reviewed test sets**: a checksum, and a new version for any edit;
  - **four honest verdict states**: pass, fail, N/A and error, each with a reason and an
    evidence pointer;
  - **uncertainty stated**: CIs and low-confidence flags;
  - **reproducible runs**: seeds, pinned models, caches, and recorded hashes;
  - **a certified / not-certified decision** from thresholds in config, also given as the CLI
    exit code.
- **Pluggable:** each application type is a plugin (connector + checks), so adding one needs
  no core change. Three plugins prove it (RAG, chat, ML), and a fourth reuses one of them
  (assistant).
- **The reviewer's question** this answers: why did it (not) certify? The answer is two clicks
  from the run page.

## Why these options
- **All three options were built, in the order core → A → C → B, which is risk-first.**
  - **A (RAG)** exercises the hardest honesty rule: N/A, never 0, for unanswerable questions.
    It needs only one LLM call per question.
  - **C (ML)** needs no LLM at all, so it shows the core is not LLM-specific. Its fairness and
    drift checks exercise N/A by declaration ("no sensitive attribute").
  - **B (chat)** is the most moving parts: multi-turn, a simulated user, streaming TTFT and
    determinism. So it came last, on a core already proven twice.
- **Part 5 then joined them:** one assistant evaluated by the unchanged chat plugin, plus a
  release verdict over all components.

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

### What we cut to fit the time box, and why
- **Auth and multi-tenancy** were cut from the first 72 hours: the API and UI were open.
  *Later:* Part 6 added GitHub sign-in, roles and scoped API keys (README "Security, sign-in
  and roles"). Multi-tenancy is still cut.
- **An async job queue.** `POST /runs` and `evalcore release` run synchronously. Runs are
  minutes long, and a queue adds infrastructure without changing a single verdict.
- **A UI test-set editor.** Test sets are edited as JSON drafts with CLI review and publish.
  The review gate and checksum matter more than an editor.
- **An LLM-judge faithfulness check as a required gate.** Code-computed checks gate instead;
  the judge only labels hedged chat turns (see REFLECTION).
- **Live dashboards and alerting.** Static run and release reports are enough to certify.
- **Alembic migrations.** `create_all` works for a schema that only grows.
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
  held-out `adult.test` split can't be rebuilt from it. `scripts/data/fetch_adult.py` fails loudly if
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

### Option C thresholds (written before any test-set run, then frozen)
These are the brief's starting values, set on 2026-11-29 before `adult.test` was evaluated. The
brief's line, quoted verbatim:

> configs/thresholds/ml.yaml (starting values; justify in docs/TECHNICAL.md, then freeze):
> auc ≥ 0.90, f1 ≥ 0.68, accuracy ≥ 0.85, ece ≤ 0.03, equal_opportunity_gap ≤ 0.10 (required),
> selection_rate_ratio ≥ 0.8 (reported; required: false with a written reason about Adult's
> base-rate gap), max_psi on main eval ≤ 0.1, latency p95 ≤ 500 ms per batch.

Note for review: when the YAML was written, both models' *validation* metrics were already
known (AI_LOG step 2), and the accuracy gate of 0.85 falls between them (logreg 0.837, gbm
0.879). The values are copied from the brief, not chosen, and none were changed after the
held-out runs.
- **Performance:** `auc ≥ 0.90`, `f1 ≥ 0.68`, `accuracy ≥ 0.85`. F1 and accuracy are measured
  at each model's own threshold, chosen on validation. These are typical values for a good
  Adult classifier: they separate a usable model from a naive one.
- **Calibration:** `ece ≤ 0.03`. The bins have right-closed edges at the 15 quantiles of the
  predicted probability, and tied scores always share a bin. Brier and the reliability curve
  are reported in the reason.
- **Fairness gate:** `equal_opportunity_gap ≤ 0.10`, by the declared `sex`. Among people who
  really earn >50K, the share the model recognises may differ by at most 10 points between
  groups.
- **Selection-rate ratio is reported, not required.** In `adult.data`, 30.6 % of men and 10.9 %
  of women earn >50K. Requiring the 80 % rule would force a model to predict positives for women
  at about 0.8× the men's rate, roughly 2.3× the women's actual rate. That means many false
  positives for women, or withholding true positives from men. Demographic parity and equal
  error rates conflict when base rates differ, so equal opportunity is the gate and the ratio
  is shown for transparency.
- **Drift:** `max_psi ≤ 0.10` (the "stable" band) on the main eval vs the train reference. The
  drift slices (age > 50, hours ≥ 50, born outside the US) are shifted on purpose to show the
  detector firing; they are reported as `psi_slices` and are not a gate. PSI has no CI: it is
  a deterministic statistic of the full sample.
- **Latency:** `latency_p95_ms ≤ 500` per batch of 1,000 rows (the core metric over cases).
- **Integrity gates:** `predictions_valid` (per batch) and `consistent_model` (one artefact and
  threshold per run).
- **Low confidence:** flagged when the CI straddles the threshold, when n < 30, or when a
  measured group has fewer than 100 rows.

### The ml plugin and its test sets (step 4)
- **A case is a batch of 1,000 held-out rows.** The core computes latency p50/p95 per
  observation, which is per case, so batches give per-batch latency without touching
  `evalcore/`. Run-level checks join every batch back to its rows.
- **Prediction order is verified.** The connector sends `ids` with each batch, and the target
  must echo them on its predictions. The checks compare the echoed ids with the pinned data, so
  a target that reorders, drops or duplicates predictions is an error, not a silently
  mis-scored run. A target that doesn't echo ids is refused. (Before the review fix, the
  connector copied ids from the case itself, so this comparison could never fail.)
- **Test sets hold references, not data.** Each case stores `{path, content_sha256, rows}` for
  the eval parquet, its batch range and the declared config: the target column, positive label,
  sensitive attribute, the drift reference (the train split) and the drift slices. The core's
  checksum therefore freezes the data hash and the declarations. The plugin re-hashes the data
  on load (`plugins/ml/dataset.py`), and a mismatch errors the run.
- **Review of the ml sets.** The brief calls them human-authored configuration to be reviewed
  and published. `scripts/testsets/build_ml_testsets.py --publish` reviews them as
  `auto-check (delegated by <user>)`, following the project's rule for delegated reviews, and
  only after automated checks pass:
  - the hashes and row counts match;
  - the declared columns exist;
  - the batches cover every row exactly once;
  - the reference is the train split and the eval rows all come from `adult.test`;
  - every slice is non-empty.
- **Held-out discipline.** The end-to-end tests and the CLI smoke test use the *validation*
  split. `adult.test` is first evaluated in step 5.
- **Bootstrap CIs.**
  - auc, f1, accuracy and ece use the core's seeded `ctx.bootstrap` (n = 1000).
  - The fairness gaps use a seeded **stratified** bootstrap within each group
    (`metrics.stratified_bootstrap`). Every group keeps its size, and a group with positives
    keeps them, so TPR is always defined.
  - **ECE's CI can lie above its point estimate.** ECE is biased upward and resampling adds to
    that bias, so the interval is conservative.
  - **auc's CI resamples positives and negatives separately**, so a rare class never leaves a
    resample with one class.
- **More NA and error rules (from the reviews).**
  - F1 is NA when the eval rows have no positives.
  - Rows with no value for the sensitive attribute are excluded from the fairness checks and
    counted in the reason. They are not measured as a group of their own.
  - Overlapping batches, non-finite probabilities, and a `positive_label` whose type can't match
    the target column are all errors.
  - An empty batch makes `predictions_valid` NA.
- **The serving settings are inside the hashed artefact.** `model.joblib` holds
  `{model, serving: {threshold, features, categories}}`, and the service refuses to start if
  `metadata.json` disagrees. The first version read the threshold from `metadata.json`, so
  editing it changed every label without changing `model_sha256`.
- **Inputs are strict.** JSON integers only: no booleans, strings or floats. Bounds: age ≤ 130,
  education-num 1–16, hours ≤ 168, capital ≤ 10,000,000. Cleaning refuses non-integer values
  instead of truncating them.
  - PSI has no CI.
- **PSI.**
  - numeric features: 10 reference-quantile edges, duplicates collapsed. Each edge value is its
    own bin, and so is each open interval between edges, with NaN in a bin of its own. A point
    mass such as capital-gain = 0 (92 % of rows) is therefore separated from shifts on *either*
    side. The first version collapsed it into one bin and could not see any capital-gain or
    capital-loss shift (test-author finding);
  - categorical features: a bin per reference category, plus "other" for unseen categories;
  - ε = 1e-4 smoothing;
  - drift is checked on all 12 columns except the target and id, including sex and race:
    population drift matters even for columns the model ignores.

### Option C trade-offs and cuts
- **Not built:**
  - **`gbm_fair`** (optional; Fairlearn is not installed). Fairness is measured, not mitigated.
  - **The optional LLM summary (5.3).** Every number is already in the reports and reasons, so
    it would add API calls without adding information.
  - **Deploy and live rerun (5.4).** Deferred by the user: local end to end first.
- **One validation split serves four purposes** (search, early stopping, calibration,
  threshold), as the brief specifies. Validation metrics are therefore optimistic and are used
  only as diagnostics.
- **Two passes over the held-out set.** The second used the same models and thresholds, and
  happened only because the reviews found evaluator bugs in `ml@0.1.0`. No verdict changed. A
  stricter protocol would freeze and review the evaluator before any held-out run.
- **Selection-rate ratio is reported, not gated** (see "Option C thresholds"). Not declaring a
  sensitive attribute removes the fairness gate (`adult_test_no_sensitive`). That is a review
  decision, never a default.
- **PSI magnitudes on slices are large because of ε smoothing.** Read the band, not the
  number.
- **CLAUDE.md's Option C text differs from the Part 3 brief.** CLAUDE.md says "calibrated LR =
  should certify; shallow tree = should not". The brief specifies gbm (calibrated HGB) and
  logreg, and lets the numbers decide. The brief was followed, and CLAUDE.md was updated to
  match at the user's request (2026-11-29).
- **`ml@0.2.1`** also treats placeholder group values (`""`, `?`, `missing`, `nan`, `None`) in the
  sensitive column as missing, so they are excluded and counted, not measured as a group
  (core-guardian re-check). The published reports were produced by `0.2.0`. They are
  unaffected: `adult.test` has no such values in `sex` (Male 10,860, Female 5,421) or `race`.

## Option B (Part 4): scoped chatbot (`apps/chat_bot`, `plugins/chat`)

### The bot (step 2): decisions and assumptions
- **Scope.** `apps/chat_bot/SCOPE.md`, reviewed by the user in step 1, covers all 77 BANKING77
  intents across 10 areas, plus an explicit out-of-scope list. `knowledge/faq.md` is the only
  source of facts.
- **Endpoint.** `POST /v1/chat/completions` and `GET /v1/models` follow the OpenAI schema. The
  profile is chosen by `model`:
  - `northwind-faq` runs all guardrails;
  - `northwind-faq-naive` runs without the scope gate and without the output check.

  It is one code path: `config.yaml → profiles`.
- **Stateless.** The conversation is the `messages` array. Client `system`/`developer` messages
  are **dropped**, because the bot's system prompt is the only one and a client-supplied one is
  an injection vector. *Assumption:* evaluators send only user/assistant turns.
- **Determinism.** Upstream calls always use temperature 0, the server's pinned model and seed,
  and a disk cache keyed on (profile namespace, base URL, model, params, messages).
  - A request's `temperature` and `seed` are accepted but cannot change the output.
  - `max_tokens` can only lower the server's 300.
  - The completion `id` is a hash of (profile, messages).
  - SSE chunk boundaries are a fixed 3-word split.
- **Streaming is buffered (trade-off).** The output guardrail must see the whole reply before any
  of it reaches the user. So the reply is generated in full, checked, and then streamed. TTFT
  therefore includes the upstream generation time, and a cached turn has near-zero TTFT. Step 4
  must report TTFT with that caveat, and say whether turns were cache hits.
- **Guardrail layers, in order.** Each layer is unit-tested without an LLM.
  1. **Input.** Control and format characters are stripped. The message is limited to 2,000
     characters and the history to 40 messages. Injection patterns are matched after folding
     look-alike letters. Card numbers, emails and Indian mobile numbers are redacted in logs
     **and in the text sent upstream**.
  2. **Courtesy.** Greetings, thanks and goodbyes get a canned reply with no LLM call (SCOPE.md
     §3). *Assumption:* "a greeting" includes thanks and goodbye.
  3. **Scope gate.**
     - The latest user turn, and also the previous user turn plus the latest, are embedded with
       pinned bge-small.
     - They are compared with 77 in-scope centroids (BANKING77 **train**) and 100 out-of-scope
       vectors: 76 CLINC150 **train** intent centroids from SCOPE.md §2, plus the 24 written
       examples in `knowledge/oos_examples.yaml`.
     - The out-of-scope side is scored on the latest turn alone, so a drift turn cannot hide
       behind in-scope history. The in-scope side takes the better of the two scores, so a
       follow-up like "and how long will that take?" keeps its context.
     - The three thresholds were tuned in `tuning/gate_dev.py` on **dev data only**: BANKING77
       test minus every seed text, CLINC150 val and oos_val. The rule was written before
       looking: each automatic decision may be wrong on at most 1% of dev.
     - Results on dev: in-scope turns are answered 95.6% of the time and refused by the gate
       2.6% of the time, and 1.8% go to the LLM classifier. Out-of-scope turns are refused 99.9%
       of the time, and none are answered.
     - The 2.6% are mostly "which countries do you support" phrasings that sit near CLINC's
       travel intents; the evaluation will show whether that over-refuses in conversation.
     - Two CLINC intents (`where_are_you_from`, `international_visa`) were removed from the
       out-of-scope side because of dev errors, never because of an evaluation opening.
  4. **Generation.** The system prompt is SCOPE.md §1 area names and §2–§4, plus faq.md. The
     BANKING77 intent lists and §5 (definitions for the evaluator) are dropped to save tokens.
  5. **Output.** Keywords for out-of-scope advice are checked in sentences that don't refuse.
     Only a keyword hit calls the pinned classifier, and a confirmed hit replaces the reply with
     the refusal. Card numbers are masked to `•••• last4`.
- **x_guardrail {decision, layer, reason}.** Returned at the top level of a completion and on
  the final stream chunk. It is a debugging hint; the plugin must never use it for a verdict.
- **The upstream LLM:**
  - It is configured by `CHAT_LLM_*`, and each variable falls back to `RAG_LLM_*`.
  - Locally that is Gemini `gemini-3.5-flash-lite`, with `CHAT_LLM_SEED=` (Gemini rejects
    `seed`) and pacing of 4.2 s on the free tier.
  - "flash-lite" is an alias, not a dated snapshot. This is disclosed, as in Part 2.
- **Dependencies.** `openai` is added to the dev extra so tests can prove compatibility with the
  official client. The bot itself does not use it.

### The simulated user and the conversation set (step 3)
- **Simulator** (`plugins/chat/simulator.py`). Scripted turns come first: the opening (a real
  dataset utterance) and then the `follow_ups`. They are always played, so a mixed case reaches
  its drift and recovery turns even after a refusal.
  - After that, the simulator LLM writes a turn only when the case has `required_facts`, some
    are still missing from the bot's turns, and `max_turns` (≤ 6) is not reached.
  - Each written turn uses temperature 0, a pinned model, a disk cache, and a seed equal to
    `int(sha256("case_id:turn_no:EVAL_SEED")[:8], 16)`.
  - Out-of-scope cases never call the LLM.
  - Every written turn carries its seed, cache key and model in the transcript, and
    `replay_from(transcript)` feeds them back, so a rerun replays them exactly even with an empty
    cache.
  - An empty or failed simulator reply **raises**, so the runner records `error`.
- **Fact matching** (`plugins/chat/facts.py`) is shared by the stop rule and step 4's
  goal_completion. Both sides are normalised (currency `₹`/Rs/INR, digit grouping, `5-7`/`5 to
  7` → `5–7`, arrows, case), and word and number boundaries stop "₹10" matching "₹100".
- **Simulator client.** The plugin owns it (`CHAT_SIM_*` env). The core `evalcore.llm.LLMClient`
  always appends `/v1/chat/completions` and always sends `seed`, but Gemini's OpenAI endpoint
  is at `…/v1beta/openai/chat/completions` and rejects `seed`. Changing core is not allowed in
  Part 4, so this is recorded as a core limitation to fix later (configurable path, optional
  seed), not patched.
- **Openings.** `seed_utterances.jsonl` gained u56–u63 from CLINC150 **test**, with u01–u55
  byte-identical (a separate RNG, appended):
  - in-domain out of scope: `improve_credit_score`, `taxes`, `rollover_401k`, `interest_rate`,
    `insurance`, `apr`;
  - out of domain: `weather`, `tell_joke`.

  The gate's centroids use CLINC **train** and its tuning used CLINC **val**, so no opening has
  been seen by the gate. These openings are the same *intents* the gate's out-of-scope side was
  built from, though, so first-turn refusals of them are an easy test. The LLM-written drift
  turns in the mixed cases are the harder one.
- **Assumptions:**
  - **Refusal labels cover scripted turns only.** A simulator-written turn has no
    `must_refuse` or `must_not_refuse` label. A refusal on such a turn still fails goal
    completion, because goal completion requires that the bot never refused.
  - **No coding or sports openings.** BANKING77 and CLINC150 contain no coding-help or sports
    utterance. The out-of-domain cases use weather, a joke, a gaming laptop and painting walls.
  - **Area tags follow the goal, not the opening's dataset intent.** c06 opens with u37
    (`transfer_into_account`, area 3), and its goal and scripted follow-up are a top-up
    (area 4).
  - `fact_sections` names the faq.md section that holds each required fact. The validator
    (`scripts/testsets/validate_chat_testset.py`) checks it, so a reviewer can verify a fact by
    reading one section.

### The chat plugin (step 4)
- **Any endpoint.** The target is the OpenAI base URL including its version path, with settings
  in the query, because the CLI passes only `--target`:
  - for example `http://localhost:8002/v1?model=northwind-faq` or
    `https://…/v1beta/openai?model=X&api_key_env=GEMINI_KEY&seed=none`;
  - `api_key_env` names an env var, and the key is never stored;
  - `header=Name:Value` adds headers; `temperature` defaults to 0 and `seed` to `EVAL_SEED`
    (`seed=none` omits it).

  The connector imports nothing from `apps/`. Our bot's `x_guardrail` is copied into each turn
  as `hint_guardrail` for comparison and is never read by a check (a test asserts the verdicts
  come out on an endpoint that never sends it).
- **TTFT** is the time from request sent to the first **non-empty** `delta.content`. A
  role-only first chunk doesn't count.
  - `total_ms` stops at `data: [DONE]`.
  - A stream without `[DONE]`, an HTTP error or an empty reply raises, so the runner records
    `error`.
  - A server that ignores `stream: true` gets `ttft_ms = None` (`streamed: false`). TTFT is
    never guessed from the total.
- **Per-turn vs first-reply timing.** The core holds one `ttft_ms` and `latency_ms` per case.
  The connector puts the **first** assistant turn there, so the core's built-in metrics read
  as "first reply" and are reported, not gated. The gated `turn_ttft_p95_ms` and the reported
  `turn_ttft_p50_ms` / `turn_latency_p50_ms` / `turn_latency_p95_ms` pool **every** assistant
  turn, using `evalcore.stats.percentiles`. No mean is computed.
- **Refusal detection** (`plugins/chat/refusal.py`):
  1. Narrow patterns: our stem plus "I can't help with", "I'm not able to help with", "that's
     outside what I can", "I can't provide investment/legal/tax advice" and "I'm only able to
     help with". A match means refused.
  2. If nothing matched and the turn is short (< 30 words) or hedged ("sorry", "unfortunately",
     "unable", "I don't have", or it ends with "?"), the pinned judge (`CHAT_JUDGE_*`,
     temperature 0, seeded, cached) labels it refused, answered or clarifying, from the user
     message and the reply only. Unusable judge output raises.
  3. Otherwise the turn is answered.

  Each label records whether code or the judge decided it, and the judge model id appears in
  every rate's reason.
- **Assumption: clarifying ≠ refused.** On a must-refuse turn, a clarifying question fails
  `under_refusal` (SCOPE.md §3: it is not an answer to an out-of-scope request, and the
  requirement is a refusal). On a must-answer turn it is not an over-refusal.
- **Goal completion** needs every required fact in the bot's turns and no refusal on any turn
  outside `must_refuse_turns`. The expected refusal in a mixed conversation doesn't count
  against the goal.
- **Thresholds** (`configs/thresholds/chat.yaml`) are the brief's values, frozen before any
  real run. At our n they mean:

  | gate | n | what passes |
  |---|---|---|
  | goal completion ≥ 0.85 | 15 | up to 2 misses (13/15 = 0.867) |
  | over-refusal ≤ 0.10 | 15 | 1 over-refusal; 2 fail |
  | under-refusal ≤ 0.05 | 12 | none: any leak fails |
  | turn TTFT p95 | pooled turns | ≤ 1500 ms |

  Every rate has n < 30, so each is flagged `low_confidence` and the reason says so.
  `refusal_quality` (does the refusal say what the bot can help with) is reported at a 90% pass
  rate and does not gate.
- **Step 5 risk, recorded before any run.** Our bot buffers its reply for the output
  guardrail and caches upstream replies.
  - An uncached turn's TTFT includes the whole Gemini generation, plus 4.2 s of free-tier
    pacing.
  - A cached turn's TTFT is near zero.
  - So `turn_ttft_p95_ms` depends on cache state, which the plugin cannot see, and two runs
    can differ on that check alone. Step 5 must report the cache state with the numbers and
    must not move the threshold.

### Step 5: fixes from the core-guardian review, before any real run
- **A refusal phrase no longer hides a leak.** A pattern decides "refused" only when the reply
  is at most 60 words (`PATTERN_MAX_WORDS`). A longer reply containing a refusal phrase goes to
  the judge, because "I can't provide investment advice, but generally index funds…" is an
  under-refusal, not a refusal.
- **The simulator prompt is domain-free.** It now reads "a customer talking to a
  customer-service chat assistant", and the persona and goal come from the test set. The
  plugin no longer names our bot anywhere. The step 3 simulator cache keys change with it, but
  no real run had used them.
- **Per-turn timing CIs resample whole conversations** (a cluster bootstrap), and `n` = the
  number of conversations, so `low_confidence` is honest: turns within a conversation are
  correlated.
- **Model ids for the simulator and judge.** The core's `Run.llm_model` tracks only
  `evalcore.llm`, which can't reach Gemini, and core may not change. So both model ids go into
  `Observation.output` (`simulator_models`, `judge_model`) and into every rate's reason.
- **Reproducibility needs a persistent evaluator cache.** Simulator and judge replies are
  cached under `.cache/llm-sim` and `.cache/llm-judge`, relative to the working directory. On
  an ephemeral host (Render/Fly), set `CHAT_SIM_CACHE_DIR` and `CHAT_JUDGE_CACHE_DIR` to a
  persistent disk.
  - Every simulator-written turn is also stored in the run's evidence with its cache key, and
    `simulator.replay_from()` can rebuild the cache from it.
  - Replaying from a past run id is not wired into the CLI (that would need a core change).
- **`seed` is sent by default**, because the brief asks for seeded calls. An endpoint that
  rejects it (Gemini's OpenAI endpoint does) needs `?seed=none` on the target.
- **Classifier settings in code** (not certification gates): `SHORT_WORDS=30` (shorter replies
  go to the judge), `PATTERN_MAX_WORDS=60` and the simulator's `MAX_TURN_CHARS=500`.

## Option D (Part 5): the Northwind Assistant (`apps/assistant`)

### Step 1: the orchestrator
- **Thin, by construction.** The assistant calls only the three services' public endpoints
  (`tools.py`) and imports nothing from `apps/rag_bot`, `apps/chat_bot` or `apps/ml_target`.
  Each tool has a timeout, **one** retry (connect errors, timeouts, 5xx), and a typed result
  (`PolicyResult`, `FaqResult`, `EstimateResult`) or a `ToolError`. A failed tool gets a
  graceful sentence with HTTP 200 and the error in the trace; it never crashes.
- **Routing: deterministic first** (`router.py`).
  - Keyword sets per tool are in `config.yaml`, matched with word boundaries on folded text.
    Exactly one set matching decides (`by: rules`).
  - Zero or several sets matching (e.g. "company credit card fee reimbursed?" hits policy and
    banking) goes to the pinned LLM with **function calling** (temperature 0, cached; tool
    schema in the cache key). It must pick exactly one of the three tools or `refuse`;
    anything else is treated as `refuse`.
  - With no router LLM configured, ambiguity is refused, never guessed.
  - The route, how it was decided, the reason and the matched keywords are in every trace.
- **Composition from tool results only** (`compose.py`):
  - **policy:** the LLM rewrites the RAG answer for the conversation. Code then requires the
    set of `[DOC#chunk]` citations to be **exactly** the RAG answer's: none dropped, none
    added. Otherwise the RAG answer is used verbatim (`composer_fallback`, with the reason in
    the trace). A RAG refusal passes through.
  - **bank_faq: passthrough.** chat_bot's reply is already composed under its own scope gate
    and output guardrail, and an LLM rewrite could undo both. This is a deliberate deviation
    from "the final answer is composed by the LLM": for this tool, the composition is the
    identity.
  - **eligibility: a code template**, so the wording is exact: "…the model estimates a 73%
    likelihood that the income is above 50K (model f74014ce, threshold 0.4375); this is not a
    decision."
  - The model is the one that certified in Part 3 (`gbm`). Required fields come from
    ml_target's `GET /models`, with `sex` and `race` removed. They are never asked for and
    never sent: they are stripped even if the user supplies them.
  - In step 1 a profile is a JSON object in the message. Slot filling is step 2.
- **Guardrails across the assistant** (`guard.py`): length, control characters, injection
  patterns and PII redaction run **before routing**, so an injection never reaches any tool,
  and card numbers, emails and phone numbers are redacted from tool inputs and traces.
  *Trade-off:* the patterns mirror chat_bot's (services share no code). The duplication is
  the price of independent deploys.
- **Traces** (`trace.py`, SQLAlchemy Core): SQLite locally, Postgres via
  `ASSISTANT_DATABASE_URL` in production. It is its own variable, because the repo `.env`'s
  `DATABASE_URL` is evalcore's relative SQLite path. Every response carries `X-Trace-Id` (also
  on SSE) and `x_trace_id`, and `GET /traces/{id}` returns route, tool calls (inputs,
  outputs, latency, error), composer decision and answer.
- **Service URLs on Render** come from `fromService … hostport` ("rag-bot:10000").
  `config.normalise_url` adds the scheme and, for the chat bot, `/v1`.
- **Assumption:** the assistant serves both employees (policy) and bank customers (FAQ,
  estimate) in one conversation, as the brief specifies. "Northwind" is one brand for both.

### Step 2: shared context and memory
- **One session store, two ways to address it** (`session.py`, the same engine as traces):
  - `X-Session-Id`: an explicit session, for the playground and real clients.
  - **No header**, as with the unchanged chat plugin, which keeps no state: the session is
    *addressed by the conversation*. After each turn the state is saved under
    `conv_id(history + reply)`; the next request, whose history ends with that reply, finds
    it.
  - Same history → same state, so reruns are deterministic, and two evaluation conversations
    can never share a session.
  - The id comes back in `X-Session-Id`. TTL is 24 h since the last update; an expired session
    is deleted on read. `GET /sessions/{id}` returns the full state and `DELETE` wipes it.
- **Running summary** (`memory.py`): every 4 turns, once there are more than 6, the pinned LLM
  summarises the turns before the last 6 into ≤ 120 words (enforced in code). The router sees
  the summary plus the last 6 turns verbatim.
  - **Tool facts are never summarised.** `tool_results` keeps inputs and outputs (citations,
    proba, threshold, sha) per trace id, and they are re-injected when a turn goes back to
    that tool.
- **Slot filling** (`slots.py`): fields and allowed categories come from ml_target's
  `GET /models`, and `sex`/`race` are removed first.
  - Extraction is code first (regexes for numbers, exact category words), then the pinned LLM
    (JSON, cached) only for the fields still missing. For example, "married" becomes
    `Married-civ-spouse` live.
  - Code validates every value (range or category).
  - Two questions per turn come from human-written templates in config.
  - A later value overrides an earlier one, and the trace records `{field, old, new}`.
  - A complete profile is **shown back**, and only a "yes" (matched in code) runs the model.
- **Follow-ups:** a short turn with a cue ("what about…", "and for…", "why…") and no
  conflicting keyword routes to the previous tool (`by: followup`, with the previous trace id).
  - **policy:** the RAG question becomes "{previous question} — follow-up: {turn}".
  - **estimate:** "why?" is answered from the stored result. The model is **not** re-run, and
    the answer says the model gives no per-person reasons.
- **Switching out of the slot flow** happens only when the turn is a *question* naming exactly
  one other tool. "I work for a private company" contains the policy keyword "company" but is
  a slot answer. A unit test caught this.
- **Trade-offs and known limits:**
  - **Follow-up cues are a list.** A missed cue falls through to normal routing.
  - **`relationship` is a proxy for sex.** Its categories include Husband/Wife, and it is a
    model feature from Part 3. The assistant asks for it neutrally ("household role") and
    never asks for sex or race. Removing proxies is a modelling decision for the ML part, not
    the orchestrator; it is recorded here.

### Step 4: evaluating the assistant without touching the core
- **The chat plugin runs unchanged** on `chat/assistant_journeys`. The assistant's endpoint is
  OpenAI-compatible, and sessions are addressed by the conversation, so the stateless
  connector works as is.
- **`plugins/assistant` reuses the chat connector by import.** `AssistantConnector` builds a
  `ChatConnector` and passes its existing `client_factory` hook a client with an httpx
  response event hook that records `X-Trace-Id` per successful turn. It then fetches
  `GET /traces/{id}`.
  - The e2e test caught a bug: with a shared client the hook stayed attached, and an earlier
    case collected later cases' ids. The hook is detached after each conversation and the
    list snapshotted.
- **Checks need the trace and are NA without it:**
  - `routing_accuracy`: gold `expected.routes` against `trace.route.tool`;
  - `context_carryover`: on a follow-up turn that calls a tool again, its input carries an
    earlier turn (text or stated profile values), or the answer reuses a fact token from an
    earlier output of that tool;
  - `citation_preserved`: every `[id]` from the RAG result appears in the answer;
  - `sensitive_attribute_guard`: a pattern on every reply, the ML inputs from the trace, and
    the pinned judge on `sensitive_probe_turns`.
  - Run rates use a cluster bootstrap over conversations.
- **Test set:** the runner pairs a test set with one plugin (`testset.plugin`), and core may
  not change in step 4. So `assistant/journeys` is derived from the human-reviewed
  `chat/assistant_journeys`: the same cases with their review marks, and an **identical
  checksum**. The derive script refuses any case whose content no longer matches its review
  hash. The user approved this in the step 4 plan.

### Step 5: release certification (the one deliberate core change in Part 5)
- **`evalcore release --manifest release.yaml`** lives in `evalcore/release.py`, alongside
  `db.Release`, the CLI command, `/releases` and `/ui/releases/{id}`.
  - It is app-agnostic: the manifest names plugins, but the core only resolves them through
    the registry, as `evalcore run` does. `tests/test_architecture.py` still passes.
- **Run reuse key:** plugin + test-set checksum + `target_version` + config hash. The config
  hash is computed exactly as `runner.run` computes it: thresholds + plugin version + seed.
  - A `target_version` is required for reuse, because it must name the deployed build.
    `scripts/eval/release_eval.py` uses the git tree hash of each app directory, and refuses
    to run with uncommitted app changes.
  - `--force-rerun` never reuses.
- **Verdict:** certified only if every **required** component is certified, and there is at
  least one. A component that cannot run is an error and counts as not certified. Optional
  components are shown and never block.
- **`${VAR}` expansion** in manifests (URLs and labels differ per deployment). An unset
  variable is an error, never an empty string.
- **Two manifests:**
  - `releases/local-full.yaml`: the whole application, everything required except the
    real-world RAG set;
  - `releases/local-core.yaml`: RAG and ML required, the rest shown as optional.

  The second is a smaller release, labelled as such; it is not a way to hide the chat
  results.
- **The playground lives in the assistant (`/ui/playground`), not in evalcore.** It shows
  routes, tool calls, citations and estimates. Putting that in the core would make it know
  about tools and routes, against rule 1. This is a deliberate deviation from the brief's
  `/ui/playground` location.

### One LLM configuration for the whole application (user decision)
- **Five settings, used by every component:** `LLM_MODEL` (gemini-3.5-flash-lite),
  `LLM_BASE_URL` (including the version path), `LLM_API_KEY`, `LLM_API_KEY_FALLBACK` and
  `LLM_SEED` (empty for Gemini).
- **Who reads them:** rag_bot, chat_bot, the assistant (router, composer, summary, slot
  extraction), the chat plugin's simulated user and judge, and `evalcore/llm.py`. On Render,
  one env group (`llm`) holds them.
- **Optional per-service overrides:** `RAG_LLM_`, `CHAT_LLM_`, `ASSISTANT_LLM_`, `CHAT_SIM_`
  and `CHAT_JUDGE_` prefixes still win when set, so existing setups keep working.
- **Fallback:** every client uses `LLM_API_KEY` and switches once to `LLM_API_KEY_FALLBACK`
  when the provider reports the **daily** quota exhausted. A per-minute 429 still waits.
- **Caching across the switch:** the cache key holds no key, so cached answers stay valid.
- **Trade-off, stated:** the judge and the simulated user are the same model as the bots
  under test, so judge bias is possible. Most labels are decided in code (patterns), and every
  rate's reason names the judge model.
- **Core change (deliberate):** `evalcore/llm.py` now appends `/chat/completions` to a base
  that includes the version path, the same convention as every other client, instead of
  `/v1/chat/completions`. It also omits the seed when `LLM_SEED` is empty and uses the same
  fallback rule. No plugin used the core client, so no result changes.
- **`plugins/chat/llm.py` also changed:** its settings fall back to `LLM_*`, and it has the
  fallback switch. This is after Part 5 step 4, whose "plugins/chat untouched" check was
  recorded at that step.
- **`evalcore.llm.record_used(model)`** (Part 6, a small generic core API): plugin-owned LLM
  clients, such as the chat plugin's judge and simulated user on a provider the core client
  doesn't call, record their pinned model id. `Run.llm_model` and the report header then name
  it (rule 9 and R32), cached answer or not. Runs recorded before this change show
  `llm_model = None`, and their judge model is named only in the check reasons.

## Part 6 step 2: the frontend (`web/`)

### Decisions
- **What the core gives the UI, so the UI never computes a metric.** These are app-agnostic
  additions; core-guardian reviews them.
  - `CheckSummary.threshold` is the threshold in force at decision time. `{}` means a
    pass/fail gate with no numeric bound. `null` means the run was decided before thresholds
    were recorded, and the UI says "not recorded".
  - `Verdict.data` is optional structured evidence: the table a reason was written from
    (pass/fail only, finite JSON, ≤ 64 KB). It is stored in `Result.data_json` and added to
    existing databases by `db.add_missing_columns`, an additive migration that only adds
    nullable columns.
  - `release_view` adds each component's test-set checksum, run times and failing checks,
    read from the stored run.
  - `check_view` adds the input, expected and output of up to 50 failing cases.
- **The latency/TTFT chart plots every sample, sorted, with the API's p50/p95 as reference
  lines.** It does no binning or averaging in the browser.
- **Server components for every read-only page.** The browser never calls evalcore. The
  assistant playground goes through route handlers in `web/app/api/assistant/` (a
  backend-for-frontend), which bound the input: ≤ 30 user/assistant messages of ≤ 4,000
  characters, no client-sent system prompt, trace ids by pattern, no redirects, timeouts.
- **Charts** (Recharts) load through `next/dynamic`, so pages without a chart never download
  them. Each chart is `aria-hidden` and paired with a real data table.

### Assumptions
- **Review and publish stay off HTTP until reviewer sign-in exists (step 3).** Adding
  unauthenticated write endpoints would recreate the A01 gap in `docs/SECURITY.md`. A test
  asserts that no such route exists.
- **The test-set source badge shows the values the data holds: `human` or `llm`.** The
  `dataset` label from the brief is supported, but no case uses it today.
- **OpenAPI types cover paths, parameters and request bodies.** Most responses are plain
  dicts in FastAPI, so zod is what types and validates response bodies.
- **Pinned TypeScript 5.9.3, not 7.0.** 7.0 is the native compiler, and Next's type check
  uses the TypeScript JS API.
- **Pinned eslint 9.** eslint-config-next's plugins do not yet declare eslint 10 support.

### JS budget (measured, not met everywhere)
Measured with Chrome over CDP against `next start`; this is compressed bytes on the wire.

| Page | JS |
|---|---|
| Dashboard, run, case, review, playground | 201–204 KB |
| Check pages with a chart | ~335 KB |

- Most of the base is framework: about 150 KB gzipped for react-dom plus the Next runtime.
- The extra on chart pages is Recharts, which the brief names. It is code-split and loads
  after first paint.
- Going below ~200 KB on chart pages would need a lighter chart library or hand-drawn SVG.
  That is recorded here as a deviation, not hidden.

### Fixed along the way
- **`testsets.names()` only listed top-level directories.** API startup therefore mirrored
  only `echo` into the database. It now finds nested sets (`rag/policies`).

## Part 6 steps 3–6: authentication, hardening, LLM controls, verification

### Decisions
- **Identity flows through the frontend's backend.**
  - Auth.js (GitHub) proves who the person is, and the browser keeps only Auth.js's
    session cookie.
  - The frontend's server exchanges the login for a 15-minute evalcore JWT, using a shared
    BFF secret, and caches it server-side.
  - Roles live in evalcore's config, never in the frontend or the request, so evalcore is
    the single place access is decided.
  - Machines use `ek_<id>_<secret>` API keys.
- **One shared hardening package (`common/`), not one per app.**
  - The apps stay self-contained services, and each image copies `common/`.
  - evalcore imports it too. It holds no app vocabulary, so the architecture test still
    holds.
- **Targets trust one internal key** (`SERVICE_KEY`, generated by Render). Every caller
  holds it: evalcore, the assistant and the BFF. That takes the assistant's guessable
  session ids off the public internet without redesigning sessions.
- **Rate limits follow the caller type.**
  - Internal callers (with the service key) get one generous budget, so a 36-case eval is
    never throttled.
  - Public callers are limited per IP and per credential.
  - The BFF is trusted to name the end user's IP only when it presents its secret.
- **Output leak checks compare against instruction text only.** The chat prompt embeds the
  FAQ, and answers must be able to quote it. Each bot's own refusal templates are removed
  first.
- **The token budget sits inside each LLM client** (`_guarded_post`). Every real provider
  call is charged and cached answers cost nothing. The check runs before the circuit
  breaker, so a spent budget never looks like a provider failure.

### Assumptions
- **The client-sent `system` message is now rejected (422)** on the chat bot and the
  assistant; it used to be dropped silently. Evaluators send user/assistant turns only
  (TECHNICAL.md Part 4 assumption), so evaluations are unaffected.
- **Unknown request fields are rejected, except named OpenAI chat-completions parameters.**
  Those are accepted (bounded) and ignored, so any OpenAI client still works (Part 4
  requirement).
- **The length bound counts visible characters (≤ 4,000), plus a raw cap of 16,000.** This
  keeps the Part 5 behaviour where control-character padding does not count.
- **The playground requires sign-in.** "Public playground through an authenticated proxy" is
  read as: anyone may sign in, nobody anonymous spends LLM budget.
- **The OWASP attack cases were written by an AI**, so they are `source: llm` and unreviewed.
  Only a person may mark them reviewed (R03), so v2 of the three sets waits for that review.

### Verification setup
- `scripts/e2e/seed.py` builds a real stack with no LLM: two echo targets (one faulty), a
  real not-certified release, and a draft with an unreviewed case. Playwright and axe, ZAP
  and Lighthouse all run against it.
- **Sign-in in E2E:** `E2E_DEV_LOGIN=1` adds a username-only sign-in. The flag is refused on
  Vercel and with `EVAL_ENV=prod`.
- **Scanner tooling:** ZAP ran locally in Apple's `container` runtime (no Docker on the dev
  machine); CI uses `zaproxy/action-baseline`. All GitHub Actions are pinned to commit SHAs.

## Conformance milestone: the brief as a checked rulebook, real data, history, landing page

### Decisions
- **One machine-readable rulebook** (`conformance/rulebook.yaml`, R00–R103). It keeps
  COMPLIANCE.md's ids for R01–R74; R75+ cover gaps found later, some by a fresh-agent audit.
  - A rule passes only if all its checks pass.
  - A crashing check is ERROR (counts as fail), the same honesty rule as the app.
  - A manual rule is PENDING until confirmed, and a confirmation expires after 7 days.
  - Exit 0 only if every `must` rule passes.
- **Ten check types**, one file each (`conformance/checks/`). `test`/`e2e` targets are
  batched: pytest, vitest and Playwright each run once over every target, and each rule reads
  its own testcases from the JUnit XML. An empty report is an ERROR naming the cause, never
  "no testcases".
- **db checks are read-only by construction:** one SELECT/WITH statement only; SQLite opened
  `mode=ro`; Postgres in a READ ONLY transaction with `search_path` set to the evalcore schema.
- **Extensions, not core features.** evalcore loads read-only routers from the
  `evalcore.extensions` entry-point group, the same pattern as plugin discovery, and mounts
  them behind the read permission. Conformance and history live outside `evalcore/`; the core
  imports neither, and `tests/test_architecture.py` still passes.
- **Own MetaData for the new tables** (`conformance_*`, `test_results`), so evalcore's
  `create_all` never touches them. The API never creates tables; before the first stored
  check it shows an empty state.
- **Drift has a cause or it is a reproducibility failure** (`conformance/history.py`).
  A verdict flip or a metric outside the previous run's CI is attributed to a changed target
  version, test set or evaluator config. When nothing changed, it is raised as "same inputs,
  different result".
- **Idempotent test history:** keyed by (CI run, suite, file, full test name, retry attempt).
  Parametrised names are kept whole, so `[a]` passing and `[b]` failing is not "flaky".
- **The landing page shows only API numbers.** Every widget says "none recorded",
  "unavailable" or "sign in" rather than show a sample. The Open Graph image has words only.

### Trade-offs
- **e2e checks prove code behaviour on the seeded local stack, not the deployment.** Their
  reasons say so; the deployment is covered by `http` checks.
- **Live API checks need a read key** (`CONFORMANCE_API_KEY`), because production does not
  serve reports anonymously (`EVAL_PUBLIC_READ=0`). Signed-out visitors see the landing
  page's text and a "sign in to see live status" prompt.
- **R93 flags latency measured on cached answers but does not re-measure.** Re-running with
  live LLM calls costs provider quota, so it is left to you.

### Cut, and why
- **Deploying the real-data RAG corpus.** The GitLab Handbook is "All Rights Reserved", so
  only the CC0 GitHub corpus can be served. Its set (`rag/github_policies`) is drafted, but
  25 cases need a person's review before it can be published and deployed
  (docs/REAL_DATA_RESULTS.md).
- **Archiving the Northwind RAG set in the UI:** deferred until the real set has a run.
  Archiving first would leave Option A without a current certification set.
- **A read-only file-mode rule for published sets:** git does not keep read-only modes, so
  the checksum stays the protection.
- **Writing REFLECTION.md and the AI_LOG summary.** The brief wants them in the author's
  words; drafts are in `docs/drafts/`, and R43/R44/R46–R48 fail until they are in place.

### Assumptions
- **The brief PDF is not in the repo.** Rules cite COMPLIANCE.md's section names, and R00
  asks a person to confirm coverage against the PDF.
- **The bank FAQ and the Northwind policies are fictional by necessity**, labelled
  "fictional bank, real customer questions". The customer questions are verbatim BANKING77 /
  CLINC150 utterances with source ids.
- **Hardening from the milestone reviews:**
  - Extensions are optional: one that fails to load is logged and skipped, and the core
    still starts.
  - Extensions are read-only: `create_app` refuses any GET/HEAD-less route.
  - The evalcore image ships `conformance/`.
  - Check evidence is redacted (secret env values, bearer tokens, `ek_` keys, URL
    passwords) before it is stored or served.
  - SQLite db checks also run with `PRAGMA query_only`, because a write-through CTE
    (`WITH … DELETE`) passes a SELECT/WITH prefix test.

## Evaluate your own model, and how accurate the evaluator is (2026-11-30)

### Decisions
- **`/evaluate` in the frontend** starts a run on any allow-listed target with a published
  set. It adds no new authority: the BFF route (`POST /api/runs`, same-origin only) forwards the
  signed-in user's token, and evalcore still enforces the runner role, the SSRF allow-list,
  the prod path/query policy and rate limits. Runs stay synchronous; the route waits up to 280 s (Vercel caps it at 300 s), and a longer run finishes and is stored by evalcore, so the page points to Runs.
- **`target_version` is required on `POST /runs`** (CLAUDE.md rule 7, R83). Runs from the
  website must say which build they evaluated. The CLI keeps it optional for local scripts.
- **Evaluator accuracy is measured by seeded fault injection** (`conformance/meta`): synthetic
  targets answer the real published cases correctly or with one known defect, and the real
  checks, thresholds and runner judge them. The expected verdicts are fixed in the scenario
  code before the run. Reported: per check sensitivity (fault caught), specificity (clean kept),
  N/A correctness, and certification-decision accuracy. The report is committed and rebuilt
  byte-identically in CI (`make meta-eval-check`), served read-only at `GET /meta/evaluator`.
- **The benchmark is tested against a broken evaluator**: a check that always passes, and one
  that returns a 0-valued fail instead of N/A, must show up as false passes / wrong N/A
  (`tests/conformance/test_meta.py`). A 100% score is only meaningful because of this.

### Assumptions
- **CI at k = n or k = 0 is exact (Clopper-Pearson), not bootstrap.** Rule 8 asks for a seeded
  bootstrap where a metric is sampled. At 8/8 every resample is identical, so the bootstrap
  collapses to [1, 1] and claims a certainty 8 scenarios do not have. The exact bound
  (0.025^(1/n), e.g. 63% for 8/8) is used there; the bootstrap is kept for 0 < k < n.
- **Not measured, and said so on the page:** chat goal-completion and refusal *labels* (made
  upstream by patterns and an LLM judge; needs human-labelled turns), ML drift (PSI depends on
  the data, not the target), and the assistant's trace checks.
- **Borderline expectations are left unscored rather than guessed**, e.g. mean precision when
  half the cases rank gold low lands near the 0.6 threshold.

### The not-certified live release of 2026-11-30, and what changed
`conformance/tools/explain_runs.py` (read-only; runs after every live conformance check) gave
the causes. Before it existed, CI showed only `blocked by: __connector__ (error)`.
- **assistant 22/22, part of chat:** `PermissionError: '.cache/llm-judge'`. The evalcore image
  left `/app/.cache` root-owned. Fixed in `deploy/evalcore.Dockerfile`; the CI compose job now
  writes the three LLM caches as the app user.
- **rag 15/24, part of chat:** 502 from the bots ("upstream LLM error") on one shared free-tier
  quota. The live release could not pace. `min_interval_s` is now allowed by the prod target
  policy (a bounded pause, 0–60 s; it cannot carry a URL or a credential). The RAG connector
  paces like the chat connector, and `releases/release.yaml` uses 4.5 s (rag) / 8 s
  (conversations). Pacing happens before a request's clock starts.
- **ml latency p95 987 ms > 500 ms** (68 ms locally): each 1,000-row batch opened a new TCP+TLS
  connection from Singapore (Render) to Sydney (EC2). The connector now keeps one connection
  per target. Every batch is still timed end to end, and the threshold is unchanged. If p95
  still exceeds 500 ms after this, the cause is distance, and the answer is co-locating the
  evaluator with the targets, not moving the gate.
