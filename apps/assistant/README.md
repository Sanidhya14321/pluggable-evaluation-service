# Northwind Assistant (Part 5)

One conversation over three independent, certified services. A thin orchestrator: it routes
each turn to exactly one tool and composes the answer from that tool's result only.

| tool | service | endpoint |
|---|---|---|
| `policy_lookup` | rag_bot (`RAG_URL`) | `POST /ask?profile=baseline` |
| `bank_faq` | chat_bot (`CHAT_URL`) | `POST /v1/chat/completions` (`northwind-faq`, non-streaming) |
| `eligibility_estimate` | ml_target (`ML_URL`) | `POST /predict?model=gbm`, fields from `GET /models` |

```bash
make serve-rag serve-ml-target serve-chat      # the three services (8001 / 8002 / 8003)
ASSISTANT_LLM_SEED= make serve-assistant       # :8004 ("" omits seed: Gemini rejects it)
curl -s localhost:8004/v1/chat/completions -H 'content-type: application/json' \
  -d '{"model":"northwind-assistant","messages":[{"role":"user","content":"What is the hotel limit for travel?"}]}' -i
curl -s localhost:8004/traces/<X-Trace-Id>     # route, tool calls, composer decision
```

Routing: keyword rules first (`config.yaml` `router:`), and the pinned LLM by function calling
only when zero or several keyword sets match. Design notes: `docs/TECHNICAL.md` (Option D).
