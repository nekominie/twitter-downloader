# ==============================================================================
# Etapa 1: Compilar Frontend (Vue 3 + Vite)
# ==============================================================================
FROM node:22-alpine AS frontend-builder

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm install

COPY frontend/ ./
RUN npm run build

# ==============================================================================
# Etapa 2: Runtime Backend (Python 3.12 Slim + FastAPI + yt-dlp + FFmpeg)
# ==============================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    TEMP_DIR=/tmp/x-downloader-jobs \
    FRONTEND_DIST_DIR=/app/frontend_dist

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash appuser

WORKDIR /app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir -U yt-dlp

COPY backend/app ./app
COPY --from=frontend-builder /frontend/dist ./frontend_dist

RUN mkdir -p /app/data /tmp/x-downloader-jobs \
    && chown -R appuser:appuser /app /tmp/x-downloader-jobs

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
