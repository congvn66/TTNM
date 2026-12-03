# syntax=docker/dockerfile:1.7
#
# Production images, built from the repo root by infra/compose/prod.yml:
#   app    the API, both workers and migrations (one image, different commands)
#   proxy  Caddy with the built web app; HTTPS and same-origin routing to the API
#
# Builds on x86 and on ARM (Oracle Ampere, Apple Silicon) alike.

# ---- web: build the React app ------------------------------------------------
FROM node:20-bookworm-slim AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web/ ./
# VITE_* values are baked into the bundle. The API is called on the page's own
# origin, so VITE_API_URL stays unset.
ARG VITE_AUTH_REQUIRED=true
ENV VITE_AUTH_REQUIRED=${VITE_AUTH_REQUIRED}
RUN npm run build

# ---- proxy: Caddy serving the web app ----------------------------------------
FROM caddy:2-alpine AS proxy
COPY infra/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --from=web /web/dist /srv/web

# ---- app: Python backend ----------------------------------------------------
FROM python:3.12-slim-bookworm AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/models \
    REPORT_QA_RUNTIME_DIR=/data/runtime

# Tesseract with Vietnamese and English reads scanned pages; curl is for the healthcheck.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-vie tesseract-ocr-eng \
        libgl1 libglib2.0-0 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# CPU-only torch first: the default x86 wheel pulls several GB of CUDA libraries
# a server without a GPU never uses. (ARM wheels are CPU-only either way.)
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.6,<3" torchvision

# Dependencies before the code, so a code change does not reinstall them.
COPY pyproject.toml README.md ./
COPY services/backend/src ./services/backend/src
RUN pip install ".[postgres,object-storage,pdf-extraction,docling-deplot]"

# Download the models at build time so the server never fetches them while a user
# waits, then forbid downloads at run time. --build-arg WITH_DEPLOT=true adds
# DePlot (~1 GB), needed only with CHART_READER_BACKEND=deplot.
ARG WITH_DEPLOT=false
COPY scripts/download_models.py ./scripts/download_models.py
RUN python scripts/download_models.py $([ "$WITH_DEPLOT" = "true" ] && echo --deplot)
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

# Migrations read the baseline schema from docs/, at the same place as in the repo.
COPY services/backend/alembic.ini ./services/backend/alembic.ini
COPY services/backend/migrations ./services/backend/migrations
COPY docs/initial-schema.sql ./docs/initial-schema.sql

RUN useradd --create-home --uid 10001 sourcelens \
    && mkdir -p /data/runtime \
    && chown -R sourcelens:sourcelens /data /models
USER sourcelens
VOLUME ["/data/runtime"]
EXPOSE 8000
CMD ["uvicorn", "report_qa.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
