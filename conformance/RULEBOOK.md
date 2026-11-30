# Rulebook (generated from conformance/rulebook.yaml — do not edit by hand)

| id | area | requirement | sev | check types |
|---|---|---|---|---|
| R00 | meta | The rulebook covers every requirement in the brief PDF | must | manual |
| R01 | core.testsets | Test sets are locked once published, with a checksum | must | test×2, testset, db |
| R02 | core.testsets | Any edit to a published set creates a new version; the old version is unchanged | must | test, cli |
| R03 | core.testsets | LLM-generated cases start unreviewed; publishing is refused until a person reviews every one | must | test×3, testset |
| R04 | core.testsets | Run a test set against a target and store every result | must | test, db |
| R05 | core.verdicts | Every check returns pass / fail / N/A / error, with a reason and an evidence pointer | must | test×2, db |
| R06 | core.verdicts | A check that can't apply says N/A with the reason, never 0 | must | test, db, absent |
| R07 | core.verdicts | A crashing check is an error, and an error counts as a fail | must | test×2, cli |
| R08 | core.verdicts | Latency is reported as p50/p95, never as an average | must | test×2, absent, http |
| R09 | core.decide | Thresholds per check live in config, not code | must | test×2, file |
| R10 | core.decide | Certified / not-certified verdict, also as CLI exit code 0 / 1 | must | test, cli×2 |
| R11 | core.report | A reviewer finds the failing case and its cause in two clicks | must | test, e2e |
| R12 | core.pluggability | Clean core/plugin split; a new app = connector + checks, no core change | must | arch×2, test |
| R13 | core.reproducibility | Reproducibility: same test set + same target → same results, per component | must | test, run |
| R14 | core.uncertainty | Uncertainty stated: intervals, and low-confidence flags instead of guesses | must | test×2, db, file |
| R15 | option.rag | RAG bot over ~40 policy docs returns an answer plus retrieved chunks {doc_id, chunk_id, text, score} | must | test, run |
| R16 | option.rag | Context precision@k, context recall and MRR are computed | must | test, run |
| R17 | option.rag | Refusal on questions the documents can't answer | must | test, run |
| R18 | option.rag | Every RAG certification set (the release's and the real-data one) has ≥ 30 questions and ≥ 8 unanswerable | must | test, testset×2 |
| R19 | option.rag | Failure reasons name documents (e.g. 'retrieved 3 chunks from travel policy, none from expense policy') | must | test, run |
| R75 | option.rag | Unanswerable cases make recall and MRR N/A, never 0 | must | test, run |
| R76 | option.rag | The real-world RAG corpus is pinned (commit SHAs, hashes), its licences are recorded, and only sources whose licence permits public serving are deployed | must | file×2, cli, http |
| R20 | option.chat | Scoped assistant with a written scope list behind an OpenAI-compatible chat endpoint (streaming) | must | file, test×2 |
| R21 | option.chat | The connector can test any OpenAI-compatible endpoint | must | test, absent, run |
| R22 | option.chat | Multi-turn conversations driven by a seeded simulated user (scripted turns + seeded LLM) | must | test×2 |
| R23 | option.chat | Goal completion, over-refusal, under-refusal and time to first token (p50/p95) | must | test, run |
| R24 | option.chat | ≥ 20 conversations, and two runs of the same set give identical verdicts | must | testset, test, run |
| R77 | option.chat | Every conversation opens with a real dataset utterance (BANKING77 / CLINC150) with its source id recorded; the FAQ answers are labelled fictional | must | testset, cli, http |
| R25 | option.ml | Two classifiers (gbm, logreg) on a public tabular dataset (UCI Adult) behind a prediction endpoint; sensitive attributes are never features | must | test, http |
| R26 | option.ml | AUC, F1 and accuracy with 95% bootstrap intervals | must | test, run |
| R27 | option.ml | Calibration: ECE and Brier | must | test, run |
| R28 | option.ml | Fairness by declared sensitive attribute: selection-rate ratio (reported) and equal-opportunity gap (gated); none declared → N/A | must | test×2, run |
| R29 | option.ml | Drift (PSI): main evaluation gated, slices reported | must | test, run |
| R78 | option.ml | Thresholds are chosen on validation; the official adult.test is held out for evaluation only and its hash matches the pinned snapshot | must | cli, test, testset |
| R79 | option.ml | The numbers decide: gbm certifies and logreg does not, with thresholds unchanged since before adult.test was evaluated | must | run×2, cli |
| R80 | option.assistant | The assistant is a thin orchestrator over the three services: public endpoints only, no copied logic | must | absent, test |
| R81 | option.assistant | The assistant is evaluated by the unchanged chat plugin plus trace checks (routing, context carry-over, citations kept, sensitive-attribute guard) | must | test, run |
| R82 | core.release | Release certification: certified only if every required component certifies; a component that can't run is an error | must | test×2, http |
| R30 | deliverable.prototype | End-to-end system running on the internet, not only locally | must | http×7 |
| R31 | deliverable.prototype | At least one LLM is used for options A and B | must | run×2 |
| R32 | deliverable.prototype | Scores are computed in code where possible; any LLM judge has a pinned model version named in the report | must | run×2, file, manual |
| R33 | deliverable.docs | Problem framing and assumptions | must | file×2 |
| R34 | deliverable.docs | Which option(s) were chosen and why | must | file |
| R35 | deliverable.docs | Data used (public or synthetic only), with licences | must | file |
| R36 | deliverable.docs | The flow test set → connector → checks → verdict → report is documented | must | file |
| R37 | deliverable.docs | Key design decisions and trade-offs | must | file×2 |
| R38 | deliverable.docs | What was cut to fit 72 hours, and why | must | file |
| R39 | deliverable.diagram | Diagram shows frontend, backend, data store, LLM and application under test | must | file×2 |
| R40 | deliverable.diagram | Diagram shows where the core ends and the option begins | must | file |
| R41 | deliverable.diagram | Diagram shows the flow of one evaluation run | must | file |
| R42 | deliverable.ai_log | AI_LOG lists the tools used and what for | must | file |
| R43 | deliverable.ai_log | AI_LOG quotes the 5–10 prompts that mattered most | must | file, absent |
| R44 | deliverable.ai_log | AI_LOG gives two places the AI was wrong and how each was caught | must | file, absent |
| R45 | deliverable.ai_log | Rules files written for the AI are in the repo (CLAUDE.md, agents, skills) | must | file, cli |
| R46 | deliverable.reflection | One recent GenAI / evaluation concept that influenced the approach | must | file |
| R47 | deliverable.reflection | One thing deliberately not built, and why | must | file |
| R48 | deliverable.reflection | One improvement given more time | must | file |
| R49 | submission.readme | README states which option(s) were chosen | must | file |
| R50 | submission.readme | README gives live frontend and backend URLs, and they respond | must | file, http×2 |
| R51 | submission.readme | README explains how to run locally | must | file, cli |
| R52 | submission.readme | Example inputs/outputs including one certified and one not-certified run | must | file×2, run |
| R53 | submission.readme | Setup instructions and API dependencies; .env.example is current | must | file×2, cli |
| R54 | submission.readme | README explains how to run the tests, and they pass | must | file, cli×2 |
| R55 | submission.readme | README lists future features / optimisations | should | file |
| R56 | submission.repo | The repository is shared with the reviewers and origin/main contains the submitted work | must | cli×2, manual |
| R57 | demo | Code is small enough to walk through and change live (one check ≈ one function ≤ ~30 lines) | should | cli |
| R58 | demo | Edge cases behave sensibly when poked live (target down, empty set, NaN, zero positives, rerun) | must | test×3, file, manual |
| R59 | security | Written threat model covering OWASP Top 10 and LLM Top 10, mapped to real controls | must | file |
| R60 | core.report | The new frontend keeps two clicks to a failing case | must | e2e |
| R61 | core.report | N/A is visibly not 0; CIs and low-confidence flags are shown; latency is p50/p95 only | must | test, e2e |
| R62 | security | The review queue works; only signed-in reviewers can review or publish | must | test, e2e, http |
| R63 | security | Audit trail for review, publish, fork, run, release and key creation (denied attempts too) | must | test, db |
| R64 | security | Scoped API keys, hashed with salt, revocable | must | test |
| R65 | security | Target URLs are protected against SSRF | must | test |
| R66 | security | Inputs bounded (rows, messages, characters, body size, unknown fields rejected) | must | test×2 |
| R67 | security | CORS, security headers and rate limits in place | must | test, http, e2e |
| R68 | security | LLM output is never rendered as HTML | must | absent×2, test |
| R69 | security | Prompt-injection tests are part of the published test sets (direct, indirect and system-prompt extraction) | should | testset×3 |
| R70 | security | Scans pass: pip-audit, npm audit, bandit, gitleaks, ZAP baseline, axe, Playwright | must | cli×4, e2e |
| R71 | security | Lighthouse scores recorded | should | file |
| R72 | security | Daily LLM token budget with a clear 429 | must | test |
| R73 | security | Secrets only from env; startup fails without them; none in logs or responses | must | test×2, cli |
| R74 | deliverable.docs | SECURITY.md, README and COMPLIANCE.md are updated (COMPLIANCE points to the machine-checked rulebook) | should | file×3 |
| R83 | core.reproducibility | Every run stores dataset hash, target version, config hash, seed and (when the evaluator used an LLM) the LLM model id | must | db×2 |
| R84 | core.reproducibility | LLM calls are pinned: model id from config, temperature 0, seed if supported, disk cache keyed on (model, messages) | must | test, absent |
| R85 | core.report | Low-confidence flags are set when n < 30 or the CI straddles the threshold, and are visible in the report | must | test×2 |
| R86 | core.pluggability | A toy plugin (echo) proves pluggability end to end with zero core edits | should | file, cli |
| R87 | project.data | No mock or placeholder markers in code a deployed user can see (outside tests/ and docs/) | must | absent |
| R88 | project.data | No hard-coded metric values in the frontend; every number on screen comes from a stored run (empty state otherwise) | must | absent×2 |
| R89 | project.data | Fictional-by-necessity content is labelled as fictional in the UI and README, and the data audit records every item | must | file×3, http |
| R91 | project.data | The data audit lists every dataset, fixture, seed and hard-coded value the deployed app shows or uses, labelled real / fictional-by-necessity / mock-to-remove, with no mock left unresolved | must | file, absent |
| R90 | option.ml | The deployed ML model is the build that certified (served artefact = certified run's target version) | must | cli |
| R92 | option.rag | A real-data RAG certification set is published: ≥ 30 cases, ≥ 8 unanswerable, every case reviewed by a person, built only from a corpus we may serve | must | testset, absent |
| R95 | project.history | Test-suite history is stored per test (status, duration, git sha, CI run) with pass rate and flaky tests visible; ingest is idempotent | must | test, http×2, file×2 |
| R94 | project.history | Evaluation history is stored and visible: per component verdict and metrics with CIs over time, inputs per run, drift and verdict flips with their cause; same-input flips raised as reproducibility failures | must | test, http×2, file |
| R93 | core.reproducibility | A certified run's latency gate is measured on live LLM calls, not on cached answers | must | cli |
| R98 | project.hero | Every page is accessible (axe clean, light and dark) and has no horizontal scroll at 375 px | must | e2e×2 |
| R97 | project.hero | /about explains architecture, options A/B/C, stack (with reasons tied to the brief or constraints), decisions and conformance | must | e2e, http×5 |
| R96 | project.hero | The landing page at / explains the system and shows live status (release verdict, components certified, last run, conformance score) whose numbers match the API | must | e2e×2, http×3 |
| R103 | deliverable.docs | make test, make lint and make run-<plugin> exist for every plugin (CLAUDE.md working convention) | should | cli |
| R102 | option.ml | Equal-opportunity gap and main PSI gate; selection-rate ratio and PSI slices are reported, not gated | must | file×4, run |
| R101 | core.uncertainty | Bootstrap CIs use n = 1000 resamples, seeded | must | file, test |
| R100 | core.verdicts | Evidence is a pointer like run/42/case/q17; structured data rides only on pass/fail and stays within 64 KB | must | db×2, test×2 |
| R99 | core.verdicts | Checks do not swallow exceptions (the runner alone turns a crash into error) | must | absent |

104 rules · severity {'must': 97, 'should': 7} · checks {'manual': 4, 'test': 69, 'testset': 11, 'db': 10, 'cli': 25, 'absent': 15, 'http': 29, 'file': 53, 'e2e': 11, 'arch': 2, 'run': 22}
