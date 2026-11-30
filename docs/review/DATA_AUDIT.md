# Data audit (conformance plan, step 3)

Every dataset, fixture, seed, hard-coded value and example that the **deployed** application
shows or uses at runtime, labelled:

- **real**: a public dataset or a stored run on one;
- **fictional-by-necessity**: real content can't be used legally or safely, so it is fictional
  and labelled as fictional in the UI and README;
- **mock-to-remove**: shown to a user but not from a real run on real data.

Test fixtures under `tests/`, `web/tests/` and `web/e2e/` are not mock data (they prove checks
correct) and aren't listed. Audited 2026-11-30 on branch `worktree-conformance-rulebook`.
Rules R87, R88 and R91 in `conformance/rulebook.yaml` re-check this mechanically.

## Inventory

| # | Item | Where | Used / shown by | Label | Status | Evidence |
|---|---|---|---|---|---|---|
| 1 | Northwind policy corpus, 40 docs | `data/policies/` | rag_bot (deployed corpus `synthetic`), assistant policy tool | fictional-by-necessity (provided with the brief) | labelled (README Data, playground note) | `rag /health` → `"loaded":["synthetic"]` |
| 2 | GitHub site-policy corpus, 15 docs | `data/real/policies/GH-*.md`, pinned commit `b9578b5` | robustness runs; proposed real certification set | real (CC0-1.0) | in use locally; deploy proposed | `data/real/manifest.json` |
| 3 | GitLab Handbook, 45 docs | `.cache` only, pinned commit `3f48981` | local robustness runs only | real, **All Rights Reserved** | never committed, never deployed | site footer "© 2026 GitLab All Rights Reserved"; repo LICENSE covers "the GitLab Software" only (checked 2026-11-30) |
| 4 | UCI Adult (train/valid, official `adult.test`) | `.cache/raw/`, `.cache/ml/*.parquet` (sha256-pinned) | ml_target models; `ml/adult_test*` sets | real (CC BY 4.0) | in use | `fetch_adult.py --check` → ok ×3; test set pins `test.parquet` sha256 `0d51bb35…` (16,281 rows) |
| 5 | BANKING77 / CLINC150 utterances | `data/banking/seed_utterances.jsonl` (63 rows) | chat/banking openings, scope gate | real (CC BY 4.0 / CC BY 3.0) | in use | all 24 openings verbatim, source id = `opening_seed` (`python -m conformance.tools.chat_openings_real`) |
| 6 | Northwind Bank FAQ answers (fees, limits, card rules) | `apps/chat_bot/chat_bot/prompt.py` | chat_bot replies; assistant `bank_faq` tool | fictional-by-necessity (a real bank's fee table isn't ours to publish) | labelled: playground "fictional bank, real customer questions", README Option B | system prompt states "Northwind Bank is fictional" |
| 7 | Chat goals and personas | `testsets/chat/banking/v1.json` | simulated user | LLM-drafted, human-reviewed scenario text around real openings | in use | `reviewed_by` on every case |
| 8 | Assistant journeys (20) | `testsets/chat/assistant_journeys`, `testsets/assistant/journeys` | assistant evaluation | fictional-by-necessity (they ask about the Northwind corpus and bank) | in use; re-draft over the real corpus blocked on item 2 being deployed | REAL_DATA_RESULTS.md |
| 9 | RAG test sets | `rag/policies` (Northwind, certification set today), `rag/real_policies` (GitLab+GitHub, local only), `rag/github_policies` (draft, CC0 only) | rag runs | as their corpus | `github_policies` awaits review of 25 cases | `testsets/rag/github_policies/draft.json` |
| 10 | Echo target | `apps/echo_target` | echo plugin, pluggability control | real (toy service, real runs) | in use, labelled "toy target" | — |
| 11 | Frontend numbers (dashboard, runs, releases, conformance) | `web/app/**` | every page | real: every value comes from the API (stored runs) | in use; empty states when there is no run | R87/R88 absent-rules pass: no hard-coded metrics, no lorem/sample/mock markers |
| 12 | Legacy Jinja report | `web/templates/` via `/ui/*` | evalcore API | real (stored runs) | in use | — |
| 13 | E2E seed | `scripts/e2e/seed.py` | CI e2e + ZAP stacks only (never production) | real runs on the echo targets, plus a real conformance check of 5 rules | not deployed | `.github/workflows/ci.yml` |
| 14 | Example runs | `docs/examples/**` | README | real recorded runs | in use | run ids in README |
| 15 | Model cards / thresholds | `configs/thresholds/*.yaml` | decide | configuration, frozen before evaluation | in use | git history |

## Findings

- **No mock-to-remove item was found.** The frontend renders only API data and shows empty
  states. No seed script writes to a deployed database.
- **GitLab text must never be deployed.** It is All Rights Reserved. Making "GitLab Handbook +
  GitHub site-policy" the deployed primary corpus, as the plan proposed, would mean republishing
  it. The real certification set is therefore GitHub-only (item 9).
- **The deployed ML model is not the artefact behind the local certified runs.** Local runs used
  `gbm@f74014ce7c6a`, while live `/health` serves gbm `0f096fea…` (git `f598408`). Live release
  runs record the git sha as their target version, so rule R90 decides this against Neon; the
  local DB can't.
