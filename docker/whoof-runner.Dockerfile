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

COPY ml/ ./ml/
COPY apps/backend/fastapi/ ./apps/backend/fastapi/

ENV PYTHONPATH=/app:/app/apps/backend/fastapi
ENV RECOVERY_DATA_DIR=/data

WORKDIR /app/apps/backend/fastapi

CMD ["python", "-m", "app.jobs.daily_run"]
