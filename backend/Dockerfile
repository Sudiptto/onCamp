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
# Two workers each handle up to four concurrent requests. More workers use more memory.
ENV GUNICORN_WORKERS=2
# Restart each worker after ~1000 requests (jittered so both don't restart together). Cheap
# insurance against slow memory growth. Gunicorn's default 30s --timeout already applies.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:8000 --workers \"$GUNICORN_WORKERS\" --threads 4 --worker-class gthread --max-requests 1000 --max-requests-jitter 100 run:app"]
