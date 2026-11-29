FROM python:3.11-slim
WORKDIR /app
COPY apps/echo_target/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/echo_target/main.py .
COPY common ./common
ENV PORT=8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT}"]
