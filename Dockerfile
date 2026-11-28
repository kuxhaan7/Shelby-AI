# ── Stage 0: dashboard build ─────────────────────────────────────────────────
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ── Stage 1: build ───────────────────────────────────────────────────────────
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential gcc g++ libffi-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# CPU-only PyTorch first: on Linux the default download includes GPU libraries (several GB)
# that Cloud Run can't use. 2.2.2 is the version Shelby is tested with.
RUN pip install --no-cache-dir --prefix=/install torch==2.2.2 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ── Stage 2: runtime ─────────────────────────────────────────────────────────
FROM python:3.11-slim

COPY --from=builder /install /usr/local

WORKDIR /app
COPY . .
# The owner-only dashboard, built in the web stage; main.DASHBOARD_DIR serves it from web/dist.
COPY --from=web /web/dist /app/web/dist

# Download the two search models at build time, so a new instance starts without fetching
# them from the internet, then forbid downloads at run time.
ENV HF_HOME=/app/.hf_cache
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
from shelby.rag.embedder import MODEL_NAME; from shelby.rag.reranker import RERANK_MODEL; \
SentenceTransformer(MODEL_NAME); CrossEncoder(RERANK_MODEL)"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

# FastAPI serves the web UI and API. PORT is set by Cloud Run and Railway; default to 8000 for local.
CMD ["sh", "-c", "uvicorn shelby.api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
