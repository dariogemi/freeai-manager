# Stage 1: Build static React Ingress UI (run natively on host arch; dist/ is arch-independent)
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend-builder
WORKDIR /ui
COPY freeai_manager/frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY freeai_manager/frontend/ ./
RUN npm run build

# Stage 2: Lightweight Python 3.12 runtime (optimized for Raspberry Pi 5 aarch64 & amd64)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    SHARE_IMPORT_DIR=/share/freeai_manager/import \
    CATALOG_PATH=/app/catalog/providers.json \
    STATIC_DIR=/app/static \
    PORT=8099

WORKDIR /app

COPY freeai_manager/backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY catalog/ /app/catalog/
COPY freeai_manager/backend/app/ /app/app/
COPY --from=frontend-builder /ui/dist /app/static
COPY freeai_manager/run.sh /run.sh
RUN chmod +x /run.sh && mkdir -p /data /share/freeai_manager/import

EXPOSE 8099
CMD ["/run.sh"]
