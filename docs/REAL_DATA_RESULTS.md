# Real data results (conformance plan, step 3)

**Status: proposal, nothing deployed changed.** The plan says to write down what changes when
components move to real data, and to show it before changing anything. This is that write-up.
It contains no new runs. Every number below is from a stored run that already existed.

## What is real today

| Component | User inputs | Knowledge / labels | Certification set | Verdict on record |
|---|---|---|---|---|
| RAG (Option A) | LLM-drafted questions, human-reviewed | Northwind corpus (fictional, provided with the brief) | `rag/policies@v1` | certified locally (baseline, run `657f3ec24bb5`) |
| RAG, real corpus | LLM-drafted, human-reviewed (4 by a delegated script) | GitLab Handbook + GitHub site-policy | `rag/real_policies@v2` (local only) | certified locally (baseline, 2026-11-29 20:17) |
| Chat (Option B) | **real**: 24 verbatim BANKING77/CLINC150 openings | Northwind Bank FAQ (fictional by necessity) | `chat/banking@v1` | not certified (over-refusal 0.133 > 0.10), an honest result |
| ML (Option C) | **real**: official `adult.test`, sha256-pinned | real UCI Adult labels | `ml/adult_test@v1` | gbm certified, logreg not (accuracy, equal-opportunity gap) |
| Assistant | LLM-drafted journeys, human-reviewed | Northwind corpus + Northwind Bank + real Adult model | `assistant/journeys@v1` | trace checks certified; full chat set not certified |

## What the plan asked, and what blocks it

1. **"Make GitLab Handbook + GitHub site-policy the primary deployed corpus." Not possible
   legally.** The GitLab Handbook is "© 2026 GitLab All Rights Reserved". The repo LICENSE grants
   MIT only for "the GitLab Software" (checked 2026-11-30 at the pinned commit and on `main`). A
   deployed RAG bot returns chunk text in every answer, so deploying the corpus would republish it.
   - **Proposed instead:** a GitHub-only real corpus (15 docs, CC0-1.0, about 30k words), with its
     own certification set `rag/github_policies`: 30 cases, 8 unanswerable.
     - 5 cases carry their human review from `rag/real_policies@v2`, unchanged.
     - 3 carried cases (r09, r16, r21) go back to review: their earlier review was by a delegated
       script, not a person.
     - 14 new answerable cases quote their gold chunk verbatim, checked by the drafter.
     - 8 new unanswerable cases are about GitHub. Their absent terms were verified against every
       GitHub chunk, and one candidate ("bug bounty") was rejected because the corpus contains it.
   - **Blocked on: a person reviewing 25 cases** (`/testsets/rag/github_policies/review` or
     `evalcore testset review`). An AI marking them reviewed would break the review gate (R03).

2. **Then, before any run counts:**
   - a `github` corpus profile in `apps/rag_bot/config.yaml`;
   - a retrieval-gate threshold tuned on a *dev* question set for that corpus, never on the test
     set (the gate is per corpus, see the config comments);
   - a deploy, then a run.
   - **Expected risk:** at 15 dense legal documents, unanswerable questions about GitHub sit close
     to real sections. The real-corpus gate already had to be re-tuned once for this reason.
     If the baseline fails, the plan is:
     1. fix the retriever honestly;
     2. if it still fails, keep the failure as evidence, with echo and ML as the certified
        examples (README).

3. **Assistant journeys over the real corpus:** blocked on step 2, because they must ask about a
   corpus the deployed bot serves.

4. **Archiving the Northwind RAG set** (`rag/policies` marked "archived" in the UI): deferred until
   `rag/github_policies` is published and has a run. Archiving first would leave Option A with no
   current certification set. It is the brief's own provided data, labelled fictional.

## Other findings from the audit

- **Chat is already real where it can be:** all 24 openings are verbatim dataset utterances, each
  with a source id. The FAQ answers stay fictional and are now labelled "fictional bank, real
  customer questions" in the playground and README.
- **The ML data is the official file:** `adult.test` sha256 matches the pin, and the test set
  references `test.parquet` (16,281 rows) by sha256.
- **The deployed gbm differs from the locally certified artefact** (`0f096fea…` served vs
  `gbm@f74014ce7c6a` in local runs). Live release runs are keyed by git sha. Rule R90 checks,
  against Neon, that the served build is the one that certified.

## Decisions needed from you

1. Approve the GitHub-only real corpus as Option A's real certification set (instead of
   GitLab + GitHub).
2. Review the 25 unreviewed cases in `rag/github_policies`.
3. After 1 and 2: deploy the `github` corpus, run it, and record the result here, certified or
   not.
