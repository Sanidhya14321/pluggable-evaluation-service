# ml-target. Build from the repo root (it needs scripts/data/fetch_adult.py):
#   docker build -f apps/ml_target/Dockerfile -t ml-target .
# The data is fetched (sha256-verified), cleaned and split, and BOTH models are trained at IMAGE
# BUILD time, so the image serves fixed, hash-checked artefacts and runs offline.
# The image mirrors the repo layout (/srv/repo/apps/ml_target, /srv/repo/scripts/data), so the
# relative paths in config.yaml and the fetch script resolve exactly as they do locally.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 EVAL_SEED=42

WORKDIR /srv/repo/apps/ml_target
COPY apps/ml_target/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt httpx

COPY scripts/data/fetch_adult.py /srv/repo/scripts/data/fetch_adult.py
COPY apps/ml_target/ ./
COPY common ./common
RUN python /srv/repo/scripts/data/fetch_adult.py \
 && python -m ml_target.data \
 && python -m ml_target.train

RUN useradd --create-home app && chown -R app /srv
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn ml_target.app:app --host 0.0.0.0 --port ${PORT}"]
