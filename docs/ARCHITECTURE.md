# Architecture

## Core / plugin boundary
```mermaid
flowchart LR
  subgraph CORE["evalcore/ (app-agnostic)"]
    TS[testsets.py<br/>draft · review · publish · checksum]
    REG[registry.py<br/>entry-point discovery]
    RUN[runner.py<br/>try/except → error]
    DEC[decide.py<br/>thresholds YAML → certified]
    ST[stats.py<br/>p50/p95 · bootstrap CI]
    REP[report.py]
    API[api.py + web/]
    CLI[cli.py<br/>exit 0 / 1]
  end
  subgraph PLUGINS["plugins/ (one per app type)"]
    ECHO[echo]
    RAG[rag]
    ML[ml]
    CHAT[chat]
  end
  subgraph APPS["apps/ (systems under test, separate services)"]
    RB[rag_bot]
    MT[ml_target]
    CB[chat_bot]
  end
  PLUGINS -- "imports Verdict, @check, Plugin" --> CORE
  REG -. "entry points: evalcore.plugins" .-> PLUGINS
  RAG -- HTTP --> RB
  ML -- HTTP --> MT
  CHAT -- "HTTP /v1/chat/completions" --> CB
```
Dependencies point one way: plugins import the core and the core never imports plugins.
`tests/test_architecture.py` enforces this.

## One run
```mermaid
sequenceDiagram
  participant U as evalcore run (CLI)
  participant T as testsets
  participant R as runner
  participant C as plugin.connector
  participant K as plugin.checks
  participant D as decide
  participant DB as SQLite/Postgres
  U->>T: load_published(name@v) + verify checksum
  U->>R: run(set, plugin, target, thresholds, seed)
  loop each case
    R->>C: invoke(case, target)
    C-->>R: Observation (or exception → __connector__ error)
  end
  loop each check
    R->>K: evaluate(case, obs, ctx)  /  evaluate(cases, obs_list, ctx)
    K-->>R: Verdict (or exception → error)
  end
  R->>D: decide(results, thresholds)  (NA excluded, error = fail)
  R->>DB: Run + Results + Observations
  U-->>U: exit 0 certified / 1 not
```
