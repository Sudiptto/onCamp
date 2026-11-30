FROM node:20-slim AS frontend

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ARG VITE_GOOGLE_CLIENT_ID
ENV VITE_API_ORIGIN=""
RUN if [ -z "$VITE_GOOGLE_CLIENT_ID" ]; then echo "VITE_GOOGLE_CLIENT_ID build argument is required" >&2; exit 1; fi \
    && npm run build

FROM python:3.11-slim

WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 oncamp

COPY backend/app ./app
COPY backend/run.py .
COPY --from=frontend /frontend/dist ./frontend_dist

USER oncamp
ENV APP_ENV=production
EXPOSE 8000
# Worker count should match available CPU cores (usually 2-4). With 1 worker and 4 threads,
# a small botnet can hold all 4 threads and take down the site. Each worker has its own
# Python interpreter, so threading within a worker is safe. Set GUNICORN_WORKERS env var
# to override per-instance (default: 2 workers × 4 threads = 8 concurrent requests).
ENV GUNICORN_WORKERS=2
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:8000 --workers $GUNICORN_WORKERS --threads 4 --worker-class gthread --max-requests 1000 --max-requests-jitter 100 run:app"]
