# evalcore-api: FastAPI + report UI. Plugins are installed alongside the core and found via
# entry points; published test sets and thresholds ship in the image and are mirrored into
# the database at startup (so an empty Postgres is seeded automatically).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    EVAL_WEB_DIR=/app/web \
    EVAL_TESTSETS_DIR=/app/testsets \
    EVAL_CONFIGS_DIR=/app/configs/thresholds

WORKDIR /app
COPY pyproject.toml README.md ./
COPY evalcore ./evalcore
COPY plugins ./plugins
COPY common ./common
RUN pip install --no-cache-dir ".[postgres]"

COPY web/templates ./web/templates
COPY configs ./configs
COPY testsets ./testsets

RUN useradd --create-home app && chown -R app /app
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn evalcore.api:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers"]
