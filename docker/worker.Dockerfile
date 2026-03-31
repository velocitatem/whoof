FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN touch README.md \
    && mkdir -p alveslib && touch alveslib/__init__.py \
    && pip install --no-cache-dir . \
    && rm -rf alveslib README.md

COPY alveslib/ ./alveslib/
RUN pip install --no-cache-dir --no-deps .

COPY apps/backend/fastapi/ ./apps/backend/fastapi/
RUN mkdir -p ./worker/
COPY apps/worker/ ./worker/
COPY src/ ./src/

ENV PYTHONPATH=/app:/app/apps/backend/fastapi
ENV RECOVERY_DATA_DIR=/data

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import redis; r=redis.from_url('redis://redis:6379'); r.ping()" || exit 1

RUN useradd --create-home --shell /bin/bash app
RUN chown -R app:app /app
USER app
WORKDIR /app
CMD ["celery", "-A", "worker.worker:app", "worker", "--loglevel=info"]
