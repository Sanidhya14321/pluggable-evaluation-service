# DRAFT for docs/REFLECTION.md: rewrite in your own words before using

## One concept that shaped the approach
**Eval-driven development with frozen test sets, and "unanswerable" as a first-class outcome.**
- Following RAG-evaluation practice (Ragas-style context precision and recall), retrieval and
  answer quality were scored separately.
- The bigger lesson came from treating questions the documents *can't* answer as their own
  category. A metric that scores them 0 punishes correct refusals and hides the real failure
  mode, which is confident answers to unanswerable questions.
- So the core makes **N/A a distinct state that is excluded from aggregates**, and refusal
  accuracy and over-refusal are separate gates.
- Freezing the test set (checksum, review gate, a new version on any edit) is what makes a
  "certified" verdict mean the same thing twice.

## One thing deliberately not built, and why
**An LLM judge as a required gate for answer faithfulness.** Scores are computed in code
wherever code can decide: key facts, citations, refusals by pattern, fact matching with
normalisation. The judge only labels short or hedged chat turns, is pinned, and is named in
the report. A judge-only faithfulness gate would make certification depend on an unpinned
opinion. Here it would also be the same model family as the system under test.

(Other real cuts: auth and multi-tenancy, an async job queue, a UI test-set editor, live
dashboards; see TECHNICAL.md.)

## One improvement with more time
**Harder out-of-scope and drift turns for the chat set, and a cluster-level power analysis.**
- The naive chat profile scored *better* on content than the guarded one, because the
  out-of-scope openings were easy for a prompted LLM. The test set doesn't yet show what the
  scope gate adds.
- Every rate also has n < 30 (low confidence). Next I would grow the set until the CIs stop
  straddling the thresholds.
- I would also give the judge a different model family from the bot.
