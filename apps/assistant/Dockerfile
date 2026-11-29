# assistant: the Part 5 orchestrator. Thin: no models, no data, just HTTP clients to rag-bot,
# chat-bot and ml-target (RAG_URL, CHAT_URL, ML_URL) and its trace store.
#   docker build -f apps/assistant/Dockerfile -t assistant apps/assistant
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 EVAL_SEED=42 \
    ASSISTANT_LLM_CACHE_DIR=/srv/assistant/.cache/assistant_llm \
    ASSISTANT_ENV_FILE=/nonexistent

WORKDIR /srv/assistant
COPY apps/assistant/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/assistant/ ./
COPY common ./common

RUN useradd --create-home app && mkdir -p .cache && chown -R app /srv
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn assistant.app:app --host 0.0.0.0 --port ${PORT}"]
