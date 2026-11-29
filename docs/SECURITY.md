# SECURITY.md: threat model and controls

Status: **Step 1 (threat model) only.** Nothing below is implemented unless the "Current state"
column says so. Each planned control is tagged with the hardening step that delivers it
(S2 frontend, S3 auth, S4 API hardening, S5 LLM controls, S6 scans). Steps 3–6 update this file
with the final state and the scan results.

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

## 6. Assumptions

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
