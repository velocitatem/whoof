FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN touch README.md \
    && mkdir -p alveslib && touch alveslib/__init__.py \
    && pip install --no-cache-dir . \
    && rm -rf alveslib README.md

COPY alveslib/ ./alveslib/
RUN pip install --no-cache-dir --no-deps .

COPY apps/backend/fastapi/ ./apps/backend/fastapi/
COPY ml/ ./ml/
COPY src/ ./src/

RUN mkdir -p /app/models/weights

ENV PYTHONPATH=/app:/app/apps/backend/fastapi
ENV ML_LATEST_WEIGHTS_PATH=/app/models/weights

HEALTHCHECK --interval=30s --timeout=30s --start-period=60s --retries=3 \
    CMD python -c "import requests; requests.get('http://localhost:8000/health').raise_for_status()" || exit 1

EXPOSE 8000

RUN useradd --create-home --shell /bin/bash app
RUN chown -R app:app /app
USER app
WORKDIR /app/ml
CMD ["uvicorn", "inference:app", "--host", "0.0.0.0", "--port", "8000"]
