# Build from the repository root.
FROM python:3.11-slim AS build
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN python -m venv /opt/venv && mkdir -p /opt/assets
WORKDIR /srv/repo/apps/rag_bot
COPY apps/rag_bot/requirements.txt ./
RUN sed -E '/^(--extra-index-url|sentence-transformers|torch)/d' requirements.txt > /tmp/requirements.txt \
 && pip install --no-cache-dir -r /tmp/requirements.txt fastembed==0.9.1
COPY apps/rag_bot/ ./
COPY deploy/targets/fetch_assets.py /tmp/fetch_assets.py
ARG BGE_ONNX_REVISION=aa8f8b060edb00e03bfdd08813a2949946c8ba55
RUN python /tmp/fetch_assets.py onnx Qdrant/bge-small-en-v1.5-onnx-Q "$BGE_ONNX_REVISION" /opt/assets/bge
ENV RAG_ONNX_PATH=/opt/assets/bge BGE_ONNX_REVISION=$BGE_ONNX_REVISION
COPY data/policies /opt/bundled-policies
ARG HF_CORPUS_REPO
ARG HF_CORPUS_REVISION
RUN mkdir -p /srv/repo/data
RUN --mount=type=secret,id=hf_token \
 if [ -n "$HF_CORPUS_REPO$HF_CORPUS_REVISION" ]; then \
   python /tmp/fetch_assets.py corpus "$HF_CORPUS_REPO" "$HF_CORPUS_REVISION" /srv/repo/data/policies; \
 else cp -R /opt/bundled-policies /srv/repo/data/policies; fi
RUN python -m rag_bot.index

FROM python:3.11-slim
ARG GIT_SHA=local
ENV GIT_SHA=$GIT_SHA PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 PORT=8000 EVAL_SEED=42 TARGET_APP=rag_bot.app:app \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
ARG BGE_ONNX_REVISION=aa8f8b060edb00e03bfdd08813a2949946c8ba55
ENV BGE_ONNX_REVISION=$BGE_ONNX_REVISION HF_HUB_OFFLINE=1
ENV RAG_ONNX_PATH=/opt/assets/bge RAG_INDEX_STRICT=1 RAG_LLM_CACHE_DIR=.cache/llm
RUN useradd --create-home --uid 10001 app
WORKDIR /srv/repo/apps/rag_bot
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/assets /opt/assets
COPY --from=build --chown=10001:10001 /srv/repo/apps/rag_bot ./
COPY common ./common
COPY deploy/targets/serve.py ./container_serve.py
COPY --from=build /srv/repo/data /srv/repo/data
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=60s --retries=4 \
    CMD python -c 'import os, urllib.request; urllib.request.urlopen("http://127.0.0.1:" + os.environ["PORT"] + "/health", timeout=3).close()'
CMD ["sh", "-c", "exec uvicorn container_serve:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers --workers 1"]
