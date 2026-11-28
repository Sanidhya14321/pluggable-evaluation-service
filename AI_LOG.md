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
