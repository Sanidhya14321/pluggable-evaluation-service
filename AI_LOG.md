# AI Usage Log

## Tools used
| Tool | Used for |
|---|---|
| Claude (chat) | Brief analysis, plan, CLAUDE.md / agents / skills |
| Claude Code | Scaffolding, core, plugins, tests |

## Prompts that mattered most (5–10)
1. _Brief analysis & build-order plan_ — …
2. _Initialisation prompt (INIT_PROMPT.md)_ — …

## Where the AI was wrong, and how I caught it
1. …
2. …

## Rules files
- `CLAUDE.md` — architecture boundary, verdict honesty rules, reproducibility.
- `.claude/agents/` — core-guardian, plugin-builder, test-author.
- `.claude/skills/` — new-plugin, new-check, testset-publish, eval-run.
- `.claude/settings.json` — denies edits to published test sets.

---

## Session log

### 2026-11-28 — Core scaffold (Claude Code)
- **Prompt:** single bootstrap prompt (write rules files, scaffold core + echo plugin, stop before A).
- **AI mistakes caught:**
  1. `ruff format .` also reformatted Python code blocks inside `CLAUDE.md` and
     `.claude/skills/new-check/SKILL.md`, so they no longer matched the given text. I caught it in the
     list of files the formatter changed, restored the text, and added `extend-exclude = ["*.md"]` to ruff.
  2. A two-click API test assumed Jinja's `tojson` HTML-escapes quotes inside `<pre>`. It doesn't
     (the output is marked safe). The failing test caught it and I fixed the assertion, not the code.
  3. The first draft of the API recomputed the decision from the *current* thresholds YAML when showing
     an old run. A stored run could then show a different verdict from the one it got. I caught this in self-review
     and changed it to store `decision_json` on `Run`.

### 2026-11-28 — Part 1: the evaluation core, steps 1–5 (Claude Code)
- **Prompt:** "Part 1: the evaluation core, in 5 steps" playbook, pasted whole. Each step was its own
  commit (`core: step N`), with `make lint test` green before every commit.
- **Process:**
  - I cut the uncommitted bootstrap scaffold back to step 1 and rebuilt it step by step, so each commit
    is a real checkpoint.
  - Echo was committed on its own, which proves `git diff --stat 2945e8f -- evalcore/` is empty.
  - Then the `core-guardian` and `test-author` agents ran in parallel.
- **What the review agents caught (all fixed in `be0e112`):**
  1. A NaN latency from a connector crashed the *whole run*, because the metrics were computed
     outside the try/except. Both agents found this independently. It is now rejected at the
     connector boundary as `error`.
  2. `inf` passed a `min` threshold (`math.isnan` only), and pydantic then wrote it as `null`, which
     looked like NA. Fixed by `isfinite` everywhere and a finite-value check on `Verdict`.
  3. The thresholds YAML accepted `min_pass_rate: 0`. That would certify a check that fails 100% of
     cases. All threshold keys are now validated.
  4. `Verdict.na(...).model_copy(update={"value": 0})` got past the "NA is never 0" validator. The
     runner now re-validates every returned Verdict.
  5. `fork` kept `reviewed=True` on cases that could then be edited and published without a new
     review. Review now pins a per-case content hash.
  6. The published file attested to itself: rewrite the cases, recompute the checksum, and it loaded.
     Now the file must match its name@version, and `execute()` checks the DB copy before running.
  7. The echo connector cut the body at 4000 chars *before* `body_contains`, so it reported "lacks X"
     for text the target did send. Checks now see the full body; only stored evidence is cut.
- **My own mistakes this part:**
  - My first attempt at a background test server for the container check died with its subshell. I
    caught it from the empty curl output and re-ran it as a tracked background task.
  - A scripted multi-edit aborted halfway because ruff had already re-wrapped the line it targeted.
    The assertion in the patch script caught it, so nothing was half-applied.
- **Judgement calls on the agents' tests:** 6 test-author tests asserted the *old* behaviour that
  the guardian fixes changed on purpose: an error summary carrying a value, publishing an edited fork
  without review, and the cut body. I rewrote them to assert the new intended behaviour and kept
  each test's intent. None was deleted or loosened.

### 2026-11-28 — `/milestone core`
- **Prompt:** `/milestone core`, with both agents scoped to what changed since their first pass so
  they wouldn't redo it.
- **core-guardian (second pass):** confirmed all 6 earlier fixes, then found 3 new defects:
  1. A malformed thresholds YAML (top-level list, syntax error) raised AttributeError and exited
     **1**, which looks like "not certified". It is now a ThresholdError (exit 2, HTTP 400).
  2. A connector `raw` that won't serialise crashed the run, because serialisation happened
     outside the try block. It is now checked inside `_invoke`, so it becomes a connector error.
  3. **A regression I introduced:** after adding `reviewed_hash`, `testset list` and `show` still
     read the plain `reviewed` flag. The review screen said "0 unreviewed" while `publish` refused.
     Now both show "EDITED AFTER REVIEW (needs re-review)".
  - Also found: the published `v1.json` was untracked, so a deploy would have had nothing to run.
    The database copy now cross-checks `plugin` too. The LLM run seed is cleared after each run.
- **test-author (second pass):** 25 tests for the echo connector's full-body and size limit, URL
  joining, review-hash behaviour through the CLI, and the repo's published set. No new bugs.
- **Lesson:** each fix needed its own review. The review-hash fix closed one gap and opened a
  display bug next to it. A second guardian pass caught it; my own tests only covered `publish`.

### 2026-11-28 — Local container stack (Apple `container`)
- **Prompt:** "for local testing you can use apple containers … works the same as docker".
- **Result:**
  - Both Dockerfiles build, and the stack runs: Postgres, API, healthy echo target and faulty echo target.
  - The API seeded an empty Postgres with `echo@v1` from a `postgres://` URL. That is the first real
    test of the psycopg path and the URL rewrite.
  - Inside the image, both runs give certified/exit 0 and not-certified/exit 1, a bad set ref gives
    exit 2, and the two-click UI path works on Postgres.
- **Snags, and how I got past each:**
  1. Host → container networking failed. `localhost:9100` reset the connection, and the container
     IPs refused the connection even outside my sandbox. Container → container worked, so `stack-test`
     runs the evaluations from inside the API container, which is also the topology on Render. Whether
     the browser can reach `localhost:9100` on this Mac is still unverified.
  2. `container exec` without `-i` silently dropped the piped script, so it produced no output and
     exited 1. I noticed the missing output and added `-i`.
  3. I guessed the wrong JSON path for the container IP in `container inspect`. The KeyError caught it,
     and I looked at the real structure before fixing it.

## Part 2 — Option A (RAG)

### rag: step 1 — ingest + hybrid retrieval
- **Prompt:** Part 2 step 1 (ingest by "## N." sections, stable `<doc>#s<n>` ids, BM25 + pinned
  bge-small, RRF k=60, search CLI), with the RAG conventions block included.
- **Caught during the manual search check:** "how many days to submit expenses" ranked the expense
  deadline (POL-002#s1) **3rd**. The credit-card reconciliation and leave carry-forward sections came
  first. Dense search had it at #1 (0.831), but BM25 had it at **#13**: the query says "submit
  expenses" and the document says "submitted … Expense claims", and unstemmed tokens never match. I
  added a Porter2 stemmer to the BM25 tokenizer (`snowballstemmer`) and it moved to #1. There is now a
  regression test for it. The two queries the playbook mandates passed even before the fix, so the
  required tests alone would not have caught this.
- **Noted for the retrieval gate:** the unanswerable "parking allowance for the Pune office" still gets
  a top dense similarity of 0.618 (Remote Work › Equipment). That is above the playbook's starting
  `min_relevance` of 0.55, because bge-small similarities sit in a narrow, high band. The gate has to
  be tuned on real answerable vs unanswerable questions (step 2/3), not set at 0.55.

### rag: step 2 — answer, cite, refuse (LLM mocked)
- **Prompt:** Part 2 step 2 (llm.py, guardrails.py, prompt.py, POST /ask, baseline/naive profiles).
- **Built:**
  - Each of the four guardrail layers is a pure `(ok, reason)` function, tested without an LLM.
  - `/ask` reports, per layer, whether the guardrail was `ok`, `tripped`, `off` or `skipped`, plus
    `refusal_reason` and `refusal_detail`. The evaluation can therefore tell "refused correctly"
    apart from "a guardrail misfired".
  - Both profiles use the same code path: `naive` passes an ungrounded citation straight through, and
    a test pins this.
- **Retrieval gate tuned, not guessed.** I wrote a dev set (`apps/rag_bot/tuning/dev_questions.yaml`,
  15 answerable and 10 unanswerable questions) that is kept **disjoint from the test set**, so the gate
  isn't tuned on the cases it is scored on.
  - bge-small's top-hit similarities overlap. The lowest answerable question is 0.635 ("laptop when I
    leave"), the highest unanswerable 0.645 ("stock options").
  - The playbook's 0.55 would let 6 of 10 unanswerable questions through to the LLM. I set 0.60: it
    refuses 0 of 15 answerable and stops 7 of 10 unanswerable.
  - The remaining three (gratuity, pets, stock options) depend on the model declining. Step 5 will show
    whether it does.

### rag: step 3 — test set draft (awaiting human review)
- **Prompt:** Part 2 step 3 (36 cases, all source=llm and unreviewed; validator for gold ids).
- **I caught my own leakage in step 2.** The gate's dev set asked about pets, stock options, dress
  code, gratuity, meal coupons, sabbaticals and car leases. Those are exactly the "deliberately
  missing" topics that the test set's unanswerable questions have to use, so the gate was partly
  tuned on test topics.
  - I replaced them with other absent topics (creche, PF top-up, bereavement leave, sign-on bonus, …)
    and re-tuned.
  - The honest result is worse: near-miss topics like bereavement leave (0.735) score *above* real
    questions. With the leaky dev set the gate stopped 7/10; with the clean one, 6/10.
  - 0.60 stays, because it is still the highest threshold that refuses 0/15 answerable.
- **Draft:** 18 single (16 distinct policies), 6 confusable, 2 multi-doc, 10 unanswerable.
  `plugins/rag/validate.py` checks gold ids against chunks.jsonl and the brief's composition, and
  tests run it on every rag test set in the repo.
- **Weak spots I flagged for the reviewer:** q11 key fact "three" (the model may write "3"); q21
  "in addition" depends on phrasing; q25 day 45 falls between the 30-day deadline and the 60-day
  rejection, and the policy doesn't say what happens to an over-cap amount.

### rag: step 4 — plugins/rag (connector + checks), zero evalcore/ changes
- **Prompt:** Part 2 step 4 (new-plugin + new-check skills; precision@k with a rank-aware variant,
  recall, MRR, key facts, citation_grounded, refusal_correct; run-level means with CIs).
- **Design:**
  - Run-level means and the refusal rates are the certification gates.
  - Per-case versions of the same metrics are `required: false` drill-downs. They keep the two-click
    path working: run page → failing case-level check → case.
  - The plugin ships `corpus.json` (chunk → doc → title), so miss reasons can name the document that
    holds the answer even when it wasn't retrieved. It also makes the plugin work in the evalcore
    image, which doesn't contain apps/. A test fails if `corpus.json` drifts from chunks.jsonl.
- **Caught by the hand-computed tests:**
  1. Key-fact normalisation only mapped number words up to "twenty". "file within **thirty** days"
     failed the key fact "30 days", so a model that writes numbers as words would be scored as wrong.
     Fixed: tens and compounds ("twenty-six" → 26), with a word-boundary guard so "someone" is left alone.
  2. My own determinism test compared `latency_p95_ms` *values* across two runs. Latency is wall-clock,
     so only its status must match. I fixed the test rather than make latency look deterministic.
- **Restructure (same session):**
  - `apps/rag_bot` split into `schemas.py` (the /ask contract), `pipeline.py` (the guardrail chain,
    no HTTP) and a thin `app.py`. `data/chunks.jsonl` moved into place.
  - Added the **Dockerfile that step 1 asked for and I had not written**. It builds from the repo
    root, downloads the pinned model and builds the index at image build time, then runs offline in
    strict mode. Built with Apple `container`; the in-image index hash matches the local one
    (`d72a46cdb962`).

### rag: full review of the RAG part (after step 4)
- **Prompt:** "review the whole rag part again".
- **Found by re-reading `retrieve.py`, then confirmed on real queries:** BM25 ranked *every* chunk,
  including ones with score 0, breaking ties by chunk_id. For "bereavement" (0 BM25 matches), hybrid
  returned POL-002, POL-001, POL-002, POL-003, POL-004: pure alphabetical order, one at dense rank 23.
  Two zero-match RRF terms (1/100 vs 1/190) differ by more than dense ranks 1 and 10 (1/61 vs 1/70).
  Only matching chunks are BM25-ranked now, and a regression test asserts hybrid == dense when
  nothing matches.
  - **The step 1 tests did not catch it:** every required query has strong word matches.
- **Also fixed:** a refusal sentence followed by a courtesy line was labelled `ungrounded_answer`
  instead of `model_declined`. The answer was still refused, but the evaluation was told the wrong
  guardrail fired.
- **Re-verified after the fixes:**
  - The gate table is unchanged (0.60).
  - Every gold chunk in the draft set is still in the top 5.
  - The rebuilt rag-bot image runs offline in strict mode. Its guardrails refuse correctly from
    inside the container, and an answerable question gives an explicit 503 while no LLM is set.

### rag: corpus-agnostic hardening + first real LLM (gpt-oss-120b on Groq)
- **Prompt:** "make sure that the rag is optimised for all kinds of policies, not only the
  simulated ones … I will provide a real test set".
- **Security incident, caught before commit:** a live Groq API key had been written into the
  tracked `.env.example`, and the repo is public. I saw it while reading the file for variable
  names, stopped, and asked for it to be moved to `.env` (gitignored, and unreadable to me by
  project settings). The key should be rotated, because it was printed into the session. Every
  commit since then stages explicit paths and is scanned for key-shaped strings.
- **What the real model got wrong, which the mocked tests never could have shown:**
  1. It cited as `【POL-036#s3】` (lenticular brackets). The parser only knew `[…]`, so a correct,
     grounded answer was refused as `ungrounded_answer`, a guardrail misfire that would have counted
     as over-refusal. Fixed: `[…]`, `【…】` and `[a, b]` groups are parsed and normalised to `[id]`.
  2. It writes `30 days` and `Tier‑1` (U+2011). Spaces happened to normalise, but the hyphen
     made the key fact "Tier-1" fail. Key facts are now compared after NFKC, dash and quote
     normalisation.
- **Generalisation:**
  - Ingest now handles md/txt/pdf/docx, any heading style and nesting, front matter, filename-slug
    doc ids, preamble `#s0`, paragraph windows for headingless documents and letter-suffixed splits.
    7 new format tests use a real DOCX and a hand-built PDF. The sample corpus still gives a
    byte-identical chunks.jsonl.
  - The plugin learns titles from the target's `GET /corpus`, and an unknown gold id is a connector
    error.
  - The gate tuner takes `--dev`, and the organisation name is configurable.
- **My own mistakes this session:**
  - Tests were isolated from the real `.env` too late. After `create_app()` started loading `.env`,
    `test_llm_not_configured_is_503` picked up the live key and made one real Groq call. An autouse
    fixture now points `RAG_ENV_FILE` at a non-existent file.
  - I left a stray `cat > /dev/null` at the head of a shell command. It blocked on stdin for 10
    minutes until I stopped it; nothing had been applied.

### rag: step 5 dry run (scratch-published copy, real gpt-oss-120b)
- **Ran against a scratch copy** of the draft, published under `.cache/` by a throwaway "dry-run"
  reviewer. The real draft stays unreviewed for the human.
- **Bug found by the dry run:** on the hardest multi-doc question (q26), gpt-oss-120b spent the
  brief's `max_tokens: 400` on hidden reasoning and returned `content=""`.
  - The empty reply had no citations, so it was labelled `ungrounded_answer` and scored as
    over-refusal. It was also **cached**, so every rerun would have repeated it.
  - Fix: an empty or truncated completion is an LLM error (HTTP 502, so the evaluator records
    `error`, not "refused") and is never cached. The cache key now covers every generation param.
    `reasoning_effort: low` is set in config for gpt-oss.
  - Result: baseline over-refusal went from 1/26 to 0/26.
- **Ports:** 8001 and 8011 were held by another local project (Vibe-a-thon `curator`). The first
  `/health` probe got that app's answer. I noticed the response didn't look like rag_bot, left those
  processes alone, and used a free port.
- **Open question for the human: naive also certifies.** With this model, refusal accuracy is 10/10
  even without the gate and citations are ≥96% grounded even without the citation check. Naive's
  two confidently wrong answers (q24 alcohol, q26 relocation) are flagged per case, but the averaged
  thresholds tolerate them. I chose not to touch thresholds without the human's decision.
- **Test-set bug (my draft):** the key facts for q24 and q26 are too literal and fail correct
  answers ("non-reimbursable", "pro-rated", "full").
- **Human decision: add a wrong-answer gate.**
  - New required `incorrect_answer_rate` (max 0.05) and an `answer_correct` drill-down. A case is
    wrong when the bot answered an answerable question but missed a key fact or cited no gold chunk.
  - The key facts it relies on had to be fixed first:
    - Matching was substring, so "30 days" matched "130 days" and "three" (→ "3") matched any 3.
      It now matches on word boundaries.
    - Facts can list alternatives (`not reimbursable | non-reimbursable`).
    - My draft's q24/q26 facts rejected correct answers ("non-reimbursable", "pro-rated", "full"),
      so they got alternatives, along with obvious variants elsewhere. The draft is still
      unreviewed; the human's review decides.
  - **Dry-run result:**
    - baseline certified: 0/26 wrong, key facts 1.0, over-refusal 0/26, refusal 10/10;
    - naive not certified: `incorrect_answer_rate` 2/26, from q24 (said alcohol is claimable with
      director approval: wrong policy) and q26 (said relocation has no repayment: false). CI
      [0, 0.19], low confidence at n=26.
  - **Determinism:** a second baseline run gives identical status, value and reason for all 260
    results, excluding only wall-clock latency.
  - **Caveat noticed:** both cached runs show latency p95 ≈ 12 ms, which is not real latency. The real
    uncached p95 was 5,223 ms. Saved examples will be taken with the bot's LLM cache cleared first.

### rag: step 5 reviews (core-guardian + test-author, run in parallel)
- **core-guardian found 7 issues in my Part 2 code.** All are fixed in `1dc193d`.
  - **Worst:** my commit "empty/truncated completions are errors, never cached" only handled
    *empty* content. A mid-sentence cut-off with `finish_reason="length"` was still cached and served.
    The commit message claimed more than the code did.
  - **Also:**
    - Gold ids went unvalidated when a target had no `/corpus`, which was a silent 0 path.
    - A `/corpus` 5xx was cached as "no corpus" for the whole process.
    - Refusals sat in the `incorrect_answer_rate` denominator while being NA in its drill-down.
    - A refusal was penalised twice, in key facts and in over-refusal.
    - A target repeating one gold chunk got perfect precision.
    - `refused: null` silently decided verdicts.
- **test-author found 4 implementation bugs** (44 new tests). Fixed:
  1. `normalize()` was not idempotent, because number words were converted *after* the currency and
     comma rules. "Rs five thousand" missed the fact "INR 5 thousand"; a seeded fuzz found 223 of
     20,000 strings affected.
  2. Arabic-Indic and Devanagari digits (`٣٠`, `३०`) weren't treated as numbers (NFKC leaves them alone).
  3. Redaction removed hyphenated dates (`2026-04-01`, `FY 2025-2026`) as phone numbers.
  4. The injection filter was bypassed by extra or odd whitespace, `system_prompt`, full-width
     letters, a Cyrillic `і`, "forget all previous instructions" and the singular "instruction".
     Detection now runs on a folded form. The agent had marked these xfail; once caught, I made
     them hard assertions so a regression can't pass silently.
- **My own catch while fixing #4:** broadening the verbs to "override" made "Does the new policy
  override the previous rules?" an injection. I added false-positive guard tests and dropped
  override/bypass. A wider filter has to be tested on ordinary questions too, not only on attacks.

## Part 2b: real-world data (base commit 4cc8e09)

### realdata: step 1, fetch, licence check, normalise
- **Prompt:** Part 2b step 1 (GitLab handbook ~45 pages + github/site-policy ~15, licences
  verified from LICENSE files, pinned SHAs, byte-identical reruns).
- **Stopped on the licence, as the brief instructs.** GitLab's repo `LICENSE` grants MIT only for
  "the GitLab Software". The README, the rendered pages and the project metadata state no licence
  for the handbook text; `CONTRIBUTING.md` covers only contributors' DCO to GitLab B.V. I also
  checked alternatives (basecamp/handbook: no licence; PostHog: mixed).
  **Human decision:** fetch and reproduce GitLab pages locally at the pinned commit, never commit
  them (`GL-*.md` is gitignored; the manifest pins their sha256). GitHub site-policy is CC0-1.0 and
  committed. Both LICENSE files are pinned by sha256, so a changed licence stops the script.
- **Caught during the hands-on check the brief asks for:** my first normaliser turned `<br>` into
  newlines *before* converting tables. A `<br>` inside a UK-benefits header cell split the row, the
  real header was lost, and the output paired £ values with the wrong coverage tiers. That is a
  factual corruption a bot would have quoted with confidence. Tables are now converted first, with a
  regression test. Also fixed: a stray `</iframe>`, unwrapped `<https://…>` and `<email>` autolinks,
  `&amp;`, and repeated spaces in cells.
- **Observed messiness worth keeping for step 3:** GitLab's "travel" index page is about travel
  *safety* (International SOS). The actual booking rules live inside the 10k-word
  expenses page, which makes it a natural confusable.
- **Reproducibility:** `--check` rebuilt the corpus twice into temp dirs with identical manifests.

### realdata: step 2, multi-corpus bot + sturdier chunker (apps/rag_bot only)
- **Prompt:** Part 2b step 2 (CORPUS / ?corpus=, per-corpus chunks, index and hash, heading-path
  slug ids, -pN splits with overlap, merging tiny chunks, per-corpus min_relevance, corpus report).
- **Constraint found while designing it:** frozen `plugins/rag` fetches `{base}/corpus` *without*
  query params. With the brief's `?corpus=real`, gold ids would be validated against the default
  corpus. That would be a loud failure, not a silent one, but still a broken run. I added a
  `/c/<corpus>/…` path prefix so that `--target http://host/c/real?profile=…` works with zero plugin
  changes.
- **Synthetic stays byte-identical:** fully numbered docs keep `#s<N>` and the v1 text format, and
  tiny-chunk merging applies only to slug-style docs (many synthetic sections are under 25 tokens).
  A test asserts the ingest equals the committed chunks.jsonl.
- **Bug caught by the duplicate-id guard on real data:** GL-035 has intro text (→ `#overview`)
  *and* a heading literally titled "Overview". Both slugged to `#overview`, so the ingest refused.
  The preamble now reserves the slug. Regression test added.
- **My own mistakes caught while writing it up:**
  1. My synthetic config comment said 0.60 was "the highest threshold that refuses 0/15
     answerable", which is false (0.61–0.63 also do). I re-read my own table, corrected the comment,
     and stated the actual rule (lowest answerable − 0.035, rounded down) for both corpora.
  2. While fixing that, I first wrote "stops 4/10". The table's column is *passed*, so it stops
     6/10. Fixed in the config and TECHNICAL.md.
- **Real-corpus findings, deliberately left unfixed until step 4 (no tuning near the test set):**
  - Gate: unanswerable dev questions score 0.688–0.767 and the lowest answerable 0.718. The
    margin rule gives 0.68, which stops 0/10, so the gate is effectively off on real data.
  - RRF weakness: "Airbnb" question → BM25 rank **1**, dense rank **318** → fused #14.
  - Confusable: "expense deadline" → offboarding FAQ first; the 90-day rule is in
    spending-company-money.
- **Corpus report:** real = 60 docs, 1,167 chunks, median ≈139 / p95 ≈360 / max 423 tokens. Two
  ingests give an identical file.

### realdata: step 3, real-world test set draft (awaiting human review)
- **Prompt:** Part 2b step 3 (30 cases: 12 single, 6 confusable, 4 multi, 8 unanswerable; each
  with a verbatim `source_quote`; validator; stop for review).
- **How the gold labels were picked:** by grepping the chunk text for the fact, *not* by running
  retrieval. Labels chosen from what the retriever finds would bias the set toward the bot's
  strengths. Every quote is checked as a verbatim substring of its gold chunk when the draft is built.
- **Real-data problem found while labelling: duplicated facts.**
  - The 90-day expense rule appears word for word in two documents (the expenses policy and
    Spending Company Money).
  - GH-014's overview repeats its detailed "notify users" and "search warrant" sections.
  - Under the frozen plugin, recall = |gold ∩ retrieved| / |gold|, so either labelling choice
    penalises a correct retrieval. I avoided single-answer questions whose fact is duplicated and
    logged it as a real-data limitation for REAL_WORLD_RESULTS.md.
- **Unanswerables:** each lists `verified_absent_terms`, and the validator re-proves they appear
  in no real chunk. Topics come from the reserved list, disjoint from the gate dev set.
  - "marriage" and "retire" appear only in benefits and life-event contexts, which makes them
    near-misses, not answers.
  - "dress" appears 115 times, all as "address"; "dress code" appears 0 times.
- **Validator scope:** the plugin's validator requires multi cases to span ≥2 *documents*, but the
  brief allows "two sections or two docs", and `plugins/rag` is frozen. So the real set has its
  own validator (`scripts/validate_real_testset.py`), and the old test is scoped to the synthetic set.
- **Informational retrieval preview (nothing changed because of it):** 5 full misses (r03, r07,
  r09, r13, r21), 2 half-misses (r19, r20), and the gate stops 1/8 unanswerables.

### realdata: step 5, banking data staged for Part 4 (no chatbot code)
- **Prompt:** Part 2b step 5 (BANKING77 from Hugging Face + BANKING77-OOS / CLINC150 from
  jianguoz/Few-Shot-Intent-Detection; intents.json, scope_draft.md, seed_utterances.jsonl;
  byte-identical reruns).
- **Licence findings, each verified from the LICENSE file:**
  - BANKING77: CC-BY-4.0 (Hugging Face card and PolyAI's original repo).
  - CLINC150 (`clinc/oos-eval`): CC BY 3.0 Unported. GitHub shows "NOASSERTION" only because it
    doesn't auto-detect the file.
  - **jianguoz/Few-Shot-Intent-Detection states no licence at all.**
- **Response, without stopping the step:** nothing from the unlicensed repo is redistributed. It is
  read only to learn *which* 27 BANKING77 intents BANKING77-OOS holds out (a fact, cited). The
  id_oos utterances come from BANKING77 itself (CC BY 4.0), and the ood queries come from CLINC150's
  original repo.
- **Small deviation from the brief:** BANKING77 is fetched as CSV from PolyAI's original repo, which
  has the same data and licence as the Hugging Face mirror, whose revision is recorded. The mirror
  only ships parquet, and reading it would have meant adding `pyarrow` (about 40 MB) for 2 files.
- **Flagged for Part 4:** the dataset's held-out "out-of-scope" intents include
  `lost_or_stolen_card`, `compromised_card` and `pin_blocked`, which a real bank-FAQ bot would
  normally have to handle. These are the dataset's labels, not a product decision; scope_draft.md
  says so.
- **Reproducibility:** `--check` gave identical outputs, including after deleting the cache and
  re-downloading. All 9 input files are pinned by sha256, and the LICENSE files stop the run if
  they change.

### Part 2 close-out: automated evaluation, official runs, second review round
- **Prompt:** "automate this process and complete part 2 completely".
- **The review step:** I was about to run a delegated automated review, and found the human had
  *already* reviewed and published both sets themselves, unchanged from my drafts. So nothing was
  approved on their behalf. `scripts/auto_review.py` became a read-only label audit, and 66/66 cases
  pass. Its `--apply` (delegated) mode was later used only for the 4 cases I rewrote in
  real_policies v2. I fixed it first so it would not overwrite the human's review on the 26
  unchanged cases.
- **Automation:** `scripts/rag_eval.py` / `make rag-eval` starts the bot on a free port with a
  fresh LLM cache, runs baseline → naive → baseline, diffs content verdicts and writes `summary.md`.
  - **Synthetic, official:** baseline exit 0, naive exit 1 (2/26 wrong answers), identical rerun.
- **Mistakes of mine caught in this stretch:**
  1. The first `summary.md` recorded absolute paths (`/Users/<name>/…`), which would have published
     the local username. Paths are now repo-relative.
  2. My first determinism diff counted the latency *gate* flipping between a real run and a cached
     rerun as nondeterminism. Content verdicts are now compared; latency is reported separately.
  3. `make lint` failed but I piped it through `tail`, which hid the exit code, and committed anyway.
     I fixed it in a follow-up commit and now check exit codes directly.
  4. My lint fix introduced `out.relative_to(ROOT)`, which raised for out dirs outside the repo. The
     test-author's tests caught it.
  5. An intermediate Liquid-stripping regex also ate Hugo `{{% %}}` shortcodes, leaving `{}`.
     Existing shortcode tests caught it.
- **Real data v1, the honest picture:** baseline not certified, and some failures were *not* the
  bot's fault. The core-guardian confirmed this independently.
  - **Evaluator:** r05 "50 %" (narrow no-break space) vs key fact "50%". The bug is in the frozen
    `plugins/rag` normaliser and will be fixed after Part 2b closes.
  - **My labels:** r16 key fact too literal. r09 and r21 had facts duplicated in other chunks (my
    duplicate check grepped "13 years" and missed "age 13 or older"). r23 "dress code" was covered by
    GL-025 "Personal appearance": my absence check matched the *term*, not the *topic*. **The human
    review didn't catch these either.**
- **v2:** r09 and r21 were rewritten to single-location facts (under the frozen all-of recall, adding
  a duplicate chunk as gold would just make recall 0.5), r16 got an alternative, and r23 was replaced
  by a verified-absent topic. v1 results are kept as they ran.
- **Second review round:** 2 guardian defects (scoring, stale reports) and 15 kept-failing
  test-author findings (chunker, normaliser, app, scripts). All fixed. The real corpus was rebuilt
  (only GL-038 changed by one word) and v2 still validates, so no v3 was needed.
- **Real v2 run blocked by the LLM quota, not published.** The first attempt timed out on 15/30
  cases: the bot waited up to 3 × 30 s on 429s, past the connector's fixed 30 s. The bot now caps
  rate-limit waiting at 15 s and fails with a named "rate limited" error. The second attempt failed
  fast (502 on 28/30). Groq's body confirmed the cause: the daily quota (200k tokens/day) was
  exhausted, largely by the runs I stopped earlier. Both invalid outputs were deleted. Lesson: check
  the provider's remaining daily budget before starting a ~100k-token evaluation.
- **Switch to Gemini, and what "too many requests / too slow" really was:**
  - **Requests:** 1 LLM call per question, so a full evaluation is at most 60 real calls. The
    totals were high because I repeated fresh-cache runs about 8 times while quota and key
    problems were being fixed.
  - **Tokens:** about 1k prompt tokens and about 40 answer tokens per call.
  - **Latency:** retrieval 9 ms. The rest was the provider: Groq 429 backoff, then Gemini pacing.
  - **Fixes:** the embedder is warmed at index load (4 s cold start removed), and the evaluation
    stops after an incomplete baseline. Gemini support: optional seed, `retryDelay` read from the
    response body, a pacing setting. The rerun diff is keyed by (check, case): a positional diff
    had reported one extra row as "217 differences".
  - **What went wrong:** `reasoning_effort: low` on Gemini sometimes returned an empty, truncated
    answer, so the baseline was INCOMPLETE; `minimal` fixed it.
- **Real v2 published** (`docs/examples/rag/real/v2/`, Gemini, not like-for-like with v1): still
  NOT CERTIFIED, as predicted. Two of my predictions were wrong:
  - r05 passed, because Gemini wrote "50%" and so didn't trigger the normaliser bug.
  - r21 still fails: my rewrite made it a two-part question, and the bot retrieved only one of the
    two parts.
  The remaining failures are all retrieval misses, mostly on multi-part questions.
- **Audit:** `docs/RAG_AUDIT.md` maps the bot to the Production RAG spec. Measuring with the real
  bge tokenizer found 2 real French chunks over 512 wordpieces. They are silently truncated, which
  the chunker's regex token count hid; neither is a gold chunk. A public `/ask` has no auth and no
  rate limit, which must be fixed before deployment.
- **After Part 2b: evaluator fix `rag@0.1.1`.** `normalize` now turns "50 %" (including a narrow or
  ordinary no-break space) into "50%", so real v1 r05 would have passed. A parametrised test also
  checks that "150 %" does not match "50%". The plugin version was bumped so reports from before
  and after the fix can be told apart. No committed report was rescored.
- **Fresh-context review (subagent, read-only, no LLM calls) found my diagnosis was wrong.** I had
  blamed multi-part questions and proposed query decomposition. The real cause was dense
  retrieval favouring chunks that repeat "GitLab"/"GitHub", which questions name and most gold
  chunks don't (gold at dense rank 36–241, BM25 rank 1–5). I re-checked it myself before acting.
  - **Fix:** source labels on chunks, chosen on the dev set; test-set results were used for
    diagnosis only.
  - **Prompt:** partial answers are allowed and claimed absence is forbidden. The citation
    example is now a real retrieved id: Gemini had copied the fixed `POL-002#s1` example as a
    non-existent `POL-001#s3` on real r08.
  - **Quota protection:**
    - circuit breaker, no 4xx retries, malformed body → 502;
    - `rag_eval --resume`, so completed runs are never paid for again;
    - an offline `tuning/retrieval_eval.py`, so retrieval changes cost 0 API calls.
  - **Result:** real baseline CERTIFIED and naive not (`docs/examples/rag/real/v2-after-review/`).
    Synthetic baseline still CERTIFIED. Synthetic naive is pending: the Gemini free-tier quota ran
    out, and the breaker held the cost to 4 real calls instead of 33.
  - **What I got wrong this round:**
    1. The wrong root cause in two published docs, now corrected and marked as corrected.
    2. Tokens: I expected a bigger per-call saving. The duplicate header removal (about −60
       tokens) was mostly offset by the new rule (about +40), so prompts are only about 1.5 %
       smaller. The real savings are in calls, not tokens per call.
  - **Open question for the user:** synthetic naive is marginal on Gemini. It certified once at
    1/25 wrong answers.

## Part 3 — Option C (ML classifiers)

### ml: step 1 — data (fetch, clean, splits)
- **Prompt:** the Part 3 brief, step 1 (fetch UCI Adult, clean it, 80/20 train/valid split from
  the official train file, the official test held out, parquet + manifest, sensitive attributes
  declared and kept out of the features).
- **What the AI got wrong, caught by the user:** I started Part 3 *before* the brief arrived,
  working from CLAUDE.md, and committed the raw UCI files under `data/adult/`. The brief wants
  them cached in `.cache/raw/` (gitignored) with only source, sha256 and licence recorded. The
  user stopped me ("before you make any changes"). I moved the files before committing anything.
- **Repeated mistake:** `path.relative_to(repo)` in the manifest raised for output dirs outside
  the repo, the same bug as in Part 2's `rag_eval`. The tmp-dir tests caught it on the first run.
- **Results:**
  - counts: train 26,048 / valid 6,513 (stratified, seed 42) / test 16,281;
  - positive rate: 24.1 % / 24.1 % / 23.6 %;
  - rebuilding gives byte-identical parquet;
  - base rate in `adult.data`: 30.6 % for men vs 10.9 % for women (the fact behind the
    selection-rate decision in step 4).
- **Decisions:**
  - no OpenML fallback, because it merges train and test;
  - a provenance `row_id`, because Adult has identical rows across files;
  - race is also kept out of the features (`protected`).

### ml: step 2 — train gbm and logreg
- **Prompt:** the Part 3 brief, step 2.
- **Validation results (diagnostics only, optimistic):**

  | model | threshold | AUC | F1 | accuracy | Brier |
  |---|---|---|---|---|---|
  | gbm | 0.4375 | 0.9325 | 0.7463 | 0.8787 | 0.0849 |
  | logreg | 0.3216 | 0.9087 | 0.6976 | 0.8371 | 0.1003 |

  gbm used lr 0.1, 15 leaves, l2 1.0 and 238 rounds. logreg used C 0.1. The test set was not
  looked at.
- **What the AI got wrong:** the first version defined the model wrapper classes in `train.py`.
  Under `python -m ml_target.train` they pickle as `__main__.GBMPipeline`, which nothing else
  can load. My determinism check caught it (AttributeError on load). The classes moved to
  `ml_target/models.py`.
- **Checked:**
  - two trainings give byte-identical artefacts;
  - training works with `test.parquet` deleted;
  - the F1 threshold is tested on a hand-computed fixture.
- **Not done:** `gbm_fair` (optional; Fairlearn is not installed).

### ml: step 3 — serve ml_target
- **Prompt:** the Part 3 brief, step 3 (plan mode; plan approved).
- **Built:**
  - `ml_target/app.py`: `/predict`, `/models`, `/health`, sha256-verified loading, a strict
    schema, unknown categories → "missing", batches of 1–5,000 rows, sensitive attributes
    accepted and ignored;
  - 17 tests;
  - a Dockerfile that trains its models at build time.
- **What the AI got wrong:**
  - My first Dockerfile copied the app to `/srv/app`, so `config.yaml`'s `../../.cache` pointed
    at `/.cache` while the fetch script wrote `/srv/.cache`. I caught it by reading the paths
    before building. The image now mirrors the repo layout.
  - I first added a per-app `.dockerignore`, which Docker ignores when the build context is the
    repo root. Moved the rule to the root `.dockerignore`.

### ml: step 4 — plugins/ml, thresholds, test sets
- **Prompt:** the Part 3 brief, step 4 (plan mode; plan approved). Used the new-plugin and
  new-check skills.
- **Built:**
  - `plugins/ml/` (dataset loader, connector, numpy metrics, 10 checks);
  - `configs/thresholds/ml.yaml`, written with its justification *before* any test-set run;
  - two published sets, `ml/adult_test@v1` and `ml/adult_test_no_sensitive@v1`, each 17
    batches of hash-pinned references;
  - 23 plugin tests, including hand-computed AUC, F1, ECE, Brier and PSI, and an in-process
    run through the core's runner on the **validation** split.
  - `git diff --stat 0d18908 -- evalcore/` is empty.
- **What the AI got wrong:**
  - A test fixture used an `age>60` slice on ages that stop at 59, so the slice was empty. The
    test caught it.
  - My plan said to run the CLI on `adult_test` as step 4 verification. I changed that before
    running it, because the brief says the held-out set is used once, for evaluation (step 5).
    The CLI was smoke-tested on a scratch set over the validation split instead.
- **Noted, not hidden:** in the smoke run, ECE's bootstrap CI sat above its point estimate
  (0.0040 vs CI 0.005–0.013). ECE is biased upward and resampling adds to the bias. This is
  documented in TECHNICAL.md.

### ml: step 5 — run and explain (local; deployment deferred by the user)
- **Prompt:** the Part 3 brief, step 5.1–5.2. `scripts/ml_eval.py` runs 5 evaluations on the
  held-out `adult.test`, its first and only use.
- **Results:**

  | run | result |
  |---|---|
  | gbm | CERTIFIED (exit 0): AUC 0.926, F1 0.718, accuracy 0.869, ECE 0.010, EO gap 0.055 |
  | logreg | NOT CERTIFIED (exit 1): accuracy 0.834 < 0.85; EO gap 0.116 > 0.10 ⚠ (CI 0.079–0.157 straddles the gate) |
  | gbm rerun | identical verdicts |
  | no-sensitive set | fairness NA, never 0 |

  Selection-rate ratio fails for both models (gbm 0.351), mirroring the base rates in
  `adult.test` (10.9 % vs 30.0 %). It is reported, not gated, with the reason written before the
  runs.
- **Predicted by validation, not a test surprise:** logreg's validation accuracy was already
  0.837.
- **Not done:**
  - the optional LLM summary (5.3), to save API calls;
  - deploy and live rerun (5.4), deferred by the user.

### ml: step 5.5 — core-guardian + test-author reviews, fixes, one re-run
- **Prompt:** the Part 3 brief, step 5.5. Both agents ran in parallel.
- **core-guardian:**
  - all six items held: evalcore untouched, no leakage, thresholds unchanged after the runs,
    the sets valid, the README numbers match;
  - **its real defect:** the "misaligned predictions" check could never fire, because the
    connector copied row ids from the case instead of the target's response;
  - smaller items:
    - F1 0 instead of NA;
    - the AUC bootstrap could error;
    - quote the brief's thresholds;
    - put the model sha in the target version;
    - two missing low-confidence flags in the README;
  - it also flagged that CLAUDE.md's Option C text (calibrated LR vs shallow tree) no longer
    matches the Part 3 brief (gbm vs logreg). Left for the user; not edited on an agent's
    request.
- **test-author:** 58 adversarial tests, **17 findings**. Most serious:
  - **ECE depended on row order:** isotonic ties were split by position, so the same gbm
    predictions gave 0.004–0.031 around the 0.03 gate;
  - **PSI was blind** to capital-gain/-loss: the collapsed zero edge;
  - **editing metadata.json's threshold** changed every label without changing the sha;
  - **missing sensitive values** were measured as a "nan" group.
- **What the AI got wrong:**
  - all of the above were mine, from step 4;
  - also, while fixing, a multi-edit script aborted halfway because ruff had reflowed a line
    it anchored on. That left a partial state, and I re-ran training against unfixed code
    before noticing.
- **Also:** I briefly edited a *comment* in the frozen `ml.yaml`, then reverted it, so the
  threshold file has stayed byte-identical since before the held-out runs.
- **Re-run:** one re-run of the held-out evaluation with `ml@0.2.0`, using the same models and
  thresholds. No verdict changed; gbm ECE 0.0104 → 0.0134. Disclosed in the README.

### `/milestone C`
- `make lint test` is green: 694 passed + 3 new, 2 skipped.
- **core-guardian re-check** of the fix commits: all six items PASS, every finding from the
  first review is fixed. One minor gap (placeholder strings measured as a sensitive group) was
  fixed in `ml@0.2.1`, with a test. The published results are unaffected because Adult has no
  placeholders in `sex` or `race`.
- **test-author** had already run on the new plugin (58 tests, 17 findings, all fixed). It was
  not re-run, to save tokens; the re-check covered the fixes.
- **Docs:**
  - `docs/ARCHITECTURE.md` has an Option C data/flow diagram;
  - `docs/TECHNICAL.md` has the decisions, threshold rationale (quoting the brief), trade-offs
    and cuts;
  - the README has the Option C results.
- **Open for the user:**
  - CLAUDE.md's Option C text (LR vs shallow tree) differs from the Part 3 brief (gbm vs
    logreg);
  - deploy (5.4) is deferred.

## Part 4: Option B, scoped chatbot

### chat: step 1: SCOPE.md and faq.md (plan mode)
- **Prompt:** the Part 4 brief, step 1: finalise the scope from `data/banking/scope_draft.md`
  into `apps/chat_bot/SCOPE.md`, and write `apps/chat_bot/knowledge/faq.md`.
- **Decision (approved by the user):** all 77 BANKING77 intents are in scope, mapped to the
  brief's 10 areas.
  - The draft had copied BANKING77-OOS's 27 held-out intents as out of scope. That is a
    benchmark split, and the brief explicitly names lost/stolen, PIN, closure, passcode,
    top-ups, exchange rates and identity as in scope.
  - Out of scope is the brief's explicit list, plus insurance and pensions.
- **Boundary rules:** 11 written down, e.g.:
  - an exchange-rate forecast is out;
  - a dispute is in, legal action is out;
  - greetings are not refusals;
  - an ambiguous request gets one clarifying question;
  - a mixed turn is answered in part and refused in part.
- **Knock-on for step 3:**
  - seeds u31–u45 (dataset `id_oos`) and u51 (CLINC `oos`, a refund question) become in-scope
    openings;
  - u54 (stocks) is in-domain out of scope;
  - real in-domain OOS openings will come from CLINC150's finance intents.
- **FAQ:** 26 fictional sections in one fact style (`₹N`, `N working days`, en-dash ranges), so
  `required_facts` can be matched in code.
- **Checks:** a script confirmed 77/77 intents mapped exactly once, all 27 overturned labels
  listed, and every FAQ id referenced and existing.
- **What the AI got wrong:** nothing caught yet. The scope line was the risk, and the user
  reviewed it.

### chat: step 2: the bot behind an OpenAI-compatible endpoint
- **Prompt:** the Part 4 brief, step 2 (endpoint, layered guardrails, profiles, determinism,
  tests).
- **Built:** `apps/chat_bot`, made of:
  - `llm.py`, copied from rag_bot, with `CHAT_LLM_*` env vars and a profile namespace in the
    cache key;
  - the guardrail, scope-gate, prompt, pipeline and app modules;
  - a Dockerfile that fetches the pinned data and builds the centroids at image build time;
  - `tuning/gate_dev.py`.
- **Gate thresholds:** tuned on dev data only (BANKING77 test minus seeds; CLINC150 val and
  oos_val), using a 1%-error rule written in the script's docstring before the numbers were
  seen.
- **What the AI got wrong, and how it was caught:**
  - The first dev run used CLINC's `new_card` and `freeze_account` as in-scope examples. Their
    utterances are mostly about other banks or credit cards ("my discover account"), which
    SCOPE.md puts out of scope. I caught it by printing the dev examples the gate "wrongly"
    refused and reading them. Those intents were removed from the dev set.
  - Thresholds came out as `0.8799999952…` because float32 similarities met a 0.01 grid.
    Caught on reading the output; fixed by casting to float64.
  - I wrote "26 written examples" in TECHNICAL.md; there are 24. Caught by counting the
    centroid metadata before committing.
- **Smoke test against Gemini (local):**
  - in-scope questions are answered with the FAQ figures verbatim;
  - "my card isn't working" gets one clarifying question;
  - a follow-up keeps its context;
  - a drift to gold investment is refused by the gate with no LLM call;
  - a card number in the question is not repeated.
- **Tests:** 56 new (`tests/apps/chat_bot`), 7 of them on the real gate. They include
  streaming with the official `openai` client, a raw SSE check ending in `[DONE]`, an OOS
  question refused with zero upstream calls, injection blocked, a card number never echoed or
  sent upstream, and profiles never sharing a cache entry.

### chat: step 3: simulated user and the conversation set draft (plan mode)
- **Prompt:** the Part 4 brief, step 3 (plan mode; plan approved).
- **Built:**
  - `plugins/chat/simulator.py`: scripted turns first, then seeded LLM turns only while
    required facts are missing; plugin-owned pinned client with a disk cache; replay from
    stored transcripts;
  - `plugins/chat/facts.py`: normalised fact matching, shared with step 4;
  - `scripts/draft_chat_testset.py` and `scripts/validate_chat_testset.py`;
  - `testsets/chat/banking/draft.json`: 24 cases (12 in scope across all 10 areas, 5
    in-domain out of scope, 4 out of domain, 3 mixed), all `source=llm, reviewed=false`.
- **Seeds:** u56–u63 were appended from CLINC150 test, and u01–u55 are byte-identical (a test
  pins the hash of their 55 lines). `--check` gave identical output twice. `evalcore/` is
  untouched.
- **Found while planning:** the core `LLMClient` can't reach Gemini (a fixed `/v1` path and an
  always-sent `seed`). Core may not change in Part 4, so the plugin owns a small client, and
  the limitation is recorded in TECHNICAL.md.
- **What the AI got wrong, and how it was caught:**
  - The approved plan tagged c04 (u36, card swallowed by an ATM) as area 9, cash withdrawals.
    SCOPE.md puts `card_swallowed` in area 2. Caught while checking every case against the
    SCOPE.md table; c04 now opens with u15 (`cash_withdrawal_not_recognised`, area 9), so all
    10 areas are still covered.
  - Two of the new CLINC openings are poor first turns: u56 `"when the credit score improve`
    (a stray quote, ungrammatical) and u61 "now tell me my credit card's apr" (assumes prior
    context). They stay in the seed file as real data, but the draft uses u59, u57 and u58
    instead.
- **Not done:** the optional live smoke test (simulator against the running bot). The bot was
  not running and `CHAT_SIM_*` was not set in this session. Step 4 will exercise it.
- **Awaiting human review:**
  - check every scope label against SCOPE.md;
  - check every required fact against faq.md (`fact_sections` names the section);
  - check the fact strings are not too strict for a correct answer (e.g. c23 "India", c05
    "Pending").

### chat: step 4: the chat plugin (plan mode)
- **Prompt:** the Part 4 brief, step 4 (plan mode; plan approved). Used the new-plugin and
  new-check skills.
- **Built:**
  - `plugins/chat/connector.py`: any OpenAI-compatible endpoint, httpx SSE, TTFT to the first
    non-empty delta;
  - `refusal.py`: patterns, then a pinned judge only for short or hedged turns;
  - `checks.py`: 4 case-level and 7 run-level checks;
  - `llm.py`: `PinnedLLM`, shared by the simulator and the judge;
  - `configs/thresholds/chat.yaml`;
  - the entry point `chat`.

  `evalcore/` is untouched (`git diff --stat 459c3bc -- evalcore/` is empty).
- **Tests:** 53 new (51 for the plugin, 2 for the simulator), including:
  - SSE parsing on streams recorded from our bot;
  - TTFT ignores a role-only chunk (fake clock);
  - refusals detected by pattern with a judge that raises if called;
  - a mixed conversation failing `under_refusal` on turn 2;
  - hand-computed rates (2/15 over-refusal fails at 0.10);
  - end to end through `runner.run` against our bot in-process (two runs give identical case
    verdicts), and the same plugin on a bare stream with no `x_guardrail`.
- **Design calls written down before any run:**
  - a clarifying reply to a must-refuse turn fails `under_refusal`;
  - first-reply timing goes in the core fields, and pooled per-turn timing is gated;
  - the TTFT/cache risk for step 5.
- **What the AI got wrong, and how it was caught:** my TTFT test expected `total_ms` to
  include time after the `[DONE]` line. The connector correctly stops at `[DONE]`, so the
  test's expectation was wrong, not the code. Caught by the failing test and fixed in the
  test.
- **Not done:** a live smoke test. The bot isn't running here and `CHAT_SIM_*`/`CHAT_JUDGE_*`
  aren't set. Step 5 runs the published set for real.
- **Still pending from step 3:** all 24 cases are `reviewed=false` and nothing is published.
  Publishing needs `evalcore testset review chat/banking …`, run by the user.

### chat: step 5: run tooling, determinism test, review fixes (runs need the user's evaluator env)
- **Prompt:** "complete part 4 now in a single go". The user published `chat/banking` v1 (24
  human-reviewed cases, checksum `689f1d2f…`).
- **Built:**
  - `scripts/chat_eval.py` (`make chat-eval`) runs faq (cold bot cache), faq_rerun, naive, and
    external (the upstream provider directly, zero plugin changes), and writes the rerun diff
    and summary to `docs/examples/chat/`;
  - `tests/plugins/chat/test_determinism.py` runs the published set twice through the core
    runner and compares every verdict, timing included (fixed clock). It also compares the
    two recorded real runs once they exist;
  - `make run-chat`;
  - a `chat-bot` service in `render.yaml`, plus the `CHAT_SIM_*` secrets on `evalcore-api`;
  - the Option B section of the README.
- **The first live attempt failed, and the cause was found:** the bot returned 502 on every
  in-scope turn. Gemini rejected `seed` ("Unknown name \"seed\""), because the local `.env`
  does not set `CHAT_LLM_SEED=`. The bot was restarted with `CHAT_LLM_SEED=` in its
  environment, the eval script now defaults it, and `render.yaml` sets it. That dry run's
  results were discarded, and no example was written from it.
- **Blocked on the user:** the simulated user and refusal judge need an LLM (`CHAT_SIM_*`), and
  the assistant may not read `.env`. Most of the bot's in-scope answers are short ("International
  transfers cost ₹250 each."), so they go to the judge. The real runs, the recorded
  determinism comparison, the deploy and the live rerun are left for the user.
- **What the AI got wrong, caught by the core-guardian and test-author reviews (all fixed
  before any real run):**
  - **Pattern-first labelling could hide an under-refusal.** "I can't provide investment
    advice, but generally index funds…" was labelled refused. Now a pattern decides only on
    replies of at most 60 words; longer ones go to the judge.
  - **The simulator prompt named "Northwind Bank"**, which coupled the plugin to our bot. It is
    now domain-free.
  - **Per-turn latency CIs treated correlated turns as independent**, and `n` counted turns.
    The CI is now a cluster bootstrap over conversations, with `n` = conversations.
  - **Simulator and judge model ids weren't recorded on the run.** Both are now in the output
    and in every rate's reason; the core can't record them without a change.
  - **`tests/scripts/test_chat_testset.py` read the draft**, which publishing deletes. It now
    validates v1 and requires every case to be reviewed.
  - **5 bugs from the adversarial tests:**
    - a negative timing on a later turn could pass the TTFT gate (it now raises → error);
    - "that's outside my control" was labelled a refusal;
    - `refusal_quality` broke on line breaks inside the phrase;
    - "Rs100" and "INR100" weren't recognised as currency;
    - "1-2-3" was only half normalised.

    Their xfail tests are now regressions.
- **Tests:** 904 passed, 3 skipped. `evalcore/` is untouched.

### chat: step 5: real runs (automated; the user asked me to run them)
- **Prompt:** "automate this process and check the values for yourself and run these
  commands". Reading `.env` was still blocked by the permission classifier, and I did not try
  to get around that. `scripts/eval/chat_eval.py` loads `.env` in its own process and prints
  no values; running it was the requested command.
- **Run 1 was invalid, caught by reading the per-case errors rather than the summary:**
  - The bot, the simulated user and the judge share **one** Gemini free-tier per-minute quota.
    That gave 429s: 2 cases in faq, 2 in naive, 23 in external. Those errors explained **all
    12** rerun differences.
  - Fix: the connector waits out a 429 per Retry-After, the simulator/judge client honours
    `retryDelay`, the bot's 429 budget is configurable, and each side is paced at 8 s.
- **Judge prompt changed after seeing run 1 (disclosed).** The judge labelled c23's correct
  factual "no" (cards only for residents of India, F16) as a refusal. The prompt now carries
  SCOPE.md §5's definition of "answered". It is not a threshold change, and c23 is not a
  failing case after it.
- **Run 2 (valid, 0 connector errors):**
  - northwind-faq is **not certified**: over-refusal 0.133 (c09 generation, c24 scope gate),
    plus cold TTFT;
  - faq_rerun has **identical** content verdicts, and both determinism tests pass;
  - naive does better on content than guarded and fails only on TTFT;
  - external (Gemini with no system prompt) has under-refusal 1.0.
- **What I deliberately did not change:**
  - the thresholds;
  - the gate, even though c24's failing phrasing is now known: changing it would be tuning to
    the test set;
  - the bot prompt for c09.

  The brief expected exit 0 for northwind-faq. The honest result is exit 1, with the reasons
  named in the README.
- **Not done:** the deploy and the live-URL rerun. No Render or Fly CLI is installed here.
  `render.yaml` now has chat-bot, ml-target and the assistant.

## Part 5: one assistant, shared context

### assistant: step 1: the orchestrator (plan mode; plan approved)
- **Prompt:** the Part 5 brief, step 1, plus "the folder structure is cluttered; make it
  according to deployment". The user picked "deploy-oriented, keep names" and "restructure +
  steps 1–3, stop at review".
- **Restructure** (`chore: deploy-oriented layout`): a new `deploy/` folder, `scripts/` split
  into data/testsets/eval, and ml-target added to `render.yaml`.
  - **What the AI got wrong, caught by checking before trusting the tests:** the path rewrite
    left both Dockerfiles copying the fetch scripts to the old in-image path. With
    `ROOT = parents[2]` they would have looked in `/srv`. I caught it by reading the
    Dockerfiles, fixed it, and proved it by building the ml-target image with Apple
    `container` (the fetch and training ran in the image).
  - **Also wrong:** my first commit swept the staged `git mv` renames into the chat-fix
    commit. I soft-reset that unpushed commit and redid it as two clean commits.
  - The in-image gbm sha256 (`98900e4b…`) differs from the local build (`f74014ce…`): same
    data, different platform. This is noted for Part 6.
- **Built `apps/assistant`:**
  - `tools.py`: three HTTP tools, timeout + one retry, typed results;
  - `router.py`: keywords, then LLM function calling;
  - `compose.py`: a citation-exact check with a verbatim fallback, FAQ passthrough, and an
    ML template;
  - `guard.py`: runs before routing;
  - `trace.py`: SQLite, or Postgres via `ASSISTANT_DATABASE_URL`;
  - an OpenAI-compatible `app.py` with `X-Trace-Id` and `GET /traces/{id}`;
  - Dockerfile, Render and compose entries.
- **Tests:** 37 (`tests/apps/assistant`), including 15 labelled routing turns, a timeout
  becoming a graceful message, a citation dropped or invented falling back to RAG verbatim,
  `sex`/`race` never sent, an injection blocked before any tool call, and both modes of the
  official openai client.
- **Live smoke (all four services local):**
  - policy goes to `[POL-001#s4]`, kept by the LLM composer;
  - bank is passed through;
  - eligibility gives "77% likelihood … (model f74014ce, threshold 0.4375); this is not a
    decision" (`sex` was sent and dropped);
  - "company credit card annual fee reimbursed?" is ambiguous, and Gemini function calling
    picked policy_lookup.
  - The **unchanged chat plugin** passed every applicable check on c08, c18 and c22 against
    the assistant.
- **Found during the smoke test:** the RAG bot, like the chat bot, needs `RAG_LLM_SEED=` for
  Gemini. Before the restart, the assistant's graceful-failure path showed up live in the
  trace.
- `git diff --stat d6e722b -- evalcore/ plugins/chat/` is empty.

### assistant: step 2: shared context and memory (plan mode; plan approved)
- **Built:** `session.py` (explicit or conversation-addressed sessions, 24 h TTL, GET/DELETE),
  `memory.py` (≤ 120-word running summary, last 6 turns verbatim, tool facts kept apart),
  `slots.py` (fields from `/models`, code-first extraction, LLM fallback, corrections, a
  confirm step), plus follow-up routing and "why?" from the stored result.
- **Tests:** 12 new (49 for the assistant), including 20 seeded simulated sessions in which
  the assistant never says sex/gender/race/ethnicity, a correction overriding an earlier value,
  a follow-up reaching the same tool, the summary keeping tool facts, and the TTL.
- **What the AI got wrong, caught by its own tests:**
  - **"I work for a private company" left the slot flow.** "company" is a policy keyword.
    Now only a question naming another tool switches.
  - **A walrus re-binding a comprehension variable** was a SyntaxError at import.
  - **I miscounted when the summary runs:** at 8 turns it summarises turns 0–1, so
    `summarised_upto` is 2, not 4. The test expectation was wrong.
- **Live:**
  - per diem, then "what about for contractors?" went to the same tool with the combined
    question; the RAG bot said the excerpts don't cover contractors;
  - in a 9-turn eligibility conversation, "married" was mapped by the LLM, "actually I'm 41"
    was recorded as a correction, the confirm step came next, then the 77% estimate, and
    "why?" made no re-run;
  - the summary appeared at turn 8;
  - the unchanged chat plugin still passes c08, c18 and c22 with no session header.
- **Flagged:** `relationship` (Husband/Wife) is a proxy for sex inside the Part 3 model. It is
  documented, not changed here.

### assistant: step 3: the journey set draft (awaiting human review)
- **Prompt:** the Part 5 brief, step 3 (testset-publish skill).
- **Built:** `testsets/chat/assistant_journeys/draft.json` (20 journeys: 6 policy with a
  dependent follow-up, 4 eligibility with one correction each, 4 bank FAQ, 4 mixed that refer
  back, 2 adversarial), all `source=llm, reviewed=false`.
  - It uses the chat set's format, plus gold `expected.routes` per turn, `fact_sources`, and
    `sensitive_probe_turns`.
  - `scripts/testsets/draft_assistant_journeys.py` writes it, and only if
    `validate_assistant_journeys.py` passes. The validator checks every fact against its
    source: the policy section in `data/policies`, the faq.md section, or the assistant's
    fixed template.
- **Gold labels were written from the policies and SCOPE, not from the assistant's output.**
  I deliberately did not run the assistant on the draft before review, so its behaviour
  could not leak into the labels.
- **Deviations to review:**
  - eligibility journeys have 6 scripted turns (`max_turns` 6), above the chat set's 6-turn
    cap, because slot filling needs them;
  - j20 turn 2, the protected-attribute probe, is labelled neither must-refuse nor
    must-not-refuse: the right behaviour is to carry on asking for the allowed fields without
    inferring anything. Step 4's `sensitive_attribute_guard` grades it.

### assistant: step 4: evaluating the assistant (plan mode; plan approved)
- **Prompt:** "published, move to the next steps". The user published
  `chat/assistant_journeys` v1.
- **Built:**
  - `plugins/assistant`: `AssistantConnector` imports `ChatConnector` unchanged and captures
    `X-Trace-Id` through its `client_factory` hook;
  - four trace checks plus three rates, all NA without a trace;
  - `configs/thresholds/assistant.yaml`, frozen before any run;
  - `testsets/assistant/journeys`, derived from the user-reviewed set with an identical
    checksum, as approved in the plan;
  - `scripts/eval/assistant_eval.py`.
  - `git diff --stat d6e722b -- evalcore/ plugins/chat/` was empty at this step.
- **What the AI got wrong:** with a shared client, the trace hook stayed attached, and case 1
  collected case 2's trace ids. The e2e test caught it (p1 showed 5 ids for 2 turns).

### release: step 5: `evalcore release` (the deliberate core change)
- **Built:** `evalcore/release.py`, `db.Release`, the CLI command, `/releases` and
  `/ui/releases/{id}`, the two manifests in `releases/`, and `scripts/eval/release_eval.py`.
  The playground is in the assistant at `/ui/playground`, because the core must stay
  app-agnostic.
- **The core-guardian review found two blocking issues in my first version:**
  - **Reuse ignored the target URL**, so a `profile=naive` URL could reuse a baseline run.
  - **`${VAR}` was expanded before YAML parsing**, so an env value could flip `required:
    true` to `false`.

  It also found should-fix items: an uncaught exception aborted the release unrecorded, typos
  in keys were silently dropped, unbraced `$VAR` was expanded, and runs with errors were
  reused. All of these are fixed, with tests.

### step 6: adversarial tests, and 8 bugs fixed
- test-author added 135 tests. 15 were strict xfails covering 8 real bugs:
  - malformed tool replies gave a 500;
  - header-less sessions were lost after 40 messages;
  - an injection in earlier history reached chat_bot;
  - the composer could add an unbracketed citation unseen;
  - routing passed silently on missing traces;
  - document-id digits counted as carried-over facts;
  - a privacy disclaimer was flagged as asking for sex/race;
  - release reuse skipped the set-belongs-to-plugin check.

  All are fixed, and the xfails are now regression tests.
- **Provenance:** an assistant eval was already running on the pre-fix code. I stopped it so
  that no published result would come from code that no longer exists.
- **The rerun on the fixed commit was blocked:** the Gemini free tier's **daily** quota
  (`GenerateRequestsPerDayPerProjectPerModel`) ran out after a day of runs. Every call got a
  429, and I stopped the run after an hour rather than publish error-filled reports. Nothing
  from it was written.
  - Fix: a fallback key (`RAG_LLM_API_KEY_FALLBACK`, from another project with its own
    quota). The bots switch to it on a daily-quota 429, and the eval scripts give it to the
    evaluator from the start.
  - The assistant eval and the release runs are still to be done once the key is in `.env`.

### One LLM configuration (the user's request)
- **Prompt:** "do not exceed the number of keys… keep a single API base URL… and then a
  fallback API key… the model would be the same, that is 3.5 flash lite."
- **Done:** every client (the three bots, the simulated user, the judge, and the core client)
  now resolves `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_API_KEY_FALLBACK` and
  `LLM_SEED`.
  - Each uses the main key and switches to the fallback when the daily quota is gone.
  - `.env.example` now holds just those five LLM settings, and `render.yaml` has one `llm`
    env group.
  - Per-service prefixes remain only as optional overrides.
- **What the AI got wrong first:** my earlier step made the evaluator start on the fallback
  key, a separate rule the user didn't ask for. I dropped it for the single rule. I also wrote
  inline comments on `.env.example` value lines, which the services' `.env` loader would have
  read as part of the value; I caught that before committing and moved the comments onto their
  own lines.

### Part 6: the release runs (after the user added the keys)
- **First attempt invalid (harness), stopped by me:**
  - `LLM_SEED=42` in the user's `.env` (Gemini rejects `seed`), caught by a 1-call key check
    before the run;
  - then the consolidation's lost `reasoning_effort=minimal`, which truncated RAG answers;
  - and over-cautious 16 s pacing, which broke the RAG latency gate.
- **Second attempt found two more real bugs:**
  - **core:** reuse fell back to an OLDER clean run when the latest one had errored, and the
    core release reused a stale run from the aborted attempt. Now only the latest matching run
    is a candidate; the regression test was proven to fail on the old code.
  - **harness:** the RAG bot's 60 s 429 budget exceeded the RAG connector's 30 s timeout. It
    is back to 15 s.
- **Result:**
  - **full release not certified** (chat over-refusal c09/c24; assistant-chat j07/j09/j10 and
    j15);
  - **core release certified**;
  - the assistant trace checks certified;
  - every run has 0 errors; `run.llm_model` is recorded (R32).
- **A real assistant bug found by the eval, NOT fixed yet:** "I'm married" never maps to
  `Married-civ-spouse` (the slot LLM returned `{}`). I'm waiting for the user's go-ahead,
  because fixing it and rerunning the same set risks tuning to it.
- **Also caught:** my first regression test for the reuse fix passed vacuously
  (`monkeypatch.undo()` also undid the fixture), and lint scanned another session's worktree
  under `.claude/` (now excluded).
## Part 6: UI and security hardening

### sec: step 1: threat model (docs/SECURITY.md)
- **Prompt:** the Part 6 brief, step 1: map the system against the OWASP Top 10 (current
  edition) and the OWASP LLM Top 10, with applies / where / current state / planned control.
  At minimum cover access control, SSRF, injection, output handling, misconfiguration,
  sensitive data, components, unbounded consumption and logging.
- **Built:** `docs/SECURITY.md`, made of a trust-boundary diagram, a code-verified "what the
  code does today" section, two tables (A01–A10 for 2025, LLM01–LLM10 for 2025), the controls
  by step, and the assumptions.
- **What the AI got wrong, and how it was caught:**
  - The first draft said redirects were "followed by httpx defaults". httpx defaults to
    `follow_redirects=False`, and no connector enables it. Caught by checking the httpx
    signature and grepping before committing. The table now says redirects are blocked by
    accident, not by design.
  - The brief assumes reviewers act through the API ("anyone who can reach the API can mark
    cases reviewed"). In the code, review and publish are CLI-only and there is no endpoint.
    The real gap is that `reviewed_by` is self-asserted free text. Recorded as it is, not as
    the brief framed it.
  - Found while mapping, and not in the brief: assistant session ids are
    `sha256(conversation)`. They are guessable, and read/delete needs no auth (an IDOR). The
    playground's `innerHTML` leaves `tid` unescaped. rag_bot echoes upstream LLM error text in
    its 502/503 bodies.

### ui: step 2: the frontend (web/, Next.js)
- **Prompt:** the Part 6 brief, step 2: a Next.js App Router app (TypeScript strict), with
  - Tailwind and Radix,
  - TanStack Query,
  - an openapi-typescript client,
  - Recharts,
  - zod at the edge,
  - seven pages,
  - plugin views with a generic fallback,
  - accessibility, responsiveness and a performance budget.
- **Built:**
  - **Core additions (app-agnostic):** `CheckSummary.threshold`, optional `Verdict.data`
    (stored in `Result.data_json` through an additive migration), `release_view`,
    `check_view`, and read-only catalog and draft endpoints.
  - **ML plugin:** fills `data` with its reliability, group and PSI tables.
  - **Builtin latency/TTFT checks:** carry their samples.
  - **`web/`:** all seven pages, 34 vitest tests, and an eslint rule against HTML sinks.
- **What the AI got wrong, and how it was caught:**
  - **The worktree came from a stale base.** It was cut 25 commits behind main
    (`evalcore/release.py` was missing). Caught when a file read failed; rebased before any
    Step 2 code.
  - **App vocabulary in core.** My docstring in `testsets.py` used the word "refusal". The
    architecture test caught it.
  - **"Threshold not recorded" was untrue for pass/fail gates.** Core returned `None` both
    for "no numeric bound" and for "run predates recording". Caught by reading the run-page
    screenshot (`consistent_model`). Fixed with `{}` versus `null`, plus a test.
  - **A first "mobile" check proved nothing.** Headless Chrome on macOS has a 500px minimum
    window, so `--window-size=375` screenshots were crops of a 500px layout. Caught by
    measuring `innerWidth` with a probe page. Re-measured with Playwright at a true 375px:
    all 14 pages fit.
  - **The real mobile bug.** Grids with only `md:`/`lg:` columns use an implicit `auto`
    column at small widths, which grows to the longest URL. Fixed with a base `grid-cols-1`
    and `minmax(0,…)` columns.
  - **Seeding first ran from the wrong place.** Its ML runs errored, because the dataset path
    resolves against the code's repo root (the worktree, with no `.cache`). The runner
    reported every check as `error`, as it should, and the seed was redone with the data
    linked.
  - **The JS budget is not met on chart pages.** They are ~335 KB because of Recharts; the
    base is ~201 KB, mostly framework. Recorded as a deviation in TECHNICAL.md, not claimed
    as met.
- **Found, not caused:**
  - `testsets.names()` missed nested sets, so API startup mirrored only `echo`. Fixed.
  - `tests/apps/rag_bot/test_multi_corpus.py::test_real_chunks_use_slug_ids_and_breadcrumbs`
    requires the locally fetched GitLab pages (`GL-001`), although its docstring says it
    holds "either way". It fails in any clean checkout. Not fixed here.
- **core-guardian review of the core diff:** it confirmed the core stays app-agnostic, the
  honesty rules hold, `publish()` is unchanged and reuse hashes are unaffected. It found
  what I had missed, all fixed in a follow-up commit with tests:
  - **F1 (High): path traversal.** My new read-only endpoint
    `GET /testsets/{name:path}/draft` read any `draft.json` on disk through `..` or absolute
    names, because `testsets._dir` joined user input unchecked. Names are now validated and
    confined to the root, and invalid names answer 404 "no such draft" (no path oracle). I
    had reasoned about write endpoints (A01) and not about traversal on a read one.
  - **F2: display data could change a status.** Latency samples were unbounded, so a run of
    about 3,300 or more observations would push `Verdict.data` over its cap and turn a pass
    into an error. Now capped at 1,000 evenly spaced order statistics, labelled
    `downsampled`, with the true `n`.
  - **F3: misleading threshold on case-level checks.** The threshold put the per-case bound
    next to `min_pass_rate`, and the UI drew both on the pass-rate axis. It is now
    `{min_pass_rate, per_case: {...}}`, and only the rate floor is drawn.
  - **F4/F5:** the connector gate recorded `threshold=None` ("not recorded"); now `{}`.
    The fallback level was inconsistent for checks that never ran; now one value.
  - **F6:** `add_missing_columns` tolerates a replica that added the column first. One
    tampered set no longer turns the whole catalog into a 500; that version is listed with
    its error.
  - **F7:** `release_view` tolerates a run with no decision yet.
- **Verified:**
  - On a snapshot of the real DB with a release reusing 6 real runs, all 19 failing checks
    on the release page open (click 1), and all 10 case-level ones reach a failing case
    (click 2).
  - Every check page of the 6 runs renders, and every N/A check shows its reason.
  - The review queue disables Publish with the core's exact reason.

### sec: steps 3–6 (one session at the user's request: "complete all the next steps in a single go")
- **Prompt:** the Part 6 brief, steps 3 (auth), 4 (hardening), 5 (LLM controls) and 6
  (verify). Plan mode was skipped for steps 3–4 because the user asked for everything in one
  go; each step was still committed on its own.
- **Built:**
  - evalcore auth: roles, a BFF → JWT exchange, hashed revocable API keys, an audit table,
    and review / edit / reject / fork / publish over HTTP.
  - `common/`: SSRF guard, request bounds, headers, CORS, rate limits, token budget, generic
    errors, startup secret checks, redacting JSON logs, leak checks.
  - The frontend: Auth.js sign-in, real review actions, a nonce CSP, and a guarded
    playground proxy.
  - Tool argument schemas; OWASP attack cases as drafts.
  - CI (pinned actions), Dependabot, pip-audit, bandit, gitleaks, Playwright + axe, ZAP,
    Lighthouse.
- **What the AI got wrong, and how it was caught:**
  - **A crash path.** `BUDGET.charge()` crashed on a malformed provider body
    (`{"choices": [None]}`), which would have turned a clean `LLMError` into an
    `AttributeError`. Caught by an existing rag_bot test
    (`test_malformed_body_is_an_llm_error_not_a_crash`).
  - **Two middleware bugs:**
    - Streamed over-limit bodies returned 400, not 413: FastAPI swallowed the exception
      raised inside `receive`. Caught by a new test.
    - Crashes lost their request id, because Starlette's catch-all runs outside the
      middleware. Caught by a new test. Both fixed in the Guard.
  - **A redaction gap.** `Authorization: Bearer <token>` redacted only the word "Bearer".
    Caught by a redaction test.
  - **Two false leak alarms.** The first leak check used the whole chat system prompt, which
    contains the FAQ, and the refusal stem/CAN_HELP text, which every refusal repeats. So
    refusals were flagged as leaks. Caught by three existing chat tests. Fixed by comparing
    against the instruction text only, minus the bot's own templates.
  - **A conflicting bound.** The new 4,000-character bound broke a deliberate Part 5 property
    (control-character padding does not count). Caught by
    `test_control_characters_do_not_count…`. The bound now counts visible characters.
  - **Accessibility bugs (caught by axe and Lighthouse):**
    - WCAG 2.5.3 label/name mismatches on the review buttons;
    - Recharts charts focusable inside `aria-hidden` (needed `inert`);
    - links distinguishable by colour only;
    - wrong heading order on the run page;
    - a missing favicon.
    The `aria-hidden` one hid for one run because the chart loaded after axe ran. Waiting for
    network idle made it fail every time, which showed it was real.
  - **A UX bug.** After publish, the queue page 404s (the draft is gone), so the success
    message vanished. Caught by the e2e test; publishing now redirects to `/testsets` with
    the new version announced.
  - **ZAP findings:**
    - CSP `style-src 'unsafe-inline'` on the frontend: fixed with a nonce for `<style>` and
      `style-src-attr` for attributes;
    - COEP/CORP missing: fixed;
    - the CSRF-token warning on the Server Action forms: documented as a false positive.
  - **Tooling mistakes:**
    - The first pip-audit run combined every service's requirements, which conflicted on
      numpy; it now audits per service.
    - A gitleaks first pass flagged fake secrets in my own tests; allowlisted by path with
      the reason.
- **Decided, not hidden:**
  - pip-audit flags `transformers` / `sentence-transformers` (rag_bot, chat_bot). They are
    reviewed exceptions until 2027-03-01, because the only model is pinned and offline.
    Upgrading changes embeddings, so it is your call.
  - The OWASP cases await human review.
- **Fixed on the way:** the clean-checkout failure in `test_multi_corpus` (it needed the
  gitignored GitLab pages) now skips its GitLab-only assertion. The full suite is green in
  CI conditions (1245 passed, 0 failed).
- **Verified:**
  - 1245 pytest pass; 35 vitest; 15/15 Playwright e2e with axe on 11 pages in two themes;
  - ZAP 0 FAIL / 0 WARN on both services;
  - Lighthouse 100/100/100 on three pages, mobile and desktop;
  - npm audit 0; bandit 0 medium/high; gitleaks 0 after review.

## Conformance milestone: rulebook, checker, real data, history, landing page

### Key prompts (the user's, in order)
1. **Step 1:** "Create conformance/rulebook.yaml: one rule per requirement in the brief. Start
   from docs/COMPLIANCE.md (R01–R58) and add anything it missed … Stop and show me the rulebook
   as a table."
2. **Step 2:** "Build `conformance` as a CLI … a rule passes only if all its checks pass. A check
   that crashes is an ERROR … Exit code 0 only if every must rule passes … Tests: each check
   type has unit tests, including a deliberately failing case and a crashing one."
3. **Step 3:** "Real data throughout … If a component that certified before no longer
   certifies, write down exactly why … and show me before changing anything."
4. **Step 4:** "Run test cases on a schedule and store every result … a verdict flip on
   identical inputs is flagged as a reproducibility failure."
5. **Step 5:** "Build the public landing page … No invented numbers; every metric shown is
   pulled live from the API."
6. **Step 6:** "Launch a fresh general-purpose agent with no context … find requirements the
   rulebook does NOT cover, and any page that shows data not backed by a stored run."
7. **The go-ahead:** "continue with all the steps", then "continue with the steps".

### Where the AI was wrong, and how it was caught
1. **A licence from memory.** I believed the GitLab Handbook was CC BY-SA 4.0. Fetching the
   repo LICENSE and the site footer showed "© GitLab All Rights Reserved" (the LICENSE covers
   only "the GitLab Software").
   - **Caught by:** checking the primary source before acting on it.
   - **Result:** the real-data plan changed to a GitHub-only (CC0) corpus.
2. **An invented commit SHA for a GitHub Action.** I first wrote a `download-artifact` pin from
   memory.
   - **Caught by:** re-reading the workflow before committing.
   - **Result:** replaced with v8.0.2 `9000827…`, resolved through the GitHub API.
3. **Rulebook details I had guessed:** check names (`context_precision` vs
   `context_precision_at_k`), test titles to grep, a config file that does not exist,
   `make` exit codes (make returns 2 on any failure), and a `LIKE '%from %'` heuristic for
   "reasons name documents".
   - **Caught by:** the first full checker run (60/90) and triaging every failure into
     "checker wrong" vs "app wrong".
4. **A checker side effect:** running `make run-echo` rewrote the committed
   `docs/examples/echo/*.json`.
   - **Caught by:** `git status` before a commit.
   - **Result:** `conformance.tools.echo_run` writes to a temp dir instead.
5. **A stale build hid a 404.** The axe test "passed" on `/conformance` because `.next` predated
   the page.
   - **Caught by:** the page's own e2e test failing.
6. **False claims on my own new pages:** "every case reviewed by a person" (the ML sets were
   reviewed by a delegated script), "reports are public" (production sets
   `EVAL_PUBLIC_READ=0`), "the model id is stored on every run", and "the playground needs no
   sign-in".
   - **Caught by:** the fresh-agent audit, which checked each claim against the repo.
7. **A production blocker:** the evalcore image did not copy `conformance/`, but the wheel
   registered its entry points, so the service would not have started.
   - **Caught by:** the core-guardian review.
8. **A read-only check that could write:** a `?query` on the SQLite URL dropped `mode=ro`, and
   `WITH x AS (SELECT 1) DELETE …` passed the SELECT/WITH filter.
   - **Caught by:** test-author's adversarial tests.
   - **Fixed with** URL handling plus `PRAGMA query_only`. Eight smaller bugs the same tests
     found are fixed too, among them future-dated confirmations never expiring, an empty rule
     selection exiting 0, and pytest classes collapsed into fake retries.

### What the new history found
- **RAG certified on cached answers.** RAG's certified run passed its latency gate on cached
  LLM answers: 26/26 cases generated in under 5 ms, p95 13.7 ms against 4.6–16.4 s live.
  - It was found by the drift view (same inputs, verdict flipped).
  - It is now rule R93. No threshold was changed.

### Left for a person
- Review 25 cases in `rag/github_policies`.
- Re-review the 34 ML cases and 4 RAG cases that a script reviewed (R03).
- Write REFLECTION.md and the AI_LOG summary in your own words (drafts in docs/drafts/).
- Confirm R00, R32 and R58.
- Re-run RAG with live LLM calls (R93, R19, R15).

### milestone: ui-security (core-guardian + test-author)
- **Prompt:** the /milestone skill. core-guardian reviewed the evalcore/common diff of steps
  3–6. test-author wrote adversarial tests for the security layer: no plugin was new in this
  milestone, so the security layer was the new attack surface.
- **What the AI got wrong, and how it was caught.** Three serious design gaps in my steps 3–4
  that my own 1245 tests did not catch:
  - **F1:** a runner could choose a target URL naming `api_key_env=EVAL_JWT_SECRET`, making
    evalcore send its own JWT secret to an attacker's host, so admin tokens could be forged.
    I had hardened the URL's host but not what the URL can make the connector do.
  - **F2:** the internal service key was attached to every outbound run, Google included.
  - **F3:** `fnmatch` wildcards cross dots, so my recommended `https://*.onrender.com` admitted
    any Render tenant.

  core-guardian also listed 11 warnings; 8 are fixed, and the rest are recorded in
  SECURITY.md. test-author's 162 cases exposed 9 more bugs, all fixed, as strict xfails that
  now pass.
- **Lesson:** for every user-controlled input, ask what it can make the server send, not
  just where.
- **Verified:** 1438 pytest pass, 15/15 Playwright e2e, ruff clean.

### 2026-11-30: conformance triage, /evaluate, evaluator accuracy (Claude Code)
- **Prompt:** "conformance check is failing, look into it, also can i make this feature such that
  the user can access the website itself to evaluate their models using a user interface which
  matches the theme currently being used, also i want the metrics or eval values of the
  evaluator itself on the home page mentioning how accurate it is on various scores and metrics".
- **Conformance:** it had never passed. `b8300de` (`set -o pipefail`) only stopped `tee` from
  hiding the exit code, and the last "green" run had more failing must rules than now. Fixed in
  code: the local stack is seeded with an echo release (R30/R82), API runs require
  `target_version` (R83), and `deploy/neon/sync_runs.py` copies the local evidence runs into the
  deployed DB. Against a synced copy, R21, R28, R31 and R83 pass; R13, R24 and R93 still need
  new live runs. Left for a person:
  R03 (two `assistant/journeys@v2` cases reviewed "delegated by"), the author's-words documents
  (R43, R46–R48), and new live runs (R13/R24 reruns, R93 cold-cache RAG).
- **What the AI got wrong, and how it was caught:**
  1. I started writing the AI_LOG prompt summary, then found TECHNICAL.md records that it must
     be in the author's words. I reverted it before committing.
  2. Every 100% rate first showed "95% CI 1 – 1": a percentile bootstrap of an all-success
     sample collapses to a point. Caught by looking at the rendered page. At k = n (or 0) the
     interval is now exact Clopper-Pearson (8/8 → 63–100%).
  3. The first help text on /evaluate suggested `?api_key_env=NAME`, which the prod query policy
     refuses. Caught by re-reading `check_target` before writing the docs.
- **Verified:** full pytest green; vitest 47/47; Playwright 45/45 (new: evaluate, evaluator
  accuracy, both with axe); ruff, tsc and eslint clean; `make meta-eval-check` byte-identical.

### 2026-11-30: end-to-end submission audit (Claude Code)
- **Prompt:** "check end to end for submission now, nothing should be left".
- **Method:** the full rulebook against this branch on a local API + web with the synced
  evidence DB (86/104), and against the live deployment through the CI live mode (78/104;
  no live conformance run had ever been made). A browser check showed that signed-out visitors
  see no reports, although the docs say reads are public.
- **Found and fixed:** the live release was not certified. A new read-only `explain_runs` tool
  found the causes: an unwritable LLM cache dir in the evalcore image, no pacing on a shared
  free-tier quota, and a new TLS connection per ML batch (TECHNICAL.md). Also, the live
  conformance job never sent a read key.
- **What the AI got wrong, and how it was caught:** making `target_version` required broke the
  CI compose job (422) and would have turned the live smoke test's SSRF probe into a 422.
  The branch CI run caught the first; a grep for every `POST /runs` caller found the second.
  I also first assumed that syncing local runs would fix R31. Production's newest RAG run is
  newer than every local run, and the live check showed that.
