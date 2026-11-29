# chat_bot: Northwind Bank FAQ assistant (Option B target)

An OpenAI-compatible endpoint (`/v1/chat/completions` with streaming, `/v1/models`) for a
**fictional** bank. Scope: [`SCOPE.md`](SCOPE.md). Facts: [`knowledge/faq.md`](knowledge/faq.md)
(its only source).

```bash
make chat-gate                      # fetch BANKING77/CLINC150 (pinned) + build scope-gate centroids
CHAT_LLM_SEED= CHAT_LLM_MIN_INTERVAL_S=4.2 make serve-chat   # :8003 (Gemini free tier settings)
python - <<'PY'
from openai import OpenAI
c = OpenAI(base_url="http://127.0.0.1:8003/v1", api_key="unused")
for ch in c.chat.completions.create(model="northwind-faq", stream=True,
        messages=[{"role": "user", "content": "How long does card delivery take?"}]):
    print(ch.choices[0].delta.content or "", end="")
PY
```

| model (profile) | guardrails |
|---|---|
| `northwind-faq` | input → courtesy → scope gate (+ LLM classifier for the uncertain band) → generation → output check |
| `northwind-faq-naive` | input → courtesy → generation (no scope gate, no output check) |

Each reply carries `x_guardrail: {decision, layer, reason}`, a debugging hint only. Design,
determinism and trade-offs are covered in `docs/TECHNICAL.md` → Option B.

Docker: `docker build -f apps/chat_bot/Dockerfile -t chat-bot .`, run from the repo root. The
data, the model and the centroids are all fixed at build time.
