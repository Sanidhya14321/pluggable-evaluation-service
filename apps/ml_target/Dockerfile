# Build from the repository root.
FROM python:3.15-slim AS build
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
RUN python -m venv /opt/venv && mkdir -p /opt/assets
WORKDIR /srv/repo/apps/ml_target
COPY apps/ml_target/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt 'huggingface_hub>=1,<2' httpx
COPY apps/ml_target/ ./
COPY deploy/targets/fetch_assets.py /tmp/fetch_assets.py
COPY scripts/data/fetch_adult.py /srv/repo/scripts/data/fetch_adult.py
ARG HF_ADULT_REPO
ARG HF_ADULT_REVISION
ARG HF_MODEL_REPO
ARG HF_MODEL_REVISION
RUN --mount=type=secret,id=hf_token \
 if [ -n "$HF_MODEL_REPO$HF_MODEL_REVISION" ]; then \
   python /tmp/fetch_assets.py models "$HF_MODEL_REPO" "$HF_MODEL_REVISION" models; \
 else \
   if [ -n "$HF_ADULT_REPO$HF_ADULT_REVISION" ]; then \
     python /tmp/fetch_assets.py adult "$HF_ADULT_REPO" "$HF_ADULT_REVISION" /srv/repo/.cache/raw \
     && python /srv/repo/scripts/data/fetch_adult.py --check; \
   else python /srv/repo/scripts/data/fetch_adult.py; fi \
   && python -m ml_target.data && python -m ml_target.train; fi
COPY common ./common
RUN python -c 'from pathlib import Path; from ml_target.app import load_models; assert {"gbm", "logreg"} <= load_models(Path("models")).keys()'

FROM python:3.15-slim
ARG GIT_SHA=local
ENV GIT_SHA=$GIT_SHA PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 PORT=8000 EVAL_SEED=42 TARGET_APP=ml_target.app:app \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN useradd --create-home --uid 10001 app
WORKDIR /srv/repo/apps/ml_target
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/assets /opt/assets
COPY --from=build --chown=10001:10001 /srv/repo/apps/ml_target ./
COPY common ./common
COPY deploy/targets/serve.py ./container_serve.py
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=60s --retries=4 \
    CMD python -c 'import os, urllib.request; urllib.request.urlopen("http://127.0.0.1:" + os.environ["PORT"] + "/health", timeout=3).close()'
CMD ["sh", "-c", "exec uvicorn container_serve:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers --workers 2"]
