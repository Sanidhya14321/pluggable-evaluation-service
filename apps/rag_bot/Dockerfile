# rag-bot. Build from the repo root (it needs data/policies):
#   docker build -f apps/rag_bot/Dockerfile -t rag-bot .
# The embedding model (pinned revision) is downloaded and the index built at IMAGE BUILD time,
# so cold starts are fast and the container runs offline with RAG_INDEX_STRICT=1.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 \
    RAG_CORPUS_DIR=/srv/data/policies \
    RAG_CACHE_DIR=/srv/app/.cache/index \
    RAG_LLM_CACHE_DIR=/srv/app/.cache/llm \
    HF_HOME=/srv/app/.cache/hf

WORKDIR /srv/app
COPY apps/rag_bot/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY data/policies /srv/data/policies
COPY apps/rag_bot/ /srv/app/
COPY common /srv/app/common
RUN python -m rag_bot.index

RUN useradd --create-home app && chown -R app /srv
USER app
ENV RAG_INDEX_STRICT=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8000
CMD ["sh", "-c", "uvicorn rag_bot.app:app --host 0.0.0.0 --port ${PORT}"]
