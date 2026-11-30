# End-to-end audit by a first-time reviewer

## 1. Header

| | |
|---|---|
| Date | 2026-11-30 |
| Commit live | `f59840873c1d` (every `/health` reports this `git_sha`) |
| Frontend | https://evalcore-web.vercel.app |
| API | https://evalcore-api.onrender.com |
| Targets | https://{rag,chat,ml,assistant,echo-ok,echo-fail}.13.237.66.170.sslip.io/health |
| Method | I read `docs/COMPLIANCE.md` (R01–R74, 74 rows) and the README first. Then I tested the live URLs from the README with Playwright scripts and curl, as an anonymous visitor with no GitHub session. I read repo code and tests only to tell "works locally only" apart from "missing". I did not run anything locally and I changed no code. |
| Browser | Playwright 1.65.1, Chromium 159.0.8154.6 (build 1255), headless, 1366×900 |
| Credentials | None. The README and deploy docs name no demo accounts or demo roles. The only way to sign in is GitHub OAuth, and roles are assigned by GitHub login lists in Render env vars (`EVAL_ADMINS`, `EVAL_REVIEWERS`). I did not create an account and did not use a personal one. |

**Main finding.** All 8 services are up and respond fast. I saw no cold start: the Render API answered `/health` in 0.72 s on the first request. However, a reviewer without a GitHub account on the allow-list cannot see any evaluation data on the live site:

- The live API runs with `EVAL_PUBLIC_READ=0` (`render.yaml:17-18`), so every read endpoint returns 401.
- Every frontend page except `/playground` redirects to a bare GitHub sign-in page.
- The playground accepts a message, then shows "sign in to use the playground" with a Retry button that cannot help. (Corrected: an earlier draft said Send redirects to GitHub; the script had clicked the header's Sign in button.)

So journeys J2–J7 are **blocked**. J1 and J8 are **broken** for an anonymous reviewer, and J9 is **partial**. A random GitHub user would sign in as `viewer` (`evalcore/auth.py:70`). That might unlock the read-only journeys, but I did not test it, and nothing tells the reviewer to do it.

## 2. Journeys

### J1: Land on the frontend and understand the system within 30 seconds

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | GET `https://evalcore-web.vercel.app/` | 307 → `/api/auth/signin?callbackUrl=%2F`. The page title is "Sign In" and the body is one button, "Sign in with GitHub". | 2.35 | Screenshot `home.png`: an unstyled grey button in the top-left corner on a blank white page. |
| 2 | Read the console | CSP blocks Auth.js's inline `<style>` (`style-src 'self' 'nonce-…'`) and the GitHub logo from `authjs.dev` (`img-src`). | – | This is why the sign-in page has no styling and shows a broken image icon. |
| 3 | Look for any explanation of what evalcore is | None. The page has no product name, no description, no "what is this" text and no link to the README. | – | |
| 4 | Open `/playground`, the only page that does not redirect | The nav shows "evalcore · Dashboard · Releases · Runs · Test sets · Playground · Sign in". The only explanation is the subtitle "Company policies, bank account and card questions, income-band estimates". | 2.04 | The nav finally appears here. Every nav link except Playground leads back to the bare sign-in page. |

**Verdict: broken.** Within 30 seconds the reviewer learns nothing about the system, only that it needs GitHub. The first impression is a page that looks broken: unstyled, with a broken image.

Issues:
- No public landing page, About text or explanation.
- The sign-in page is mangled by the app's own CSP.
- The README's "Reviewer frontend" link leads straight to that page.

### J2: Latest release → certified components → failing case in two clicks

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | GET `/releases` in the browser | Redirects to the sign-in page (`callbackUrl=%2Freleases`) | 1.64 | |
| 2 | GET API `/releases` directly | `401 {"detail":"authentication required"}` | 0.19 | |
| 3 | GET API `/ui/releases` (server-rendered HTML fallback) | 401 | <1 | |

**Verdict: blocked** (no credentials). The two-click path exists in code: `web/components/release.tsx`, the e2e test "release → failing check → failing case in exactly two clicks", and `tests/…test_failing_case_reachable_in_exactly_two_links`. I could not observe it live, and I could not see whether the production database holds any release at all.

### J3: RAG retrieval case, gold vs retrieved chunks, unanswerable case shows N/A

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | GET `/runs` | Redirects to sign-in | 1.47 | |
| 2 | GET API `/runs` | 401 | 0.26 | |
| 3 | GET RAG target `/health` | 200 `{"ok":true,"default_corpus":"synthetic","chunks":135,"corpus_hash":"8991…"}` | 1.82 | The target is live and its hash is pinned. Asking it a question needs `X-Service-Key`. |

**Verdict: blocked.** Evidence that this works locally: `web/components/plugins/rag/`, `plugins/rag/checks.py`, `test_unanswerable_is_na_for_retrieval_metrics_never_zero`, and `docs/examples/rag/`.

### J4: ML metrics with CIs, calibration, fairness (attribute vs N/A), drift bands

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | GET `/runs` (to find an ML run) | Redirects to sign-in | 1.47 | |
| 2 | GET ML target `/health` | 200. Shows the model hashes for `gbm` and `logreg`, plus `config_hash`. | 1.41 | |
| 3 | POST ML `/predict` `{}` with no key | 401 `service key required` | 1.75 | The first attempt hung for more than 20 s with no response. The retry came back in 1.7 s. |

**Verdict: blocked.** Locally the evidence is `docs/examples/ml/gbm.txt`, `gbm_no_sensitive.txt` (fairness N/A) and `plugins/ml/checks.py`.

### J5: Chat conversation, turns, refusals, TTFT, two runs matched

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | GET `/runs` | Redirects to sign-in | 1.47 | |
| 2 | GET chat target `/health` | 200. Profiles `northwind-faq`, `northwind-faq-naive`; LLM `gemini-3.5-flash-lite`, temperature 0; scope-gate thresholds | 1.48 | |

**Verdict: blocked.** Nothing in the UI shows "two runs matched" side by side. The README's Future work lists "a diff view between two runs" as not built, so even signed in this is only shown indirectly: rerun files in `docs/examples/chat/faq_rerun.*` and the test `test_recorded_northwind_runs_have_identical_content_verdicts`.

### J6: Test-set versions and checksums; publishing an unreviewed set is refused

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | GET `/testsets` | Redirects to sign-in | 1.71 | |
| 2 | POST API `/testsets/rag/policies/publish` with no auth | 401 `authentication required` | <1 | Refused, but by the auth layer, not by the review gate. |
| 3 | POST frontend `/api/review` `{}` | 403 `{"ok":false,"error":"cross-origin request refused"}` | <1 | CSRF/origin guard |

**Verdict: blocked.** I could not see versions or checksums, and could not reach the review gate's own refusal ("N cases unreviewed"). Locally: `test_publish_refused_when_unreviewed` and the e2e test where a viewer sees no Publish button and a forced request gets 403.

### J7: Start a run from the UI and watch it finish; CLI exit-code equivalent

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | Look for a "New run" control | No page is reachable without sign-in | – | |
| 2 | POST API `/runs` `{}` | 401 | <1 | |

**Verdict: blocked.** Additional findings:
- `render.yaml` does not define `EVAL_RUNNERS`, so on prod only admins can start runs.
- `POST /runs` is synchronous (README, Future work), so the UI cannot show a run's progress.
- The certified/not-certified banner is the closest UI equivalent of exit code 0/1. I could not see it live.

### J8: Playground multi-turn (policy lookup → eligibility → refer back)

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | Open `/playground` | Renders. Shows a chat box, a "Turn details" pane and an enabled Send button. | 1.75 | The page looks usable anonymously. |
| 2 | Type "What is the travel expense policy for hotel stays?" and click Send (`getByRole('button', {name: 'Send'})`) | `POST /api/assistant/chat` → 401. The message stays in the thread, followed by "sign in to use the playground" and a **Retry** button. | 0.8 | Correction: the first run's selector matched the header's Sign in submit button, which is what opened `github.com/login`. Send itself does not redirect. |
| 3 | Click the header Sign in | Goes to `github.com/login?client_id=Ov23linxE4SF6Hb0kGyX…` ("to continue to EvalCore Reviewer Sign-In") | 3.4 | The OAuth app is configured correctly. |
| 3b | POST `/api/assistant/chat` with no session (curl) | 401 `{"error":"sign in to use the playground"}` | <1 | |
| 4 | GET assistant target `/health` | 200. LLM `gemini-3.5-flash-lite`. Internal URLs `http://rag-bot:8000`, `http://chat-bot:8000/v1`, `http://ml-target:8000` | 1.42 | The public health endpoint exposes the internal service topology. Low severity. |

**Verdict: broken** for an anonymous reviewer. I could not exercise turns 2 and 3 (eligibility, and referring back to the first answer).

Issues:
- The page invites input with no hint that sign-in is needed; the 401 is shown as an error with a Retry that cannot succeed.
- The GitHub OAuth app itself is configured correctly: the redirect and callback are valid.

### J9: Try what your role shouldn't, as each demo role

| # | Action | Result | s | Notes |
|---|---|---|---|---|
| 1 | Look for demo roles in the README, `deploy/README.md` and the UI | None exist. Roles come from GitHub logins in env vars. | – | |
| 2 | As anonymous: read the API (`/releases`, `/runs`, `/testsets`, `/plugins`, `/docs`, `/audit`, `/auth/me`) | Every request: 401 `authentication required` with a `request_id` | ~0.2 each | Clean JSON, no stack traces |
| 3 | As anonymous: write (`POST /runs`, `POST …/publish`) | 401 | <1 | |
| 4 | As anonymous: call a target directly (`POST ml /predict`) | 401 `service key required` | 1.75 | |
| 5 | Cross-origin POST to the BFF `/api/review` | 403 `cross-origin request refused` | <1 | |
| 6 | Check security headers on the frontend | CSP with nonce, HSTS preload, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy` all present | – | |

**Verdict: partial.** Anonymous access is blocked cleanly at every layer. I could not test viewer, reviewer, runner or admin because no demo credentials exist.

## 3. Requirements

Status legend:
- **works live**: verified on the live URLs. For document or repo-property rows (R12, R33–R59, R74), it means verifiable in the repo as delivered.
- **works locally only**: code and tests exist, but the live site does not let a reviewer observe it.
- **partial**: some of it works, or it works with caveats.
- **missing**: not there.

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| R01 | Published sets locked + checksum | works locally only | `evalcore/testsets.py:52-67`; live `/testsets` → 401 |
| R02 | Edit → new version | works locally only | `testsets.py:203` fork; `test_edit_after_publish_creates_v2…` |
| R03 | Unreviewed LLM cases block publish | partial | The gate works locally (`testsets.py:177-182`). Live, publish returned 401 from auth, not from the gate. `rag/real_policies@v2` cases were reviewed by "auto-check", not by a person (COMPLIANCE R03). |
| R04 | Run a set and store every result | works locally only | `runner.py:168-221`; live `POST /runs` → 401 |
| R05 | Four states + reason + evidence | works locally only | `models.py:10,76-78`; not visible live |
| R06 | N/A never 0 | works locally only | `models.py:84-86`; `web/components/honesty.tsx`; not visible live |
| R07 | Crash = error = fail | works locally only | `runner.py:76-84`, `decide.py:150` |
| R08 | Latency p50/p95 only | works locally only | `stats.py:13` |
| R09 | Thresholds in config | works locally only | `configs/thresholds/*.yaml` (in repo; not visible in the UI) |
| R10 | Certified verdict + exit 0/1 | works locally only | `cli.py:54`; no live run visible |
| R11 | Failing case in two clicks | works locally only | e2e two-click test; live `/releases` → sign-in redirect |
| R12 | Core/plugin split | works live (repo) | `tests/test_architecture.py`; entry points in `pyproject.toml` |
| R13 | Reproducibility | works locally only | `test_rerun_is_deterministic`; `docs/examples/*/…_rerun.*` |
| R14 | CIs + low-confidence flags | works locally only | `stats.py:24-47`, `decide.py:108` |
| R15 | RAG bot over ~40 docs returns answer + chunks | partial | Live `/health`: `chunks:135`, `corpus_hash`, synthetic corpus loaded. Answers need a service key. |
| R16 | Precision@k, recall, MRR | works locally only | `plugins/rag/checks.py:86-110` |
| R17 | Refusal on unanswerable | works locally only | `rag/checks.py:158` |
| R18 | ≥30 questions, ≥8 unanswerable | works locally only | `testsets/rag/policies/v1.json` (36 questions, 10 unanswerable) |
| R19 | Reasons in document terms | works locally only | `docs/examples/rag/`, run 543bc7e91bd8 q24 |
| R20 | Scoped bot on an OpenAI-compatible endpoint | partial | Live chat `/health` shows profiles and LLM config. The endpoint needs a key, so I could not test streaming. |
| R21 | Connector for any endpoint | works locally only | `plugins/chat/connector.py`; run e032ba97d4f9 |
| R22 | Seeded simulated user | works locally only | `plugins/chat/simulator.py:43-104` |
| R23 | Goal completion, over/under-refusal, TTFT | works locally only | `plugins/chat/checks.py:79-258` |
| R24 | ≥20 conversations; two runs give the same verdicts | partial | 24 conversations. Timing verdicts differ between cold and warm cache (COMPLIANCE R24). No live diff view. |
| R25 | Two classifiers behind an endpoint | partial | Live ml `/health` lists `gbm` and `logreg` hashes. `/predict` needs a key (401). |
| R26 | AUC/F1/accuracy with CIs | works locally only | `docs/examples/ml/gbm.txt`; `ml/checks.py:73-98` |
| R27 | Calibration | works locally only | `ml/checks.py:103` |
| R28 | Fairness by attribute; none declared → N/A | works locally only | `docs/examples/ml/gbm_no_sensitive.*` |
| R29 | Drift (PSI) | works locally only | `ml/checks.py:222,235` |
| R30 | End-to-end system on the internet | partial | All 8 hosts return 200 on `/health`. A reviewer cannot see a single run, release or test set without an allow-listed GitHub login. I could not verify that prod data is seeded. |
| R31 | An LLM used for A and B | partial | Live `/health` on chat and assistant: `gemini-3.5-flash-lite`, temperature 0. I could not observe an actual answer. |
| R32 | Scores in code; judge model pinned and named | partial | COMPLIANCE R32: `run.llm_model` is NULL on the recorded chat runs, and the model id is an alias, not a dated snapshot |
| R33 | Problem framing + assumptions | works live (repo) | `docs/TECHNICAL.md:3`, `:69` |
| R34 | Options chosen + why | works live (repo) | `TECHNICAL.md:22`; `README.md:8-17` |
| R35 | Data used | works live (repo) | README, Data / Setup sections |
| R36 | Flow test set → report | works live (repo) | `ARCHITECTURE.md:41-62` (mermaid) |
| R37 | Design decisions / trade-offs | works live (repo) | `TECHNICAL.md:44`, `:97` |
| R38 | What was cut | works live (repo) | `TECHNICAL.md:99` |
| R39 | Diagram components | works live (repo) | `ARCHITECTURE.md:3-5` (mermaid) |
| R40 | Core/option boundary | works live (repo) | `ARCHITECTURE.md:64` |
| R41 | Flow of one run | works live (repo) | `ARCHITECTURE.md:41`, `:100` |
| R42 | AI tools used | works live (repo) | `AI_LOG.md:3-7` (minimal) |
| R43 | 5–10 key prompts | partial | `AI_LOG.md:9-11`: two placeholder lines ending in "…" |
| R44 | Two places the AI was wrong | partial | `AI_LOG.md:13-15`: "1. … 2. …" placeholders. Real cases appear only later in the session log. |
| R45 | Rules files | works live (repo) | `CLAUDE.md`, `.claude/agents`, `.claude/skills` |
| R46 | Recent GenAI concept | missing | `docs/REFLECTION.md` is 8 lines: "_To be written at the end._" |
| R47 | One thing not built | partial | Covered in `TECHNICAL.md`, not in REFLECTION |
| R48 | One improvement | partial | Covered in README Future work, not in REFLECTION |
| R49 | README says which options | works live (repo) | `README.md:8-17` |
| R50 | Live frontend + backend URLs | partial | `README.md:21-32` lists them and all are up. The same README still says "deploy pending" (`:13-17`) and "It is not deployed yet, so local is http://localhost:3000" (Security section, ~`:461-463`). The frontend link leads only to a sign-in wall. |
| R51 | How to run locally | works live (repo) | `README.md:45-69` (not executed, per audit rules) |
| R52 | Example certified + not-certified runs | works live (repo) | `docs/examples/{echo,ml,rag,chat,assistant,release}/`. None are visible on the live site. |
| R53 | Setup + API dependencies | works live (repo) | README "Setup / API dependencies"; `.env.example` |
| R54 | How to run tests | works live (repo) | README "How to run tests" |
| R55 | Future work | works live (repo) | README "Future work" |
| R56 | Repo shared with reviewers | partial | Public GitHub repo per COMPLIANCE. Reviewer access not verified here. |
| R57 | Code small enough to walk through | works live (repo) | COMPLIANCE R57: every check ≤ 32 lines |
| R58 | Edge cases behave sensibly live | partial | Live: auth failures return clean 401/403 JSON with `request_id`. One `/predict` call hung for more than 20 s. Data-level edge cases are local only (`docs/verification/edge-cases.txt`). |
| R59 | Threat model (OWASP + LLM Top 10) | works live (repo) | `docs/SECURITY.md` |
| R60 | New frontend keeps two clicks | works locally only | e2e test; live redirect to sign-in |
| R61 | N/A not 0, CIs, p50/p95 in the UI | works locally only | `web/components/honesty.tsx`; `honesty.test.tsx` |
| R62 | Review queue; only reviewers publish | partial | Live: anonymous publish → 401, BFF cross-origin → 403. The queue itself is not reachable, and no reviewer login is available. |
| R63 | Audit trail | works locally only | `evalcore/db.py` AuditEvent; live `/audit` → 401 |
| R64 | Scoped, hashed, revocable API keys | works locally only | `evalcore/auth.py`; live `/auth/keys` → 401 |
| R65 | SSRF protection | works locally only | `common/ssrf.py`; `POST /runs` not reachable |
| R66 | Input bounds | works locally only | `common/bounds.py`. Live targets reject keyless calls before the bounds run. |
| R67 | CORS, headers, rate limits | works live | Live headers: CSP (nonce, strict-dynamic), HSTS preload, XFO DENY, nosniff, Referrer-Policy. Cross-origin POST → 403. Side effect: the CSP breaks the Auth.js sign-in page. |
| R68 | LLM output never rendered as HTML | works locally only | `web/eslint.config.mjs`; playground output not reachable |
| R69 | Injection tests in published sets | partial | Drafted, unreviewed (COMPLIANCE R69) |
| R70 | Scans pass | partial | Local only. COMPLIANCE says CI has not run on GitHub. |
| R71 | Lighthouse scores recorded | works locally only | `SECURITY.md` §8. The live sign-in page (the first page a reviewer sees) is unstyled, so the recorded scores do not reflect what a reviewer sees. |
| R72 | Daily token budget → 429 | works locally only | `common/llm_budget.py` |
| R73 | Secrets from env; none leaked | works live | Live `/health` responses contain no secrets; prod refuses anonymous access. The assistant `/health` does expose internal service URLs (not secret). |
| R74 | SECURITY/README/COMPLIANCE updated | partial | The README contradicts itself: "Reports are public for the demo (`EVAL_PUBLIC_READ=1`)" (`README.md:473`), but `render.yaml:17-18` sets `"0"` and the live API returns 401. The README also has stale "deploy pending" and "not deployed yet" lines. |

**Counts (74 rows): works live 22 · works locally only 32 · partial 19 · missing 1.**

- **Works live (22):** R12, R33–R42, R45, R49, R51–R55, R57, R59, R67, R73.
  - Only R67 and R73 are verified on the live site.
  - The other 20 are repo or document rows.
- **Works locally only (32):** R01, R02, R04–R11, R13, R14, R16–R19, R21–R23, R26–R29, R60, R61, R63–R66, R68, R71, R72.
- **Partial (19):** R03, R15, R20, R24, R25, R30–R32, R43, R44, R47, R48, R50, R56, R58, R62, R69, R70, R74.
- **Missing (1):** R46.

## 4. Top 10 UX problems (ranked by how much a reviewer would notice)

1. **The site is a sign-in wall.** Where: `/`, `/releases`, `/runs`, `/testsets` all redirect to `/api/auth/signin`. Why it matters: the reviewer cannot see a single number, release or run. Every evaluation journey stops at step 1.
2. **No demo access path.** Where: the README and `deploy/README.md` mention no demo roles, test logins or a viewer account, and roles are tied to GitHub login lists in Render env. Why it matters: the reviewer does not know whether signing in with their own GitHub account will show anything, or which role they would get.
3. **The sign-in page looks broken.** Where: `/api/auth/signin`. The app's CSP (`web/proxy.ts`) blocks Auth.js's inline styles and the `authjs.dev` GitHub icon, leaving a grey button with a broken image on a blank page. Why it matters: it is the first and only thing a reviewer sees, and it reads as a failed deploy.
4. **Nothing explains what the system is.** Where: the landing page. There is no description, no link to the README and no public overview. Why it matters: J1's 30-second test fails outright.
5. **The README contradicts the live site.** Where:
   - `README.md:473` says "Reports are public for the demo (EVAL_PUBLIC_READ=1)", but `render.yaml:17-18` sets it to `"0"`.
   - Lines 13–17 say "deploy pending".
   - The Security section says "not deployed yet … localhost:3000".
   Why it matters: the reviewer cannot trust the docs, and the endpoint table says only that sign-in is "tracked separately".
6. **The playground invites input it cannot accept.** Where: `/playground` Send. The page gives no hint that sign-in is needed; after Send, the 401 appears as an error ("sign in to use the playground") with a Retry button that cannot succeed. Why it matters: it reads as a failure, not as a gate. (Corrected from an earlier draft that said Send redirects to GitHub.)
7. **Nav links all bounce.** Where: Dashboard, Releases, Runs and Test sets in the header on `/playground`. Why it matters: four of five nav items lead to the same unstyled sign-in page, with no lock icon or hint beforehand.
8. **No run-to-run comparison.** Where: the UI as built (README Future work: "diff view between two runs"). Why it matters: J5's "evidence that two runs matched" needs manual comparison or reading `docs/examples`.
9. **No run progress, and runners not configured on prod.** Where: `POST /runs` is synchronous, and `render.yaml` has no `EVAL_RUNNERS`. Why it matters: even a signed-in viewer or reviewer cannot start a run (J7). An admin who starts one gets no progress feedback.
10. **Occasional hangs and internal details exposed on the targets.** Where:
    - A `POST /predict` to the ML target hung for more than 20 s once, then answered in 1.7 s.
    - A POST to `/api/assistant/chat` with a same-origin header hung until curl gave up.
    - The assistant `/health` lists internal `http://rag-bot:8000`-style URLs.
    Why it matters: these are minor signs of instability and some information disclosure that a security-minded reviewer would notice.

## 5. Lists

### Broken or blocked journeys
- **J1: broken.** There is no explanation, and the landing page is an unstyled sign-in page.
- **J2–J7: blocked.** Every data page requires GitHub sign-in with an allow-listed or viewer login. No demo credentials exist.
- **J8: broken** for an anonymous reviewer. Send returns "sign in to use the playground", so I could not test multi-turn behaviour.
- **J9: partial.** Anonymous access is denied cleanly. The per-role checks cannot be tested because demo roles do not exist.

### Requirements that only work locally, and the probable cause
The common cause is deployment configuration, not missing code:

- **`EVAL_PUBLIC_READ="0"`** in `render.yaml:17-18`. This makes every API read return 401 and the frontend redirect to sign-in. The README says it should be `1`.
- **No demo identities.** Roles come only from `EVAL_ADMINS` / `EVAL_REVIEWERS` (Render env). `EVAL_RUNNERS` is not even declared in `render.yaml`. GitHub OAuth is the only provider, and the dev or test login is disabled on Vercel and prod (`web/auth.ts:18-19`).
- **Unknown seeding on prod.** I could not verify whether the Neon database holds releases, runs or published test sets. The README endpoint table says "release certification [is] tracked separately", which suggests no live release has been recorded.
- **Targets are key-gated.** `X-Service-Key` is required on every target, so a reviewer cannot exercise the RAG, chat or ML endpoints directly.

Affected rows:
- R01, R02, R04–R11, R13, R14, R16–R19, R21–R23, R26–R29, R60, R61, R63–R65, R68: hidden by `EVAL_PUBLIC_READ=0` plus the sign-in wall, and possibly unseeded data.
- R10 and R65 also need runner or admin credentials (`EVAL_RUNNERS` is not configured).
- R66 and R72 are not reachable because targets are key-gated and the playground is sign-in gated.
- R71: the Lighthouse scores were recorded locally on app pages. The live entry page is the CSP-broken Auth.js page.

Scratch scripts and screenshots (not in the repo): `/Users/sanidhyavats/.claude/jobs/77ebb906/tmp/` (`explore.js`, `j8.js`, `home.png`, `playground.png`, `j8_after_send.png`, `j8_signin.png`).

## 6. Fixes applied, and the journeys re-run (2026-11-30, second pass)

The user asked to fix the issues and re-run the audit. These fixes are in the working tree of this worktree. They are **not committed, pushed or deployed**, so the live site is unchanged. A live re-check after the fixes shows the same state: `/` → sign-in redirect (this time 23.9 s, a Vercel cold start), API `/releases` → 401, `/health` → 200.

### What changed

| Issue (section 4) | Fix | File |
|---|---|---|
| 1. Sign-in wall | `EVAL_PUBLIC_READ` set to `"1"` (it was `"0"`, contradicting the README and `docs/SECURITY.md`). Writes still need a role. | `render.yaml` |
| 2. No demo access path | `EVAL_RUNNERS` declared. The README says any GitHub user is a viewer and how to get a role. | `render.yaml`, `README.md`, `deploy/README.md` |
| 3. Sign-in page broken by the CSP | Own `/signin` page in the app's design, with a safe same-site `callbackUrl`. Auth.js `pages.signIn` points there, and evalcore 401s redirect there. | `web/app/signin/page.tsx`, `web/auth.ts`, `web/lib/api.ts` |
| 4. Nothing explains the system | A shared "One evaluation core, three AI apps under test" panel on the dashboard and the sign-in page. The header now has a logo and the tagline "AI release certification", plus a footer with the honesty rules and a source link. | `web/components/about.tsx`, `web/app/page.tsx`, `web/app/layout.tsx` |
| 5. README contradicts the live site | Removed "deploy pending" and "not deployed yet … localhost:3000". The endpoint section states what is public and what needs sign-in. | `README.md` |
| 6. Playground invites input it can't accept | Signed out: a notice with a Sign in button, a disabled input, and the placeholder "Sign in to send a message". A 401 shows the notice, not Retry. Three example prompts cover the J8 thread (policy → income band → refer back). The page explains what the assistant does. | `web/components/playground.tsx`, `web/app/playground/page.tsx` |
| 7. Nav links bounce | Fixed by item 1. Also, the global `a` style moved into `@layer base`, so `no-underline` and `text-*` utilities apply. Nav items were underlined before, against the stylesheet's own comment. | `web/app/globals.css` |
| 10. Assistant `/health` exposes internal URLs | `*_url` keys dropped. Profile and model names are kept. | `apps/assistant/assistant/app.py` |
| 8, 9 (run diff view, async runs) | Not done. These are features, already listed in README Future work. | – |

Checks after the change:
- `tsc --noEmit`, `eslint .`: clean.
- `vitest`: 35/35 passed.
- `next build`: OK, `/signin` listed.
- Playwright e2e on the seeded stack (`CI=1`, bundled Chromium 1255): **15/15 passed**. This includes the axe a11y check on every page in light and dark, the CSP test, the two-click test, and the 375 px no-horizontal-scroll tests.
  - The first two runs failed axe: an `aria-label` / visible-text mismatch on the new logo link, then the button-styled link's colour being overridden by the unlayered `a` rule. Both are fixed.
- `pytest tests/apps/assistant`: all passed. `ruff check apps/assistant`: clean.

### Journeys re-run against the fixed build (local, seeded e2e stack)

This is a local stack: evalcore API on :8790 (`EVAL_PUBLIC_READ=1`, reviewer `rita`) and `next start` on :3790 with the tests-only dev login. The seed holds echo runs and a release only, so J3–J5 (RAG, ML, chat data) and J7 (start a run) could not be re-run. Script: `j_local.js`. Screenshots: `local_home.png`, `local_signin.png`, `local_play.png`, `local_check.png`, `jl_*.png`.

| Journey | Step | Result | s |
|---|---|---|---|
| J1 | Open `/` signed out | The dashboard renders with "One evaluation core, three AI apps under test" and three explainer cards above the latest release. | 0.10 |
| J1 | Open `/signin?callbackUrl=/releases` | Styled card "Sign in to evalcore" with Continue with GitHub, a role explanation and links. No CSP console errors (was 3). | 0.65 |
| J2 | Dashboard → open release | `/releases/1afb4db8a2c6` | 0.14 |
| J2 | Click 1: failing check | `/runs/c64449a14666/checks/status_ok`. Shows "pass rate 50.0% < required 100%; 2 pass, 2 fail, 1 NA excluded", the CI bar and Low confidence. | 0.16 |
| J2 | Click 2: failing case | `ok-status`: "GET /ok returned 503, expected 200". The N/A verdict shows its reason ("case has no 'contains' expectation"), not 0. | 0.85 |
| J6 | Review queue signed out | "5 of 6 reviewed … You are viewing this queue read-only. Sign in as a reviewer…" No Publish button. | 0.04 |
| J6 | Reviewer `rita` forces publish of a draft with 1 unreviewed case | **409** "echo: refusing to publish, 1 unreviewed case(s): ['e2e-unreviewed']". The core's review gate refuses it. | 0.02 |
| J8 | Playground signed out | Input disabled; notice "Sign in to chat…" with a Sign in button. | 0.05 |
| J8 | Signed in as viewer `vera`, Send | Message kept. Error "the assistant is unreachable" + Retry (no local assistant). | 0.64 |
| J9 | Viewer `vera` | Header shows "vera (viewer)"; the review queue has no Publish button. | 0.26 |
| J9 | Viewer forces publish | 403 "role does not allow 'review'" on the first run. On the re-run, after I restarted the API, it was 401 "invalid token": a test artefact of a cached token from the old process, not a product bug. The e2e test `a viewer … gets 403 if forced` passes. | 0.06 |

### To make this live (not done: it needs deploy access and the owner's go-ahead)
1. Commit and push to `main`.
2. Render: sync the Blueprint, or set `EVAL_PUBLIC_READ=1` and `EVAL_RUNNERS` in the dashboard. `autoDeployTrigger` is `off`, so trigger the deploy hook.
3. Vercel: redeploy `web/`.
4. EC2: redeploy the assistant image for the `/health` change.
5. Confirm the Neon database has the releases and runs. If it is empty, J2–J5 still show empty states.
6. Then re-run this audit on the live URLs. J3–J5 and J7 can only be judged there.
