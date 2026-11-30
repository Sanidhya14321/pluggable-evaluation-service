FROM python:3.11-slim AS build
ENV PATH=/opt/venv/bin:$PATH
ENV OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY common ./common
COPY evalcore ./evalcore
COPY plugins ./plugins
COPY conformance ./conformance
RUN python -m venv /opt/venv && pip install --no-cache-dir ".[postgres,ml]"
COPY scripts/data/fetch_adult.py ./scripts/data/fetch_adult.py
COPY apps/ml_target/config.yaml ./apps/ml_target/
COPY apps/ml_target/ml_target ./apps/ml_target/ml_target
RUN pip install --no-cache-dir --target /build-deps --no-deps scikit-learn==1.9.1 \
    scipy threadpoolctl joblib narwhals cloudpickle
RUN python scripts/data/fetch_adult.py \
 && PYTHONPATH=/build-deps:apps/ml_target python -m ml_target.data

FROM python:3.11-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PORT=8000 EVAL_WEB_DIR=/app/web EVAL_TESTSETS_DIR=/app/testsets \
    EVAL_CONFIGS_DIR=/app/configs/thresholds
WORKDIR /app
RUN useradd --create-home --uid 10001 app && chown app /app
COPY --from=build /opt/venv /opt/venv
COPY --from=build /app/.cache/ml /app/.cache/ml
COPY common ./common
COPY evalcore ./evalcore
COPY plugins ./plugins
COPY conformance ./conformance
COPY web/templates ./web/templates
COPY configs ./configs
COPY --chown=10001:10001 testsets ./testsets
COPY deploy/neon/migrate.py ./deploy/neon/migrate.py
# The COPY of .cache/ml above created /app/.cache as root. The evaluator writes its LLM response
# caches there at run time (.cache/llm, .cache/llm-sim, .cache/llm-judge), so the directory must
# belong to the app user; the pinned ML data inside stays root-owned and read-only.
RUN chown 10001:10001 /app/.cache
USER app
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn evalcore.api:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers"]
