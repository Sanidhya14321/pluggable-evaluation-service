# Technical notes

## Core contract
| Piece | Where |
|---|---|
| `Case`, `TestSet`, `TargetConfig`, `Observation`, `Verdict` | `evalcore/models.py` (pydantic) |
| `TestSetRecord`, `Run`, `Result` tables | `evalcore/db.py` (SQLModel) |
| `Connector`, `Check`, `@check`, `Plugin`, `CheckContext` | `evalcore/plugin_api.py` |
| entry-point discovery (`evalcore.plugins`) | `evalcore/registry.py` |
| run loop, built-in latency metrics, `execute()` | `evalcore/runner.py` |
| thresholds → status → certified | `evalcore/decide.py` |
| p50/p95, seeded bootstrap | `evalcore/stats.py` |

## Decisions
- **Verdict is the metric.** A run-level check returns a `Verdict` carrying `value` and `ci`.
  `Metric` is an alias, so the documented interface holds without a second type.
- **The runner is the only catch-all.**
  - A connector exception is recorded as a `__connector__` error for that case, and every
    case-level check on that case becomes `error`.
  - A check exception, a non-`Verdict` return, or a `Verdict` that fails re-validation becomes
    `error`.
  - The runner rejects an Observation with NaN, inf or negative latency at the connector
    boundary, so one bad sample can't crash the whole run.
- **Built-in run metrics.** Latency and TTFT p50/p95 are computed for every run (`metrics_json`).
  They become gated checks (`latency_p95_ms`, …) only when the thresholds YAML names them. With
  no samples, the metric is `null` and a configured gate is NA.
- **The decision is stored on the Run** (`decision_json`). The report shows the decision as made
  at run time, even if the thresholds change later.
- **Test set integrity uses two witnesses.**
  - The published file is read-only, and its checksum is verified on load.
  - The file must match its `name@version`.
  - The database keeps a copy of every published set. `execute()` refuses to run when the two
    disagree, which catches a file rewritten with a fresh checksum.
- **Review is pinned to content.** `review` records `reviewed_hash`, the sha256 of the case
  without reviewer fields. Editing a case afterwards, in a draft or a fork, makes it unreviewed
  again.
- **The report UI** is FastAPI + Jinja with no JS build. Run page → failing check → failing case.

## Assumptions
- **Checksum scope:** canonical JSON of the cases, with reviewer metadata (`reviewed`,
  `reviewed_by`, `reviewed_hash`) excluded, as the brief specifies. Case order counts.
  Reviewing never changes the checksum.
  Set metadata is outside the checksum, because the brief defines it over cases. It is
  protected in other ways:
  - `name` and `version` must match the file path.
  - `plugin` is checked against the database copy and against the requested plugin.
  - `description` and `published_at` are informational only.
- **Case-level aggregation:** pass rate = `pass / (pass + fail + error)`, with NA left out of
  both numerator and denominator. Any `error` makes the check `error`, whatever
  `min_pass_rate` is. An error summary carries no value; the counts explain it.
- **`min_pass_rate` must be in (0, 1].** A value of 0 or less would certify a check that fails
  every case, so it is rejected at load time.
- **The threshold boundary passes:** `value == min` or `value == max` counts as pass.
- **Certification:** no required check is `fail` or `error`, and at least one required check is
  `pass`. Required checks that are NA are left out of certification. A run where everything is
  NA is **not** certified. `low_confidence` (n < 30, or the CI straddles the threshold) is shown
  but does not block certification.
- **Unconfigured checks are required.** A check that has no `min` or `max` configured and calls
  `ctx.threshold()` raises, so the result is `error`. A configured check that produced no
  results fails, which catches a renamed or removed check.
- **Config errors are exit 2 / HTTP 400:** unknown plugin, unpublished or tampered set,
  database copy disagreeing with the file, and missing, malformed or dishonest thresholds YAML.
- **Exit codes:** 2 means the run could not start. It is distinct from 1, "not certified".
- **Concurrency:** runs are serialised with a process-wide lock, because seeding and LLM-usage
  tracking are global. This is acceptable for synchronous `POST /runs`.

## Trade-offs / cuts
- `SQLModel.metadata.create_all` instead of migrations.
- A percentile bootstrap rather than BCa: it is simple and seeded.
- Echo bodies over 1 MB raise, so the result is `error` rather than a body silently truncated
  before checking. The stored raw evidence keeps a 4000-character preview plus the full length.
