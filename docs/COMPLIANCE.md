# Compliance matrix (Part 6)

> **Superseded for checking by `conformance/rulebook.yaml`** (R00–R103, same ids for R01–R74).
> This matrix is the Part 6 snapshot with its audit notes. The current, machine-checked status
> of every requirement is `conformance check` and the Conformance page (`/conformance`).
> Since this snapshot, R30/R50/R60 are deployed (see README "Deployment endpoints").

One row per requirement in the StatusNeo brief. **Nothing is ✅ on Claude's word alone**:
every ✅ cites a file:line, a passing test, a run id in `docs/examples/`, or a live URL.
Status: ✅ done · 🟡 partial · ❌ missing.

Evidence and status from an **independent audit** (a fresh agent that had not seen the build
work; Part 6 step 2) on commits 5155ffd/a2dbf5e, written in as reported. Notes after "Code fix
after the audit" are later facts. Machine checks: [verify_core](verification/core-local.txt),
[verify_options](verification/options-local.txt).

**Scorecard now: ✅ 62 · 🟡 9 · ❌ 3** (counted from the rows; R59–R74 added in Part 6). At the independent audit: ✅ 42 · 🟡 13 · ❌ 3 (the audit's own summary line said 40/15/3; its 🟡 list has 13).


### CORE — frozen test sets

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R01 | Test sets are locked once published, with a checksum | evalcore/testsets.py:52-67, :198 (chmod read-only) | `test_review_records_reviewer_then_publish_is_read_only`, `test_tampered_file_is_detected_on_load`; all 9 published sets verify; files are -r--r--r--; [verify_core](verification/core-local.txt) R01 | ✅ | checksum excludes reviewer fields (documented) |
| R02 | Any edit to a published set creates a new version | testsets.py:203 `fork`, :185 | `test_edit_after_publish_creates_v2_and_v1_is_unchanged`; rag/real_policies v2 parent_version=1; [verify_core](verification/core-local.txt) R02 | ✅ |  |
| R03 | LLM-generated cases start unreviewed; publishing is refused until a person reviews every one | models.py:27, testsets.py:177-182 | `test_publish_refused_when_unreviewed`, `test_editing_a_reviewed_case_in_a_fork_requires_re_review`, `test_publish_refuses_unreviewed_with_exit_2`; [verify_core](verification/core-local.txt) R03 | 🟡 | gate works; but rag/real_policies@v2 has 4 LLM-written cases (r09, r16, r21, r23) reviewed by `auto-check (delegated by sanidhyavats)`, not by a person (disclosed TECHNICAL.md) |
| R04 | Run a test set against a target and store every result | runner.py:168-208, :221 `save` | `test_persist_all_results_with_raw`; DB run 657f3ec24bb5 has every result with raw_json | ✅ |  |

### CORE — honest verdicts

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R05 | Every check returns pass / fail / not applicable / error, with a reason and an evidence pointer | models.py:10, :76-78 | `test_only_four_states`, `test_reason_and_evidence_must_be_non_empty`; evidence like `run/543bc7e91bd8/case/q24` | ✅ |  |
| R06 | A check that can't apply says N/A with the reason, never 0 | models.py:84-86; decide.py:140 | `test_na_with_numeric_value_is_rejected`, `test_unanswerable_is_na_for_retrieval_metrics_never_zero`, `test_no_sensitive_attribute_is_na_never_zero`; run 679e83a66ee5; [verify_core](verification/core-local.txt) R06 | ✅ |  |
| R07 | A crashing check is an error, and an error counts as a fail | runner.py:76-84; decide.py:150-151, :235 | `test_crashing_check_is_error_and_not_certified`, `test_error_counts_as_fail_even_with_zero_bar`; [verify_core](verification/core-local.txt) R07 (ECHO_CRASH_CHECK=1 → error → exit 1) | ✅ |  |
| R08 | Latency is reported as p50/p95, never as an average | stats.py:13; runner.py:95-114; web/templates/run.html:19-22 | `test_p50_p95_hand_checked`, `test_core_never_averages_latency`; [verify_core](verification/core-local.txt) R08 grep | ✅ |  |

### CORE — decide and report

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R09 | Thresholds per check live in config | configs/thresholds/*.yaml; decide.py:43-80 | `test_load_thresholds_validates`, `test_dishonest_or_malformed_thresholds_rejected` | ✅ |  |
| R10 | Certified / not-certified verdict, also as CLI exit code 0/1 | cli.py:54; decide.py:233-245 | tests/test_cli_run.py; [verify_core](verification/core-local.txt) R10 (echo 0/1, ml gbm 0 / logreg 1) | ✅ |  |
| R11 | A reviewer finds the failing case and its cause in two clicks | api.py:156-171; web/templates | `test_failing_case_reachable_in_exactly_two_links`; [verify_core](verification/core-local.txt) R11 (two link follows to a reason) | ✅ | local only until deployed |

### CORE — what the system demonstrates

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R12 | Clean split between core and option connector/checks; a new app = connector + checks, no core change | registry.py; pyproject.toml entry points | `git diff --stat 5dee6c2 bfce08a -- evalcore/` empty; tests/test_architecture.py; [verify_core](verification/core-local.txt) R12 per plugin | ✅ | later core changes are features: release (7117e83, 599845c, a3aa54b), shared LLM config (5155ffd), record_used (0539f89) |
| R13 | Reproducibility: same test set + same target → same results | runner.py:27-33, :147-160 | `test_rerun_is_deterministic`; gbm/gbm_rerun, rag after-review baseline/rerun, real v2: 0 diffs; [verify_core](verification/core-local.txt) R13 | ✅ | rag reruns match via the LLM response cache (disclosed) |
| R14 | Uncertainty stated: intervals, and low-confidence flags instead of guesses | stats.py:24-47; decide.py:108, :157 | `test_low_confidence_small_n_or_straddle`, `test_bootstrap_is_seeded_and_brackets_point`; [verify_core](verification/core-local.txt) R14 | ✅ |  |

### OPTION A — RAG

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R15 | RAG bot over ~40 policy docs returning answer + retrieved chunks | apps/rag_bot; schemas.py:18-44 | chunks.jsonl 40 doc_ids; run 657f3ec24bb5 raw has answer + retrieved | ✅ | retrieved items carry dense_score/fused_score, not `score` |
| R16 | Context precision@k, context recall, MRR | plugins/rag/checks.py:86, :98, :110, :226-238 | `test_case_retrieval_metrics_hand_computed`; [verify_options](verification/options-local.txt) | ✅ |  |
| R17 | Refusal on questions the documents can't answer | rag/checks.py:158, :294 | `test_refusal_correct_distinguishes_missed_and_over_refusal`; run 657f3ec24bb5 refusal_accuracy 1.0 | ✅ |  |
| R18 | ≥ 30 questions, ≥ 8 unanswerable | testsets/rag/policies/v1.json (36, 10 unanswerable); real_policies (30, 8) | `test_repo_rag_testsets_are_valid_and_composed_as_briefed`; [verify_options](verification/options-local.txt) | ✅ |  |
| R19 | Failure reasons in document terms (like the brief's "Q17…" example) | rag/checks.py reasons | `test_miss_is_a_real_zero_and_reason_names_documents`; run 543bc7e91bd8 q24 | ✅ |  |

### OPTION B — Chatbot

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R20 | Scoped assistant with a written scope list behind an OpenAI-compatible chat endpoint | apps/chat_bot/SCOPE.md; app.py:137 | `test_official_client_streaming_reassembles_the_text`, `test_raw_sse_format_ends_with_done` | ✅ | SCOPE.md header still says "draft for human review" |
| R21 | Connector that can test any such endpoint | plugins/chat/connector.py | tests/plugins/chat/test_connector.py; run e032ba97d4f9 against Gemini directly | ✅ |  |
| R22 | Multi-turn conversations driven by a seeded simulated user | plugins/chat/simulator.py:43-104 | `test_turn_seed_is_stable_and_distinct`, `test_two_runs_identical` | ✅ | Gemini rejects seed: it is in the cache key only |
| R23 | Goal completion, over-refusal, under-refusal, time to first token | plugins/chat/checks.py:79-258 | tests/plugins/chat/test_checks.py; run e80a3cd3a4f9 | ✅ | no chat run certifies (over_refusal_rate 0.133) |
| R24 | ≥ 20 conversations; two runs of the same set give the same verdicts | testsets/chat/banking/v1.json (24) | `test_two_in_process_runs_give_identical_verdicts`, `test_recorded_northwind_runs_have_identical_content_verdicts` | 🟡 | content verdicts identical; 3 timing verdicts differ cold vs warm cache, so the decision reason changes |

### OPTION C — ML

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R25 | Two classifiers on a public tabular dataset behind a prediction endpoint | apps/ml_target; config.yaml:16-17 | tests/apps/ml_target/test_app.py, `test_sensitive_attributes_are_not_features` | ✅ |  |
| R26 | AUC, F1, accuracy with 95% bootstrap intervals | ml/checks.py:73-98 | run 7162b2502117 AUC 0.926 [0.921, 0.930]; `test_performance_checks_match_metrics_and_bootstrap_is_seeded` | ✅ |  |
| R27 | Calibration | ml/checks.py:103 | `test_ece_two_equal_frequency_bins`; run 7162b2502117 ECE 0.0134, Brier 0.0888 | ✅ |  |
| R28 | Fairness by declared sensitive attribute (selection-rate ratio, equal-opportunity gap); none declared → N/A | ml/checks.py:156, :177 | `test_equal_opportunity_gap_hand_computed`; run 924ba7827ca1; NA run 679e83a66ee5 | ✅ |  |
| R29 | Drift (PSI) | ml/checks.py:222, :235 | `test_psi_*`; run 7162b2502117 max_psi 0.004, slices flagged | ✅ |  |

### DELIVERABLE 1 — deployed prototype

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R30 | End-to-end system running on the internet, not only locally | render.yaml, deploy/ | [Production workflow](https://github.com/Sanidhya14321/pluggable-evaluation-service/actions/runs/46336490243), [certified Echo control](https://evalcore-web.vercel.app/runs/4a08fee9a10a), [failed Echo control](https://evalcore-web.vercel.app/runs/b9c8fd7620e9) | ✅ | Confirmed GitHub sign-in, the Neon-backed reports, the two-click run-to-case view, and a playground reply with its trace on Vercel. |
| R31 | At least one LLM used for options A and B | rag_bot, chat_bot, chat judge/sim | run 657f3ec24bb5 raw response.model = gemini-3.5-flash-lite; chat reasons name the judge model | ✅ | README mentioned Groq gpt-oss; committed runs use Gemini |
| R32 | Scores computed in code where possible; any LLM judge has a pinned model version named in the report | rag/ml scored in code; chat judge only for hedged turns | test_refusal.py | 🟡 | judge model only in reason text; run.llm_model NULL on chat runs. Code fix after the audit: evalcore.llm.record_used (0539f89); recorded runs still predate it, rerun pending. Model id is an alias, not a dated snapshot |

### DELIVERABLE 2 — technical documentation

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R33 | Problem framing and assumptions | docs/TECHNICAL.md:3 Problem framing; :39 Assumptions | read: framing + assumptions sections | ✅ | fixed after the audit (e1145e4) |
| R34 | Which option(s) chosen and why | docs/TECHNICAL.md:22 Why these options; README.md:8-17 | read | ✅ | fixed after the audit (e1145e4): rationale and order |
| R35 | Data used (public or synthetic only) | README.md Data | read | ✅ |  |
| R36 | Flow: test set → connector → checks → verdict → report | ARCHITECTURE.md:39-62 | read | ✅ |  |
| R37 | Key design decisions and trade-offs | TECHNICAL.md:14-37 + per-option sections | read | ✅ |  |
| R38 | What was cut to fit 72 hours, and why | docs/TECHNICAL.md:99 What we cut, and why | read: 6 cuts, one reason each | ✅ | fixed after the audit (e1145e4) |

### DELIVERABLE 3 — architecture diagram

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R39 | Components: frontend, backend, data store, LLM, application under test | docs/ARCHITECTURE.md:3 Components | mermaid: frontend, backend (core / plugins), data store, LLM, apps under test | ✅ | fixed after the audit (e1145e4) |
| R40 | Where the core ends and the option begins | ARCHITECTURE.md:3-37 | read | ✅ |  |
| R41 | The flow of one evaluation run | docs/ARCHITECTURE.md:41 numbered run flow; :39-62 | mermaid sequenceDiagram with autonumber | ✅ |  |

### DELIVERABLE 4 — AI_LOG.md

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R42 | Tools used and for what | AI_LOG.md:3-7 | read | ✅ | minimal |
| R43 | The 5–10 prompts that mattered most | AI_LOG.md:9-11 | read | 🟡 | placeholder; prompts only paraphrased in the session log |
| R44 | Two places the AI was wrong and how it was caught | AI_LOG.md:13-15; session log | read | 🟡 | summary placeholder; concrete cases only in the session log |
| R45 | Rules files written for the AI (CLAUDE.md, agents, skills) | CLAUDE.md, .claude/agents, skills, commands | git ls-files | ✅ |  |

### DELIVERABLE 5 — research & reflection

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R46 | One recent GenAI/evaluation concept that influenced the approach | docs/REFLECTION.md | read | ❌ | placeholder |
| R47 | One thing deliberately not built, and why | TECHNICAL.md:323-327 | read | 🟡 | not in REFLECTION |
| R48 | One improvement given more time | README.md Future work | read | 🟡 | not in REFLECTION |

### SUBMISSION — README

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R49 | Which option(s) chosen | README.md:8-17 | read | ✅ |  |
| R50 | Live frontend and backend URLs | README.md and deploy/README.md | Production HTTPS endpoints | ✅ | Frontend, API and six target health routes verified |
| R51 | How to run locally | README.md:45-69 | followed in a temp dir: echo target + evalcore run work | ✅ |  |
| R52 | Example inputs/outputs including one certified and one not-certified run | docs/examples/ | certified 6e960298caae, 7162b2502117, 657f3ec24bb5; not certified 5e04924b0689, 924ba7827ca1, 543bc7e91bd8 | ✅ | rag naive 543bc7e91bd8 fails on latency only |
| R53 | Setup instructions and API dependencies | README.md:348 One LLM config, key source, downloads; .env.example | read | ✅ | fixed after the audit (e1145e4); RAG model claim made exact |
| R54 | How to run the tests | README.md:348-355; Makefile | make test / make lint green | ✅ |  |
| R55 | Future features/optimisations | README.md:383 Future work | read | ✅ | stale item removed after the audit (e1145e4) |
| R56 | Repository shared with reviewers | github.com/Sanidhya14321/pluggable-evaluation-service | gh repo view: PUBLIC | 🟡 | local main far ahead of origin/main; reviewer access not verifiable |

### DEMO READINESS

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R57 | Code is small enough to walk through and change live | evalcore 2055 LOC, plugins 2668 LOC | AST scan: every check ≤ 32 lines | ✅ |  |
| R58 | Edge cases behave sensibly when poked live | tests/test_adversarial_*.py, tests/plugins/*/test_adversarial_*.py | `test_target_down_connection_refused_is_error_and_not_certified`, `test_empty_and_duplicate_sets_cannot_be_published` | ✅ | in-process/local, not live; all 13 demo edge cases run: [edge-cases.txt](verification/edge-cases.txt), [DEMO.md](DEMO.md) |

### PART 6 — UI AND SECURITY HARDENING (added 2026-12-01; evidence from this build, not an independent audit)

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R59 | Written threat model covering the OWASP Top 10 and LLM Top 10, mapped to real controls | docs/SECURITY.md §3–§4, §7 | read; every §7 row names its test | ✅ | editions: Top 10:2025, LLM Top 10 2025 |
| R60 | The new frontend keeps two clicks to a failing case | web/components/release.tsx; app/runs/[id]/checks | e2e `release → failing check → failing case in exactly two clicks` | ✅ | Next.js, not deployed yet (R50) |
| R61 | N/A visibly not 0; CIs and low-confidence flags shown; latency p50/p95 only | web/components/honesty.tsx | honesty.test.tsx (N/A ≠ 0, CI label, "not recorded" vs gate); e2e `N/A is never shown as 0` | ✅ |  |
| R62 | The review queue works; only signed-in reviewers can review or publish | evalcore/auth.py, api.py; web/app/api/review | test_auth (viewer 403, reviewed_by from token); e2e (viewer sees no Publish, forced → 403; reviewer approves, then publishes v2) | ✅ | GitHub OAuth needs your app credentials at deploy; e2e uses the tests-only login |
| R63 | Audit trail for review, publish, fork, run, release, key creation | evalcore/db.py `AuditEvent`, auth.audit; cli.py | test_auth audit assertions; `GET /audit` (admin) | ✅ | denied attempts are recorded too |
| R64 | Scoped API keys, hashed with salt, revocable | evalcore/auth.py; `evalcore keys` | test_auth `test_api_key_lifecycle_and_revocation`, wrong-secret → 401 | ✅ |  |
| R65 | Target URLs protected against SSRF | common/ssrf.py; common/outbound.py; api.py `check_target` | test_security (127.0.0.1, 169.254.169.254, private IP, a redirect chain); test_outbound (one-label wildcards, no secrets or service key to targets); test_security_adversarial | ✅ | 3 serious gaps found by core-guardian and fixed (SECURITY.md milestone review); DNS-rebinding window noted |
| R66 | Inputs bounded (/predict ≤ 5,000 rows, ≤ 30 messages, ≤ 4,000 characters, body limits, unknown fields rejected) | common/bounds.py; app schemas; Guard body limit | chat endpoint bound tests; test_security body limit and RunRequest | ✅ | named OpenAI parameters are accepted for compatibility |
| R67 | CORS, security headers and rate limits in place | common/security.py; web/proxy.ts, next.config.ts | test_security; e2e CSP test; ZAP 0 WARN | ✅ | limits are per process (SECURITY.md §9) |
| R68 | LLM output is never rendered as HTML | web/eslint.config.mjs (HTML sinks banned); components render text | plugins.test.tsx; ZAP | ✅ |  |
| R69 | Injection tests are part of the published test sets | scripts/testsets/draft_owasp_llm.py; testsets/*/draft.json | 7 cases drafted (rag 3, chat 2, assistant 2); validators pass | 🟡 | drafted as source=llm, unreviewed: a person must review them before v2 is published; an AI marking them reviewed would break R03 |
| R70 | Scans pass: pip-audit, npm audit, bandit, gitleaks, ZAP baseline, axe, Playwright | .github/workflows/ci.yml; scripts/security/ | SECURITY.md §8 (all pass locally) | ✅ | pip-audit has 7 reviewed exceptions with an expiry; CI not yet run on GitHub |
| R71 | Lighthouse scores recorded | SECURITY.md §8 | 100/100/100 on 3 pages, mobile and desktop | ✅ |  |
| R72 | Daily LLM token budget with a clear 429 | common/llm_budget.py in every LLM client | chat `test_daily_token_budget_exhausted_is_429_without_calling_the_llm`; budget unit test | ✅ |  |
| R73 | Secrets only from env; startup fails without them; none in logs or responses | common/security.py `check_secrets`, redaction | test_security `test_startup_fails_in_prod_without_required_secrets`, `test_no_secret_values_in_logs_or_responses` | ✅ |  |
| R74 | SECURITY.md, README and COMPLIANCE.md updated | docs/SECURITY.md §7–§9; README "Security, sign-in and roles" | read | ✅ |  |
