# DRAFT for AI_LOG.md (summary sections): rewrite in your own words before using

Assembled from the PART briefs and the session log (AI_LOG.md, below the summary). These are
facts that happened, not invented ones. Edit freely; the brief wants these in your words.

## Tools used
| Tool | Used for |
|---|---|
| Claude (chat) | Reading the brief, the build-order plan, writing the PART prompts, CLAUDE.md, agents and skills |
| Claude Code (Opus) | Building: core, the three plugins and apps, the assistant, tests, eval scripts, docs |
| Claude Code subagents | `core-guardian` (core/honesty review), `test-author` (adversarial tests), a fresh general-purpose agent (the Part 6 compliance audit) |
| Gemini `gemini-3.5-flash-lite` | The LLM under test: RAG answers, chat bot, assistant routing/composing, simulated user, judge |
| Groq `gpt-oss-120b` | The first RAG runs (Part 2), until its daily quota ran out |

## Prompts that mattered most (pick 5–10, quote the real text)
1. **Initialisation / CLAUDE.md hard rules**: four verdict states, NA never 0, crash → error →
   fail, p50/p95 only, immutable test sets, a core that never imports plugins. Every later
   review was checked against these.
2. **Part 2 step 3: "Draft 30 cases … all source=llm, reviewed=false … Stop and show me the
   table; do NOT mark anything reviewed."** This set up the human review gate.
3. **Part 2b: "evalcore/ and plugins/rag/ must not change"**, the pluggability proof on a
   real corpus.
4. **Part 3: "The numbers decide which certifies; never tune to force a result."**
5. **Part 4 ground rule: "Anything our bot reports about itself … is a hint, never the source
   of truth."** This is why `x_guardrail` is logged but never decides a verdict.
6. **Part 4 step 5: "If something differs, find the source … don't loosen the comparison."**
   It led to finding the shared-quota 429s, instead of dropping the determinism check.
7. **Part 5 step 4: "REUSES the chat connector (import it) … Confirm git diff … plugins/chat/
   is empty."**
8. **Part 6 step 2: "Launch a fresh general-purpose agent … so the work isn't grading itself."**

## Two places the AI was wrong, and how they were caught (choose two)
- **It started Part 3 before the brief arrived and committed raw UCI files.** You stopped it
  ("before you make any changes"). The files moved to the gitignored cache before any commit
  (AI_LOG, ml step 1).
- **Pattern-first refusal labelling could hide an under-refusal.** "I can't provide investment
  advice, but generally index funds…" was labelled *refused*. The core-guardian review caught
  it, and long replies with a refusal phrase now go to the judge (AI_LOG, chat step 5).
- **The first real chat run was not a valid test.** The bot, the simulated user and the judge
  shared one free-tier quota, and the resulting 429s caused all 12 rerun differences. It was
  caught by reading per-case errors rather than the summary. The fix was in the connector and
  in pacing, not in loosening the determinism comparison (AI_LOG, chat step 5).
- **Release reuse ignored the target URL, and `${VAR}` expansion before YAML parsing let an
  env value flip `required`.** The core-guardian review caught both before any real release
  (AI_LOG, release step 5).
- **A path rewrite during the restructure left the Dockerfiles copying scripts to the old
  in-image path.** It was caught by reading the Dockerfiles, and proven fixed by building the
  ml-target image (AI_LOG, assistant step 1).

## Rules files
- `CLAUDE.md`: the architecture boundary, verdict honesty rules, reproducibility, the build
  order and the repo layout.
- `.claude/agents/`: core-guardian, plugin-builder, test-author.
- `.claude/skills/`: new-plugin, new-check, testset-publish, eval-run; `.claude/commands/`
  holds milestone.
