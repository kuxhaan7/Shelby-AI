# ── Stage 1: build ───────────────────────────────────────────────────────────
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential gcc g++ libffi-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ── Stage 2: runtime ─────────────────────────────────────────────────────────
FROM python:3.11-slim

COPY --from=builder /install /usr/local

WORKDIR /app
COPY . .

# FastAPI serves the web UI and API. PORT is set by Cloud Run and Railway; default to 8000 for local.
CMD ["sh", "-c", "uvicorn shelby.api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
