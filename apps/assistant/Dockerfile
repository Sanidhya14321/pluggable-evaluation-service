# Build from the repository root.
FROM python:3.11-slim AS build
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN python -m venv /opt/venv && mkdir -p /opt/assets
WORKDIR /srv/repo/apps/assistant
COPY apps/assistant/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/assistant/ ./

FROM python:3.11-slim
ARG GIT_SHA=local
ENV GIT_SHA=$GIT_SHA PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 PORT=8000 EVAL_SEED=42 TARGET_APP=assistant.app:app \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
ENV ASSISTANT_ENV_FILE=/nonexistent ASSISTANT_LLM_CACHE_DIR=/home/app/.cache/llm
RUN useradd --create-home --uid 10001 app \
    && install -d -m 0700 -o app -g app /home/app/.cache/llm
WORKDIR /srv/repo/apps/assistant
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/assets /opt/assets
COPY --from=build --chown=10001:10001 /srv/repo/apps/assistant ./
COPY common ./common
COPY deploy/targets/serve.py ./container_serve.py
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=60s --retries=4 \
    CMD python -c 'import os, urllib.request; urllib.request.urlopen("http://127.0.0.1:" + os.environ["PORT"] + "/health", timeout=3).close()'
CMD ["sh", "-c", "exec uvicorn container_serve:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers --workers 2"]
