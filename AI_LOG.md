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
