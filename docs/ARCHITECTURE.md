# Architecture

## Core / plugin boundary
```mermaid
flowchart LR
  subgraph CORE["evalcore/ (app-agnostic)"]
    API_[plugin_api.py<br/>Connector · Check · @check · CheckContext]
    REG[registry.py<br/>entry points]
    TS[testsets.py<br/>review · publish · fork · checksum]
    RUN[runner.py<br/>try/except → error · p50/p95]
    DEC[decide.py<br/>thresholds YAML → certified]
    ST[stats.py]
    DB[(db.py<br/>testset · run · result)]
    WEB[api.py + web/<br/>JSON + two-click UI]
    CLI[cli.py<br/>exit 0 / 1 / 2]
  end
  subgraph PLUGINS["plugins/"]
    ECHO[echo]
    RAG[rag]
    ML[ml]
    CHAT[chat]
  end
  subgraph APPS["apps/ (separate services)"]
    ET[echo_target]
    RB[rag_bot]
    MT[ml_target]
    CB[chat_bot]
  end
  PLUGINS -- "import Verdict, @check, Plugin" --> API_
  REG -. "entry points: evalcore.plugins" .-> PLUGINS
  ECHO -- HTTP GET --> ET
  RAG -- HTTP --> RB
  ML -- HTTP --> MT
  CHAT -- "HTTP /v1/chat/completions" --> CB
```
Dependencies point one way: plugins import the core, and the core never imports plugins.
`tests/test_architecture.py` enforces this.

## One run
```mermaid
sequenceDiagram
  participant U as CLI / POST /runs
  participant X as runner.execute
  participant T as testsets + db
  participant C as plugin.connector
  participant K as plugin.checks
  participant D as decide
  U->>X: plugin, set@version, target
  X->>T: load_published (checksum + name@version) · db.check_testset
  loop each case
    X->>C: invoke(case, target)
    C-->>X: Observation (exception / bad latency → __connector__ error)
  end
  loop each check
    X->>K: evaluate(case, obs, ctx) or evaluate(cases, obs_list, ctx)
    K-->>X: Verdict (exception / invalid → error)
  end
  X->>X: latency/ttft p50/p95 (+ gates from YAML)
  X->>D: decide(results, thresholds)  NA excluded · error = fail
  X->>T: save testset + run + results (one transaction)
  X-->>U: report · exit 0 certified / 1 not
```
