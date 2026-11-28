# Technical notes

## Core contract
| Piece | Where | Notes |
|---|---|---|
| `Case`, `TestSet`, `TargetConfig`, `Observation`, `Verdict` | `evalcore/models.py` | pydantic v2 |
| `Run`, `Result`, `ObservationRecord` | `evalcore/models.py` | SQLModel tables |
| `Connector`, `Check`, `Plugin`, `@check` | `evalcore/registry.py` | entry-point group `evalcore.plugins` |
| `CheckContext` (`ref`, `ref_run`, `threshold`, `bootstrap`) | `evalcore/runner.py` | handed to every check |
| thresholds → status → certified | `evalcore/decide.py` | |

## Decisions
- **Verdict is the metric.** A run-level check returns a `Verdict` carrying `value`/`ci`;
  `Metric` is an alias of `Verdict` so the documented interface holds without a second type.
- **The runner is the only catch-all.** Connector exceptions become a `__connector__` error
  result for that case *and* an `error` for every case-level check on it; check exceptions
  become `error`. A check returning something that is not a `Verdict` is also an `error`.
- **Decision is stored on the Run** (`decision_json`). The report shows the decision as made
  at run time, even if thresholds change later.
- **Published files are read-only on disk and checksum-verified on every load.** A tampered
  file is refused, not silently re-hashed.
- **Report UI** is FastAPI + Jinja (no JS build) — three pages give the two-click path.

## Assumptions
- **Case-level aggregation.** A case-level check passes when
  `pass / (pass + fail + error) >= min_pass_rate` (default 1.0), with NA cases excluded from
  numerator and denominator. Any `error` makes the check fail, whatever `min_pass_rate` is.
- **Threshold boundary passes:** `value == min` or `value == max` counts as pass.
- **All-NA.** A check with no applicable cases has status `na` and does not block. A run
  with *no* required check passing (for example, everything NA) is **not** certified.
- **Unconfigured checks are required.** A check the plugin runs but that has no entry in the
  YAML counts as required. Calling `ctx.threshold()` without `min`/`max` configured raises,
  so the result is `error`.
- **A configured check that produced no results fails.** This catches a renamed or removed
  check.
- **Every case starts unreviewed**, whatever its `source`. Only a human runs
  `evalcore testset review`.
- **Forked cases keep their `reviewed` flag.** New cases added to a fork start unreviewed.
- **Publish deletes the draft.** The only route to a new version is `fork` → edit → `publish`.
  Publishing a set identical to the latest version is refused.
- **Low confidence:** `n < 30`, or the 95% CI straddles a threshold. This is shown on the
  check and does not change the verdict.
- **CLI exit code 2** means the run could not start. It is distinct from "not certified" (1).

## Trade-offs / cuts
- `SQLModel.metadata.create_all` instead of migrations (fine for SQLite / first deploy).
- The bootstrap is percentile-based (not BCa). It is simple and seeded, which is enough at n ≤ a few thousand.
