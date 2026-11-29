# chat-bot. Build from the repo root (it needs scripts/data/fetch_banking_data.py and data/banking):
#   docker build -f apps/chat_bot/Dockerfile -t chat-bot .
# At IMAGE BUILD time: BANKING77 + CLINC150 are downloaded at pinned commits and sha256-checked
# (--check also proves data/banking/* rebuilds byte-identically), the pinned embedding model is
# downloaded, and the scope-gate centroids are built. The container then runs offline, and
# CHAT_GATE_STRICT=1 refuses to start with missing or stale centroids.
# The image mirrors the repo layout (/srv/repo/...) so config.yaml's relative paths resolve.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 EVAL_SEED=42 \
    HF_HOME=/srv/repo/apps/chat_bot/.cache/hf \
    CHAT_LLM_CACHE_DIR=/srv/repo/apps/chat_bot/.cache/chat_llm

WORKDIR /srv/repo/apps/chat_bot
COPY apps/chat_bot/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY scripts/data/fetch_banking_data.py /srv/repo/scripts/data/fetch_banking_data.py
COPY data/banking /srv/repo/data/banking
RUN python /srv/repo/scripts/data/fetch_banking_data.py --check

COPY apps/chat_bot/ ./
COPY common ./common
RUN python -m chat_bot.scope_gate

RUN useradd --create-home app && chown -R app /srv
USER app
ENV CHAT_GATE_STRICT=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8000
CMD ["sh", "-c", "uvicorn chat_bot.app:app --host 0.0.0.0 --port ${PORT}"]
