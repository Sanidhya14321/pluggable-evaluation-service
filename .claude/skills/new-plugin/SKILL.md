---
name: new-plugin
description: Steps to add a new application type (connector + checks + target app) to the evaluation service without changing evalcore/.
---
# Adding a plugin

1. Copy `plugins/echo/` to `plugins/<name>/` as the template.
2. `connector.py`: implement `Connector.invoke(case, target) -> Observation`. Measure
   `latency_ms` with `time.perf_counter`; set `ttft_ms` for streaming targets. Put the full raw
   response in `raw` — it is the evidence the report links to.
3. `checks.py`: one function/class per check (see `new-check` skill).
4. `plugin.py`: register connector + checks; add entry point in `pyproject.toml`
   under `[project.entry-points."evalcore.plugins"]`.
5. `configs/thresholds/<name>.yaml`: one entry per check `{min|max: x, required: true}`.
6. Build the target under `apps/<name>/` as its own FastAPI service + Dockerfile.
7. Create the test set via the `testset-publish` skill.
8. Run `/eval-run`, then ask the `core-guardian` agent to review.
9. Verify: `git diff --stat main -- evalcore/` must be empty.
