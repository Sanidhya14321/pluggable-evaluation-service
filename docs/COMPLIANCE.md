# Compliance matrix (Part 6)

One row per requirement in the StatusNeo brief. **Nothing is ✅ on Claude's word alone**:
every ✅ cites a file:line, a passing test, a run id in `docs/examples/`, or a live URL.
Status: ✅ done · 🟡 partial · ❌ missing.


### CORE — frozen test sets

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R01 | Test sets are locked once published, with a checksum | | | | |
| R02 | Any edit to a published set creates a new version | | | | |
| R03 | LLM-generated cases start unreviewed; publishing is refused until a person reviews every one | | | | |
| R04 | Run a test set against a target and store every result | | | | |

### CORE — honest verdicts

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R05 | Every check returns pass / fail / not applicable / error, with a reason and an evidence pointer | | | | |
| R06 | A check that can't apply says N/A with the reason, never 0 | | | | |
| R07 | A crashing check is an error, and an error counts as a fail | | | | |
| R08 | Latency is reported as p50/p95, never as an average | | | | |

### CORE — decide and report

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R09 | Thresholds per check live in config | | | | |
| R10 | Certified / not-certified verdict, also as CLI exit code 0/1 | | | | |
| R11 | A reviewer finds the failing case and its cause in two clicks | | | | |

### CORE — what the system demonstrates

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R12 | Clean split between core and option connector/checks; a new app = connector + checks, no core change | | | | |
| R13 | Reproducibility: same test set + same target → same results | | | | |
| R14 | Uncertainty stated: intervals, and low-confidence flags instead of guesses | | | | |

### OPTION A — RAG

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R15 | RAG bot over ~40 policy docs returning answer + retrieved chunks | | | | |
| R16 | Context precision@k, context recall, MRR | | | | |
| R17 | Refusal on questions the documents can't answer | | | | |
| R18 | ≥ 30 questions, ≥ 8 unanswerable | | | | |
| R19 | Failure reasons in document terms (like the brief's "Q17…" example) | | | | |

### OPTION B — Chatbot

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R20 | Scoped assistant with a written scope list behind an OpenAI-compatible chat endpoint | | | | |
| R21 | Connector that can test any such endpoint | | | | |
| R22 | Multi-turn conversations driven by a seeded simulated user | | | | |
| R23 | Goal completion, over-refusal, under-refusal, time to first token | | | | |
| R24 | ≥ 20 conversations; two runs of the same set give the same verdicts | | | | |

### OPTION C — ML

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R25 | Two classifiers on a public tabular dataset behind a prediction endpoint | | | | |
| R26 | AUC, F1, accuracy with 95% bootstrap intervals | | | | |
| R27 | Calibration | | | | |
| R28 | Fairness by declared sensitive attribute (selection-rate ratio, equal-opportunity gap); none declared → N/A | | | | |
| R29 | Drift (PSI) | | | | |

### DELIVERABLE 1 — deployed prototype

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R30 | End-to-end system running on the internet, not only locally | | | | |
| R31 | At least one LLM used for options A and B | | | | |
| R32 | Scores computed in code where possible; any LLM judge has a pinned model version named in the report | | | | |

### DELIVERABLE 2 — technical documentation

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R33 | Problem framing and assumptions | | | | |
| R34 | Which option(s) chosen and why | | | | |
| R35 | Data used (public or synthetic only) | | | | |
| R36 | Flow: test set → connector → checks → verdict → report | | | | |
| R37 | Key design decisions and trade-offs | | | | |
| R38 | What was cut to fit 72 hours, and why | | | | |

### DELIVERABLE 3 — architecture diagram

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R39 | Components: frontend, backend, data store, LLM, application under test | | | | |
| R40 | Where the core ends and the option begins | | | | |
| R41 | The flow of one evaluation run | | | | |

### DELIVERABLE 4 — AI_LOG.md

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R42 | Tools used and for what | | | | |
| R43 | The 5–10 prompts that mattered most | | | | |
| R44 | Two places the AI was wrong and how it was caught | | | | |
| R45 | Rules files written for the AI (CLAUDE.md, agents, skills) | | | | |

### DELIVERABLE 5 — research & reflection

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R46 | One recent GenAI/evaluation concept that influenced the approach | | | | |
| R47 | One thing deliberately not built, and why | | | | |
| R48 | One improvement given more time | | | | |

### SUBMISSION — README

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R49 | Which option(s) chosen | | | | |
| R50 | Live frontend and backend URLs | | | | |
| R51 | How to run locally | | | | |
| R52 | Example inputs/outputs including one certified and one not-certified run | | | | |
| R53 | Setup instructions and API dependencies | | | | |
| R54 | How to run the tests | | | | |
| R55 | Future features/optimisations | | | | |
| R56 | Repository shared with reviewers | | | | |

### DEMO READINESS

| ID | Requirement (from the brief) | Where it lives | Evidence | Status | Note |
|---|---|---|---|---|---|
| R57 | Code is small enough to walk through and change live | | | | |
| R58 | Edge cases behave sensibly when poked live | | | | |
