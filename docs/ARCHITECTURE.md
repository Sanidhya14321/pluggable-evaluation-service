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

## Option C: the ml plugin and ml_target
```mermaid
flowchart LR
  subgraph DATA["data (not committed)"]
    RAW[".cache/raw/adult.{data,test}<br/>sha256-pinned UCI files"]
    SPL[".cache/ml/{train,valid,test}.parquet<br/>+ manifest.json (content_sha256)"]
  end
  subgraph TARGET["apps/ml_target (own service)"]
    D[data.py<br/>clean · 80/20 split · test held out]
    TR[train.py<br/>train + valid only]
    M[("models/&lt;name&gt;/model.joblib<br/>model + serving settings (threshold…)")]
    A[app.py<br/>POST /predict · /models · /health]
  end
  subgraph PLUGIN["plugins/ml"]
    TSET["testsets/ml/adult_test@v1<br/>17 cases = batches of 1,000 rows<br/>(hash-pinned refs, no rows)"]
    CON[connector.py<br/>rows + ids → /predict]
    DS[dataset.py<br/>load + verify content_sha256]
    CHK[checks.py + metrics.py<br/>auc · f1 · accuracy · ece · fairness · psi]
  end
  RAW --> D --> SPL
  SPL -- "train, valid" --> TR --> M --> A
  TSET --> CON
  DS -- "test rows (features only)" --> CON
  CON -- "HTTP: rows, ids" --> A
  A -- "proba, label, echoed id,<br/>model_sha256, threshold" --> CON
  DS -- "labels, groups, reference" --> CHK
  CON -- Observation --> CHK
```
- **The target never sees labels**, and the test set never contains rows: both sides verify
  the same `content_sha256`.
- **Training cannot read the held-out split** (`load_split("test")` needs `allow_test`).
- **Alignment is checked** against the ids the target echoes.
- **The served artefact identifies itself:** `model_sha256` is recorded as each run's target
  version.
