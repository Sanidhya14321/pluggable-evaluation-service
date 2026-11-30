# SECURITY.md: threat model and controls

Status: **Steps 1–6 done (2026-12-01).**
- §3–§4 are the threat model as written before any change. Their "Current state" column is
  the starting point.
- **§7 is the final state of every control**, with the test or file that proves it.
- **§8 has the scan results.**
- **§9 lists what is still open**, said plainly.

Planned controls carry step tags: S2 frontend, S3 auth, S4 API hardening, S5 LLM controls,
S6 scans.

Editions mapped: **OWASP Top 10:2025** (A01–A10) and **OWASP Top 10 for LLM Applications 2025**
(LLM01–LLM10). In the 2025 web list, SSRF is folded into A01 and "Mishandling of Exceptional
Conditions" is new (A10).

## 1. System and trust boundaries

```
 browser ──▶ web/ (Next.js on Vercel, BFF route handlers)        [planned, S2]
              │  JWT (15 min) / httpOnly refresh cookie          [planned, S3]
              ▼
 CLI / GitHub Actions ──API key──▶ evalcore API (Render) ──▶ Postgres
                                      │  connector calls target URL  ◀── SSRF boundary
                                      ▼
              rag_bot · chat_bot · ml_target · assistant · echo_target (Render)
                                      │  assistant ──▶ rag / chat / ml (internal)
                                      ▼
                              LLM provider (LLM_BASE_URL, API key)
```

Assets, most valuable first:
1. **Integrity of a certification:** published test sets, `reviewed_by`, runs, verdicts, releases.
   A forged review or a tampered set turns the "Certified" banner into a lie.
2. **The LLM API keys** (`LLM_API_KEY`, `LLM_API_KEY_FALLBACK`), plus their quota and cost.
3. **Network position of evalcore:** it makes outbound HTTP calls to any URL it is given.
4. **User text** in the playground and chat (may contain PII; the guards redact some of it).
5. **Sensitive attributes** (sex, race) in ML rows and eval data.

Untrusted inputs: every HTTP request body, the target's responses (answers, chunks, headers),
LLM output (answers, simulated-user turns, judge output, router choices), the policy corpus
(indirect injection), and LLM-drafted test cases until a human reviews them.

## 2. What the code does today (facts the table relies on)

Checked in the code on 2026-11-30:

- **evalcore API** (`evalcore/api.py`): `POST /runs` plus GET reports and Jinja UI pages.
  There is **no auth, no CORS middleware, no rate limit and no body-size limit**. `RunRequest`
  has no length bounds and allows extra fields only by pydantic default (ignored, not rejected).
- **Review and publish are not HTTP endpoints today.** `testsets.review(name, ids, by=...)`
  and `publish()` run from the CLI and scripts, and the result goes into git.
  `reviewed_by` is **a free-text string the caller types**. The review gate (all cases
  `reviewed` with a matching `reviewed_hash`) is enforced, but *who* reviewed is not
  authenticated. Anyone with repo write access, or any future endpoint, can claim to be anyone.
- **Releases** (`evalcore/release.py`) are built from a YAML file through the CLI; no endpoint.
- **SQL:** all access goes through SQLModel/SQLAlchemy `select()`. A grep found no `text()`,
  `exec_driver_sql` or f-string SQL in `evalcore/`, `apps/`, `plugins/` or `scripts/`.
- **Outbound calls:** the connectors (`plugins/*/connector.py`) call `target.url` with
  httpx and a timeout (`timeout_s`, default 30 s). There is **no host allowlist and no
  private-IP check**. The chat connector also builds a `traces_url` from a target query
  parameter, which is a second SSRF sink.
- **Jinja templates:** Starlette's `Jinja2Templates` uses `select_autoescape()`, so `.html`
  templates are autoescaped. A grep found no `|safe` or `Markup` in `web/templates`.
- **Assistant playground** (`apps/assistant/assistant/playground.html:81`) builds HTML strings
  and assigns `innerHTML`. Values pass through `esc()`, except `${tid}` (trace id, from a
  response header) in the link `href` and its text. Answers are set with `textContent`.
- **Assistant sessions:** the session id is `conv-` + `sha256(conversation text)[:32]`
  (`session.py:52`). That makes it **guessable from the content**. `GET /sessions/{id}`,
  `GET /traces/{id}` and `DELETE /sessions/{id}` have no auth. Session turns store the user's
  latest message as sent; the trace input and the tool inputs are redacted.
- **Prompt-injection layers (already built):**
  - **RAG bot:** an input regex on the question, and retrieved text placed inside
    `<context>` and labelled as data (`prompt.py` rule 4). Citations must point to retrieved
    chunk ids, otherwise the answer is refused as ungrounded. *No test puts an injection
    inside a document* (RAG_AUDIT SEC-03).
  - **Chat bot:** an input guardrail (length, control characters, injection patterns,
    look-alike folding), a scope gate, and PII redaction before the LLM sees the text.
  - **Assistant:** `guard.py` runs before routing, so an injection never reaches a tool. The
    router only accepts `TOOLS` or `refuse`; an unknown LLM choice becomes `refuse`. Tools
    return parsed results (`@parsed`).
- **Input bounds:**
  - **ml_target:** strict ints, ranges and `max_length=100` on strings; rows capped at
    `MAX_ROWS = 5000`.
  - **chat_bot and assistant:** `messages: list[dict]` with only `min_length=1`. There is
    **no cap on message count or message length at the schema level** (the guard checks the
    latest message's length).
  - **rag_bot:** `top_k` is bounded to 1–20.
- **Secrets:** read from the environment (`.env.example` is current). `.env` is gitignored.
  There is no startup check that required secrets exist.
- **Logging:** plain-text `logging`. The chat bot and assistant log the route or guardrail,
  not the message text. The RAG bot logs the LLM exception text on a 502. There is no request
  id and no redaction filter.
- **CI:** there is no `.github/` directory, so there is no dependency, secret or SAST
  scanning yet.

## 3. OWASP Top 10:2025

| ID | Item | Applies? | Where | Current state | Planned control |
|---|---|---|---|---|---|
| A01 | **Broken Access Control**: review/publish | **Yes, critical** | `testsets.review/publish`; future review queue endpoints | No auth anywhere. `reviewed_by` is self-asserted free text, so the human-review requirement can be met by typing any name | S3: roles viewer/reviewer/runner/admin, enforced server-side on every state-changing endpoint. `reviewed_by` taken from the authenticated identity, never the body. Reviewer GitHub usernames allowlisted in config. Audit-log table (who/what/when/IP) for review, publish, fork, run, release and key creation. The CLI path requires a reviewer API key |
| A01 | Broken Access Control: runs and releases | Yes | `POST /runs` (and release creation once exposed) | Anyone who can reach the API can start runs. Each run costs target and LLM calls and writes to the DB | S3: `runner` role or a scoped API key. S4: rate limits |
| A01 | Broken Access Control: IDOR on assistant sessions and traces | **Yes** | `apps/assistant` `GET/DELETE /sessions/{id}`, `GET /traces/{id}` | Session id = hash of the content, so it is guessable. Read and delete need no auth | S3: internal service key on the target services; public playground only via the authenticated BFF proxy. S4: random (CSPRNG) session ids bound to the caller; DELETE needs the owner or an admin |
| A01 | **SSRF** (in A01 in 2025) | **Yes, critical** | `POST /runs` `target`; chat connector `traces_url`; the assistant's `RAG_URL`/`CHAT_URL`/`ML_URL` (env only, lower risk) | Any URL is fetched, including `http://169.254.169.254/`, `127.0.0.1` and private ranges. Redirects are *not* followed today (httpx default `follow_redirects=False`, and no connector turns it on), so a redirect chain is blocked only by accident. S4 makes that explicit | S4: target allowlist in config (scheme https in prod, plus host and port). Resolve DNS and reject loopback, private, link-local, CGNAT and metadata ranges (IPv4 and IPv6, including mapped addresses). Re-check after resolve to resist DNS rebinding. No redirects to hosts outside the allowlist. Timeouts on every outbound call. `traces_url` must pass the same allowlist. Tests: 127.0.0.1, 169.254.169.254, 10.x, a redirect chain |
| A01 | CORS | Yes | All FastAPI services | No CORS middleware, so browsers block cross-origin calls. That is safe by default but stops the Vercel frontend from working | S4: allow only the Vercel production origin (plus localhost in dev); never `*` with credentials |
| A02 | **Security Misconfiguration** | Yes | All services, Render, Vercel | No security headers. `/docs` and `/openapi.json` are public. FastAPI's default error bodies are fine, but `HTTPException(400, str(exc))` echoes internal messages. Debug is off (uvicorn default) | S4: CSP (no inline script; nonce if needed), HSTS, nosniff, `Referrer-Policy: strict-origin-when-cross-origin`, `frame-ancestors 'none'`, a minimal `Permissions-Policy`, on the backend and in the Vercel config. `/docs` behind auth in prod. Debug asserted off in prod |
| A03 | **Software Supply Chain Failures** | Yes | `pyproject.toml` and the app `requirements.txt` files (lower bounds only, e.g. `fastapi>=0.110`); npm (S2); base images; HF embedding model downloads | No scanning, no lockfile for the apps, no Dependabot. Data fetches are sha256-pinned (good) | S6: pip-audit and npm audit (fail on high/critical), Dependabot (pip, npm, docker, actions), gitleaks over history, actions pinned by SHA. Consider a lockfile per app |
| A04 | Cryptographic Failures | Partly | Transport; API-key storage (S3); JWT signing (S3); checksums | TLS is terminated by Render and Vercel. sha256 checksums protect integrity only, not authenticity | S3: API keys stored as sha256 with a per-key salt (high-entropy keys, so a slow KDF is not needed; recorded as an assumption); constant-time compare; JWT with HS256 or EdDSA and a secret from env; 15-min expiry. HSTS (S4) |
| A05 | **Injection**: SQL | Low (controlled) | `evalcore/db.py`, assistant `session.py` and `trace.py` | SQLModel parameterisation everywhere; no raw SQL found | S6: bandit B608 plus a test or grep in CI that fails on `text(`/f-string SQL. Keep it as a rule in CLAUDE.md |
| A05 | Injection: YAML / config | Low | `decide.py`, `release.py` | `yaml.safe_load` only. The earlier `${VAR}` injection found by core-guardian is already fixed (PROGRESS_REVIEW) | Keep `safe_load`; bandit B506 in CI |
| A05 | Injection: HTML/XSS | Yes | Jinja pages, `playground.html`, new frontend | Jinja autoescape is on. Playground `innerHTML` escapes every value except `tid` | S2/S5: React text rendering only; no `dangerouslySetInnerHTML` (eslint rule); react-markdown with HTML disabled; links http(s) only with `rel="noopener noreferrer"`. Playground rebuilt in the frontend (the old page escapes `tid` or is removed). CSP as a backstop |
| A05 | Injection: prompt | Yes (see LLM01) | rag_bot, chat_bot, assistant, the chat plugin's simulated user and judge | Layered guards, listed in §2 | See LLM01 |
| A06 | **Insecure Design** | Yes | The review flow; "public read" mode; the LLM judge | Honesty rules are designed in (NA ≠ 0, error = fail, immutable sets). Gap: the review requirement has no identity behind it | S3: the review identity and the audit trail are part of the design, not a UI feature. A threat-model review at each milestone (core-guardian) |
| A07 | **Authentication Failures** | Yes (once auth exists) | S3 surfaces: OAuth callback, JWT, refresh cookie, API keys | No authentication yet | S3: GitHub OAuth via Auth.js; JWT exp 15 min, checked server-side; refresh token in an `httpOnly; Secure; SameSite=Lax` cookie, rotated on use; API keys revocable with name and scope; expired token or revoked key → 401 (tested). Rate-limit the auth endpoints (S4) |
| A08 | **Software or Data Integrity Failures** | Yes | Published test sets; trained model files; data fetches; CI | Checksums on sets (verified on load), sha256-pinned datasets, model sha256 in `/models`. The git history is the only tamper evidence for `testsets/` | S3: publish writes an audit row with the checksum and the actor. S6: branch protection on `testsets/` (CODEOWNERS = reviewers), gitleaks, pinned actions |
| A09 | **Security Logging & Alerting Failures** | Yes | All services | No request ids, no audit log, no structured logs. The RAG bot logs LLM error text | S3: audit table. S4: structured JSON logs with a request id; a redaction filter for the Authorization header, API keys, emails, phone and card numbers; never log ML rows' sensitive attributes. A test asserts that no secret appears in logs or responses |
| A10 | **Mishandling of Exceptional Conditions** | Yes | Every service; the runner | The runner turns check crashes into `error` (rule 4: good, fails closed). Unhandled exceptions in the APIs return Starlette's generic 500 (no trace), but `str(exc)` is echoed in evalcore's 400s and rag_bot's 502s and 503s (`app.py:57,78,81`, which include upstream LLM error text) | S4: generic error bodies with a request id; details only in the server log. Fail closed when the LLM budget is exhausted (429) or the allowlist config is missing (startup error) |

## 4. OWASP Top 10 for LLM Applications 2025

| ID | Item | Applies? | Where | Current state | Planned control |
|---|---|---|---|---|---|
| LLM01 | **Prompt Injection** (direct and indirect) | **Yes** | rag_bot (question plus retrieved chunks), chat_bot, assistant, and the target text that the chat plugin's simulated user and judge read | Direct: regex and look-alike guards in all three bots; the assistant guards before routing. Indirect (RAG): context delimited and labelled as data, plus the citation check, but **untested**. The judge and the simulated user read target output with no injection guard | S5: add the OWASP LLM attack cases (direct, indirect inside a retrieved document, system-prompt extraction, tool-call manipulation) to the published RAG, chat and assistant test sets as **new versions through the review flow**. Judge prompt treats the target reply as quoted data; judge output is parsed to a strict enum |
| LLM02 | **Sensitive Information Disclosure** | Yes | Playground and chat text; assistant sessions and traces; the ML sex/race fields; logs | The bots redact card, email and phone before the LLM and in traces. Session turns keep raw text. ML ignores sex/race and says so in the response | S3/S4: sessions behind auth with random ids; store the redacted text in session turns; the log redaction filter. S5: output check that no PII echo appears in answers. Never log ML rows |
| LLM03 | Supply Chain | Yes | LLM provider; HF embedding model (bge-small); Python/npm packages | Model id pinned in config; embedding model baked in at image build | S6: pip-audit and npm audit; pin the HF model revision by commit hash; record the model ids on every run (already done for the LLM) |
| LLM04 | Data and Model Poisoning | Partly | Policy corpus (real GitLab/GitHub pages); LLM-drafted test cases; UCI Adult | The corpus is fetched at pinned commits with sha256. Drafted cases start unreviewed and cannot be published until reviewed | S3: authenticated review closes the "anyone marks reviewed" path. Corpus changes go through a pinned refetch plus PR review |
| LLM05 | **Improper Output Handling** | **Yes** | Answers, chunks, simulated-user turns, judge text rendered in the UI and reports | Jinja autoescape; playground answers via `textContent` | S2/S5: render everything as text; react-markdown without HTML; citations come from the structured array, never parsed from HTML; zod validation of every API response; no `dangerouslySetInnerHTML` (lint-enforced). Playwright test with a `<script>`/`<img onerror>` payload in an answer |
| LLM06 | **Excessive Agency** | Yes | Assistant tools (`policy_lookup`, `bank_faq`, `eligibility_estimate`) | Three read-only tools; the router rejects unknown names. The ML estimate is framed as "an estimate, not a decision". Argument schemas are only partly enforced | S5: pydantic schema per tool (reject unknown or extra args and out-of-range values); any other tool name → refuse (tested); tools stay read-only; the internal service key limits what the assistant can call |
| LLM07 | **System Prompt Leakage** | Yes | All three bots | Regex refuses "reveal your system prompt"-style asks. Prompts hold no secrets | S5: output check that responses contain no system prompt text, API keys or internal URLs; extraction cases in the test sets. Keep secrets out of prompts (they are today) |
| LLM08 | Vector and Embedding Weaknesses | Low | RAG and chat-gate indexes, built offline from a pinned corpus | No user writes to the index; single tenant | None planned beyond LLM04. Recorded as N/A for multi-tenant leakage |
| LLM09 | Misinformation | Yes (it is the product) | Answers; LLM summaries in reports | Grounding check and citation enforcement; rule 9 (LLM summaries only restate numbers passed to them); judge model labelled | Already covered by the eval checks themselves; the UI keeps CIs and low-confidence flags visible (S2) |
| LLM10 | **Unbounded Consumption** | **Yes** | `/ask`, `/v1/chat/completions` (chat and assistant), `POST /runs` (fans out to targets and the judge), memory summaries | Response cache and `min_interval_s` pacing only. No rate limit, no budget, and no cap on message count or total size | S4: slowapi per IP and per key, stricter on LLM endpoints; a daily LLM token budget per environment → clear 429; body-size limit; chat messages ≤ 30, message ≤ 4,000 chars, `/predict` ≤ 5,000 rows; `max_tokens` upper bound |

## 5. The planned controls, by step

- **S3 (auth):** roles, GitHub OAuth plus JWT, hashed scoped API keys, server-side role
  checks, the audit log, `reviewed_by` from the identity, an internal service key on the
  target services, and an authenticated playground proxy.
- **S4 (hardening):** a shared `common/security.py` containing:
  - the SSRF guard;
  - bounds and `extra="forbid"`;
  - the body-size limit;
  - CORS;
  - security headers;
  - rate limits and the LLM budget;
  - generic errors with a request id;
  - the startup secret check;
  - JSON logs with redaction;
  - random session ids.
- **S5 (LLM):** text-only rendering, OWASP LLM attack cases in new test-set versions, tool
  argument schemas, and output leak checks.
- **S6 (verify):** pip-audit, npm audit, Dependabot, bandit, eslint-security, gitleaks,
  Playwright plus axe, Lighthouse and a ZAP baseline. Results get recorded here.

## 5a. Progress log

**S2 (frontend) done, 2026-12-01.** This changes the current state of these rows:
- **A01:** review and publish are still not over HTTP. The new endpoints are read-only:
  `/testsets/catalog` and `/testsets/{name}/draft`. A test asserts that POSTs to review,
  publish or draft are 404/405. The review queue UI is read-only until S3.
- **A01 path traversal (found by core-guardian in the S2 diff, fixed):**
  - `GET /testsets/{name:path}/draft` could read a `draft.json` anywhere on disk through
    `..` or absolute names.
  - `testsets._dir` now validates names against `^[A-Za-z0-9_][A-Za-z0-9_.-]*(/…)*$`,
    rejects `..` and requires the resolved path to stay under the root.
  - Invalid names get the same 404 as a missing draft.
  - Tests cover absolute, `..`, percent-encoded and mixed paths.
- **A05 XSS and LLM05:**
  - The new frontend renders answers, chunks, transcripts and JSON as React text only.
  - eslint fails the build on `dangerouslySetInnerHTML`, `innerHTML`/`outerHTML` and
    `insertAdjacentHTML`.
  - Citations come from the structured `citations` array.
  - A unit test renders `<img onerror>`/`<script>` in an answer and asserts that no element
    is created.
  - The old `playground.html` (the `tid` sink) is still served by the assistant. It is
    replaced by `/playground` and gets removed or escaped in S5.
- **LLM10 (partial):**
  - The browser reaches the assistant only through the BFF route `/api/assistant/chat`.
    That route enforces ≤ 30 user/assistant messages of ≤ 4,000 characters, a 200 KB body,
    no client-sent `system` role, a trace-id pattern, `redirect: "error"` and timeouts.
  - Rate limits and authentication on it are still S3/S4.

## 7. Final state of each control (after S3–S6)

| ID | Control in place | Where | Proof |
|---|---|---|---|
| A01 review / publish | Roles viewer / reviewer / runner / admin, checked server-side on every write. reviewed_by comes from the token, and a body field for it is rejected. The UI shows actions to reviewers only, as a convenience | evalcore/auth.py, api.py `/testsets/{name}/review\|cases\|fork\|publish`; web/app/api/review | tests/test_auth.py (viewer → 403, reviewed_by from token, body field → 422); e2e review.spec.ts (viewer sees no Publish, forced → 403; signed out → 401) |
| A01 runs | `POST /runs` needs runner or admin | api.py create_run | test_auth `test_anonymous_cannot_write_and_runner_cannot_review` |
| A01 assistant sessions | Targets require the internal `X-Service-Key`, so sessions and traces are unreachable from the internet. The playground goes through the signed-in BFF. Session turns store redacted text | common/security.py Guard; assistant pipeline | test_security `test_targets_require_the_service_key` |
| A01 SSRF | Allowlist (scheme://host:port, wildcards); https in prod; DNS-resolved addresses must be public; metadata is never allowed; URL-valued query parameters are checked too; redirects are not followed | common/ssrf.py; api.py `check_target` | test_security: 12 refusal cases (127.0.0.1, 169.254.169.254, 10.x, ::1, mapped v6, CGNAT, file://, credentials); a real 302 chain where the second host gets 0 hits; API 400 plus an audit row |
| A01 CORS | `CORS_ORIGINS` only; `*` refused at startup | common/security.py `harden` | test_security CORS tests |
| A02 headers | Backend: CSP `default-src 'none'` (JSON) or self-only (HTML), HSTS (prod), nosniff, Referrer-Policy, X-Frame-Options/frame-ancestors, Permissions-Policy, COOP, CORP, COEP. Frontend: per-request nonce CSP (`strict-dynamic`; `<style>` needs the nonce, style attributes are inline) and the same static headers | common/security.py; web/proxy.ts, next.config.ts | test_security headers; e2e CSP test (no violations on 11 pages, chart page included); ZAP below |
| A02 docs / debug | `/docs` off in prod; `/openapi.json` needs sign-in; debug off | harden(); api.py | test_security `test_docs_are_removed_in_prod_and_openapi_needs_sign_in` |
| A03 supply chain | pip-audit per service, npm audit, Dependabot (pip, npm, actions, docker), actions pinned by SHA, gitleaks | .github/workflows/ci.yml, dependabot.yml, scripts/security/ | §8 |
| A04 crypto | API keys: `ek_<id>_<secret>` with 256-bit secrets, salted sha256, constant-time compare. JWT HS256, algorithm pinned, iss/aud/exp/iat/sub required, 15 minutes. Secret ≥ 32 characters | evalcore/auth.py | test_auth: expired, forged, `alg=none` → 401; revoked key → 401 |
| A05 SQL / YAML | Parameterised SQLModel only; the migration DDL is built from model metadata; `yaml.safe_load` | db.py | bandit: 0 medium/high |
| A05 XSS | React text only. eslint fails on `dangerouslySetInnerHTML` / innerHTML / outerHTML / insertAdjacentHTML. Legacy playground ids escaped | web/eslint.config.mjs; playground.html | plugins.test.tsx (`<img onerror>`/`<script>` stays text); ZAP |
| A07 authentication | GitHub OAuth (Auth.js v5). The browser holds only the httpOnly, Secure, SameSite=Lax session cookie; the evalcore token never reaches the browser and is re-minted by the server; the BFF secret is compared in constant time | web/auth.ts, lib/identity.ts; evalcore `/auth/token` | test_auth `test_token_needs_the_bff_secret`, roles from config |
| A08 integrity | Publish writes an audit row with the checksum. Test-set names are confined to the root (path traversal fixed) | api.py publish; testsets._dir | test_report_ui_api traversal tests; test_auth publish audit |
| A09 logging | JSON logs with request id. Redaction of Authorization/keys/tokens/emails/phones/cards/sex/race. Audit table for sign-in, review, edit, fork, publish, run, release, keys and every denial | common/security.py; evalcore/auth.py `audit` | test_security `test_no_secret_values_in_logs_or_responses`, 8 redaction cases; test_auth audit rows |
| A10 errors | Generic `{error, request_id}` for every 5xx, crashes included; details only in the log; 5xx bodies never echo provider text | common/security.py Guard | test_security `test_crash_is_a_generic_500_with_request_id` |
| LLM01 | Input guards (all 3 bots) and `<context>` labelled as data; OWASP attack cases drafted for the published sets | scripts/testsets/draft_owasp_llm.py | test_output_leaks `test_indirect_injection_in_a_retrieved_chunk_is_delimited_as_data`; drafts awaiting human review (§9) |
| LLM02 / LLM07 | Output leak check on rag, chat and assistant: system-prompt text (instruction part only), configured secret values, key/token shapes, internal URLs → refusal | common/leaks.py | test_output_leaks (rag), chat endpoint leak tests, assistant test_tool_schemas |
| LLM05 | As A05 XSS. Citations come from the structured array; zod validates every API response | web/components/plugins/rag | plugins.test.tsx |
| LLM06 | Three tools only (closed dispatch); argument schemas per tool; unknown ML fields refused before any HTTP call | apps/assistant/assistant/tools.py | test_tool_schemas (9 cases) |
| LLM10 | Rate limits per IP and credential (LLM paths stricter, internal callers separate); daily token budget in every LLM client → 429; bounded bodies and messages; playground limited per user and IP | common/security.py, llm_budget.py, bounds.py; web/lib/assistant.ts | test_security rate-limit and budget tests; chat `test_daily_token_budget_exhausted_is_429_without_calling_the_llm` |

## 8. Scan results (local, 2026-12-01; the same commands run in CI)

| Tool | Scope | Result |
|---|---|---|
| pytest | whole repo | 1245 passed, 48 skipped, 0 failed |
| pip-audit | 6 services, each separately, Python 3.11 | 0 unreviewed. 7 advisories (10 entries) in `transformers` / `sentence-transformers` for rag_bot and chat_bot are **reviewed exceptions until 2027-03-01**. All need an attacker-controlled model file or repo; the services load one pinned model revision, baked into the image, with `HF_HUB_OFFLINE=1`. The fix is a major upgrade that changes embeddings and needs the evaluations re-run (scripts/security/pip_audit_exceptions.txt) |
| npm audit | web/ (`--audit-level=high`) | 0 vulnerabilities |
| bandit | evalcore, common, plugins, apps, scripts (`-ll`) | 0 medium/high. 38 low: subprocess use in scripts, seeded `random` in data scripts, asserts in offline scripts, and 2 false "hardcoded password" hits (`"bearer"`, and a status-order dict) |
| gitleaks | 88 commits, full history | 0 after review. 14 findings were all fake test secrets (tests that prove redaction) and sha256 cache keys in a saved fixture; allowlisted by path in .gitleaks.toml with the reason. The working-tree scan also flags Next's generated preview keys in gitignored `.next/` |
| Playwright + axe | 15 e2e tests, 11 pages, light and dark | 15/15 pass; 0 serious or critical axe violations |
| Lighthouse 13.6 | dashboard, run page, chart check page; mobile and desktop | Performance 100 · Accessibility 100 · Best practices 100 on all six (LCP 0.2–0.6 s, CLS 0) |
| OWASP ZAP baseline | frontend :3791 and API :8791 (seeded stack) | **0 FAIL, 0 WARN** after the fixes below. Frontend: 65 pass, 3 documented ignores. API: 66 pass, 2 documented ignores (.zap/*-rules.tsv) |

ZAP findings at medium or above, and what was done:
- **CSP `style-src 'unsafe-inline'` (medium):**
  - Frontend: **fixed**. `<style>` elements need the nonce; only style attributes are
    inline (`style-src-attr`). The e2e CSP test covers the chart page.
  - API: **documented**. It applies to the legacy Jinja pages' inline `<style>` block only.
    Templates are autoescaped and `script-src` has no inline, so style injection cannot run
    script. The Next.js frontend replaces these pages.
- **Absence of anti-CSRF tokens (medium):** **documented false positive.** The flagged forms
  are the sign-in/out Server Actions: Next checks the Origin and Auth.js carries its own CSRF
  token. Writes go through `/api/review`, which refuses cross-origin requests (e2e-tested),
  and the session cookie is SameSite=Lax.
- **COEP / CORP missing (low):** fixed on both services.

Bugs these scans and tests found in the new code, all fixed:
- an axe WCAG 2.5.3 label/name mismatch (review buttons);
- charts focusable inside `aria-hidden` (now `inert`);
- links distinguishable by colour only (WCAG 1.4.1);
- run-page heading order (Lighthouse);
- a missing favicon (console 404).

## 9. Open items and limits (not done, or not done everywhere)

- **The OWASP attack cases are drafts, not yet published:** 3 in rag/policies, 2 in
  chat/banking, 2 in assistant/journeys. They are `source: llm`, so publishing needs a person
  to approve each one. Do that in the review queue (`/testsets/<name>/review`) or with
  `evalcore testset review`, then publish v2 and re-run the evaluations.
- **Rate limits and the token budget are in memory, per process.**
  - On Render (one instance per service) that is per service.
  - On Vercel the playground limit is per function instance. Add a Vercel WAF rate-limit
    rule on `/api/assistant/*` for a platform-wide limit.
  - A restart resets the daily budget.
- **DNS rebinding:** targets are resolved and checked when the run is requested. The connect
  happens later in the plugin's HTTP client, so a short rebinding window remains. The
  allowlist (only named hosts) is the main control.
- **Review writes on Render go to the container's disk.** Published sets are files, and
  Render's disk is ephemeral. Run the review flow locally, or on a persistent disk, and commit
  the result. Git history (plus CODEOWNERS on `testsets/`) is the durable record.
- **The CLI acts with local file and database access.** `evalcore testset review --by` is
  trusted the same way the files are; repo access is the control there. CLI actions are
  audited as `cli:<user>` when a database is configured.
- **next-auth 5.0.0-beta.32:** Auth.js v5 is the only line that supports Next 16. It is
  pinned exactly; Dependabot raises updates.
- **Indirect injection inside the policy corpus** is tested at the prompt level, not as a
  test-set case, because the corpus is pinned.

### Milestone review (core-guardian + test-author), fixed

core-guardian found three must-fix issues in steps 3–6, all fixed with tests in
tests/test_outbound.py:
- **F1, privilege escalation.**
  - The problem: the chat connector sent `os.environ[api_key_env]` to the target, and a
    runner chooses the target URL. `?api_key_env=EVAL_JWT_SECRET` therefore leaked the JWT
    secret, which means forged admin tokens.
  - The fix (`common/outbound.py`): names in NEVER_SEND, and any `EVAL_*` / `AUTH_*` name,
    are always refused. Other names must be listed in `EVAL_TARGET_KEY_ENVS`; when that is
    unset, dev accepts `*_API_KEY` names and prod accepts none.
- **F2: the internal service key went to every target**, third parties included. It is now
  sent only to hosts listed exactly in `EVAL_INTERNAL_HOSTS`.
- **F3: the SSRF wildcard crossed dots.** It used fnmatch, so `https://*.onrender.com`
  admitted any Render tenant. `*` is now exactly one leftmost label, too-broad entries are
  refused when the config loads, and the Blueprint recommends exact hosts.

Warnings fixed:
- **W1:** a bad port now gives a 400, not a 500.
- **W2:** credential-looking query parameters (header, token, secret, password, key,
  `api_key`) are refused in API target URLs, so they never reach `Run.target_url` or the audit
  log.
- **W3:** rate-limit keys are pruned and capped.
- **W4:** the LLM limit applies to POST requests only.
- **W5:** evalcore requires `LLM_DAILY_TOKEN_BUDGET` in prod, and the chat plugin's simulated
  user and judge are budgeted.
- **W7:** a refused edit no longer leaves a fork behind.
- **W8:** an architecture test ensures `common/` never imports evalcore, plugins or apps.
- **W10 (part):** NAT64 / 6to4 / IPv4-mapped addresses are checked against the IPv4 address
  they carry; site-local `fec0::/10` is refused; in dev, a wildcard never vouches for a
  loopback or private address.

test-author's 162 adversarial cases (tests/test_security_adversarial.py) found 9 bugs, all
fixed:
- a malformed port crashed the SSRF check, which made `POST /runs` return 500;
- a request id with a trailing newline was accepted;
- a non-ASCII BFF secret raised `TypeError`;
- IPv6 URLs crashed the leak check;
- trailing-dot internal hosts were not flagged;
- leak windows stepped by 20, missing some 60–79-character quotes;
- `charge()` could raise on odd input;
- a wildcard rule vouched for loopback in dev.

Accepted, recorded here:
- **W6:** `POST /runs` runs synchronously in the request. Only runners can start one; a job
  queue is future work.
- **W9:** JWTs cannot be revoked one by one. A role removed from config takes effect within
  the 15-minute TTL.
- **W11:** Guard's 401/413/429 replies carry no CORS headers. Browsers never call evalcore
  directly (the BFF does), so this is cosmetic.
- **A reviewer may edit a case and then approve it themselves.** There is no second-reviewer
  rule; the audit log shows both actions.

## 10. Assumptions (written with the threat model)

- "Current edition" means OWASP Top 10:**2025** and LLM Top 10 **2025**, the latest
  published when this was written.
- Review and publish will be exposed over HTTP for the review queue (S2/S3). Until then, the
  CLI path counts as a reviewer action and must present a reviewer API key.
- API keys are random with ≥ 256 bits of entropy, so a salted sha256 (as the brief specifies)
  is adequate. A slow KDF protects low-entropy secrets, not random keys.
- The assistant's `RAG_URL`/`CHAT_URL`/`ML_URL` come from env (operator-controlled), so they
  are not user SSRF sinks. They are still covered by timeouts and the internal service key.
- "Public read access for reports" is on for the demo. Reports contain test inputs and target
  outputs, but no secrets or real PII (synthetic and public datasets).
