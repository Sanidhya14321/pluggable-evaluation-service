# Architecture

## Components (frontend, backend, data store, LLM, applications under test)

```mermaid
flowchart LR
  subgraph FE[Frontend]
    ui[Report UI<br/>/ui/runs · /ui/releases<br/>Jinja, no JS build]
    play[Playground<br/>assistant /ui/playground]
    cli[evalcore CLI<br/>run · release · testset]
  end
  subgraph BE[Backend: evalcore-api, FastAPI]
    subgraph CORE[CORE: app-agnostic]
      runner[runner] --> decide[decide] --> report[report]
      ts[testsets<br/>checksum · review gate]
      rel[release]
    end
    subgraph PLUG[PLUGINS: one per app type]
      prag[rag] ~~~ pml[ml] ~~~ pchat[chat] ~~~ passt[assistant]
    end
  end
  db[(Data store<br/>SQLite local / Postgres prod<br/>runs · results · releases · test sets)]
  llm{{LLM<br/>Gemini gemini-3.5-flash-lite<br/>one LLM_* config + fallback key}}
  subgraph AUT[Applications under test]
    rag[rag-bot] ~~~ ml[ml-target] ~~~ chat[chat-bot] ~~~ asst[assistant]
  end
  ui --> BE
  cli --> BE
  BE --> db
  runner -->|entry points| PLUG
  PLUG -->|HTTP| AUT
  rag & chat & asst --> llm
  pchat -.->|judge + simulated user| llm
  play --> asst
```

The **core ends at `plugin_api.py`**. Everything inside CORE knows only `Case`, `Observation`,
`Verdict` and thresholds. Each plugin owns its connector and checks, and adding one needs no
core change (`tests/test_architecture.py`).

## One evaluation run, numbered

```mermaid
sequenceDiagram
  autonumber
  participant U as CLI / POST /runs
  participant C as core (runner)
  participant T as test set (frozen)
  participant P as plugin connector + checks
  participant A as app under test
  participant D as decide + db
  U->>C: evalcore run --plugin --set --target
  C->>T: load published set, verify checksum (file + DB copy)
  loop every case
    C->>P: connector.invoke(case, target)
    P->>A: HTTP request(s)
    A-->>P: response (+ raw evidence, latency/TTFT)
    C->>P: each check → Verdict (pass/fail/na/error); a crash → error
  end
  C->>D: thresholds YAML → per-check status → certified?
  D-->>U: report JSON + /ui/runs/{id}; exit 0 certified / 1 not
```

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

## Part 5: the five services

```mermaid
flowchart LR
  user([User]) -->|/v1/chat/completions<br/>X-Session-Id| asst
  subgraph asst[assistant :8004]
    guard[guard<br/>injection · PII] --> route[router<br/>rules → LLM function call]
    route --> tools{one tool}
    tools --> compose[compose<br/>citation check · ML template]
    mem[(sessions · traces<br/>SQLite / Postgres)]
  end
  tools -->|policy_lookup| rag[rag-bot :8001<br/>POST /ask]
  tools -->|bank_faq| chat[chat-bot :8003<br/>/v1/chat/completions]
  tools -->|eligibility_estimate| ml[ml-target :8002<br/>POST /predict?model=gbm]
  compose --> user
  route -.-> mem
  compose -.->|X-Trace-Id| mem
```

The assistant is thin: it calls the three services' public endpoints and copies none of their
logic. Every turn is traced (route, tool inputs and outputs, latency, composer decision).

## Evaluation: core → plugins → targets

```mermaid
flowchart LR
  cli[evalcore run / release] --> runner
  subgraph core[evalcore: app-agnostic]
    runner --> decide --> db[(runs · results · releases)]
  end
  runner -->|entry points| p_rag[plugins/rag] & p_ml[plugins/ml] & p_chat[plugins/chat] & p_asst[plugins/assistant]
  p_asst -. imports ChatConnector .-> p_chat
  p_rag --> rag[rag-bot]
  p_ml --> ml[ml-target]
  p_chat --> chat[chat-bot] & asst[assistant]
  p_asst --> asst
  p_asst -.->|GET /traces/id| asst
```

## Release certification

```mermaid
flowchart TD
  m[release.yaml<br/>components: plugin, set, target, target_version, required] --> each{for each component}
  each --> key[key = plugin + test-set checksum<br/>+ target_version + config hash]
  key -->|finished run with that key| reuse[reuse run]
  key -->|none, or --force-rerun| run[runner.execute]
  reuse --> agg
  run --> agg[certified = every REQUIRED component certified<br/>optional ones never block]
  agg --> rec[(Release record)] --> ui[/ui/releases/id → /ui/runs/run → check → case/]
```

## Deployment topology

Vercel signs reviewers in with GitHub OAuth and proxies reports to Render using the signed-in reviewer’s short-lived token. The same frontend uses a server-side route to reach the Assistant. Render's
runner API uses a scoped machine key and allows evaluation traffic only to the six configured
HTTPS target origins. Caddy routes those origins to containers on one EC2 instance in Sydney.
Render and Neon run in Singapore. The VM uses Session Manager for access. GitHub Actions
builds SHA-tagged images and deploys through SSM after assuming an AWS role through OIDC.

Neon has an `evalcore` schema for test sets, audit events, runs, results and releases, and an
`assistant` schema for conversation sessions and traces. Review
[the deployment runbook](../deploy/README.md) for the topology diagram and startup order.

## Extensions: conformance and history (outside the core)

```mermaid
flowchart LR
  subgraph core[evalcore — app-agnostic]
    API[FastAPI app] -->|entry points: evalcore.plugins| P[plugins]
    API -->|entry points: evalcore.extensions<br/>read-only, behind read permission| X
  end
  subgraph X[conformance/ package]
    CR[/conformance/*/] --- ST[(conformance_runs<br/>conformance_results)]
    HR[/history/releases/] --- CT[(run · result · release<br/>read via evalcore models)]
    QR[/quality/*/] --- TR[(test_results)]
  end
  CLI[conformance check] -->|10 check types| RB[rulebook.yaml]
  CLI --> ST
  CI[GitHub Actions] -->|ingest-junit| TR
  CI -->|conformance.yml push + nightly| CLI
  WEB[web: /conformance /history /quality / /about] --> API
```

- **Boundary:** `conformance/` imports `evalcore` (db models, test sets); `evalcore/` never
  imports `conformance/`. Removing the entry points removes the routes and nothing else.
- **The checker** reads the repo, runs the test suites, calls the live or local API and web
  over HTTP, and runs read-only SQL. It writes reports and evidence under
  `conformance/reports|evidence/` and stores one history row per run.
