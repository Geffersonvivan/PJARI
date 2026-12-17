#!/bin/bash
set -e

# GCP credentials from env var (Document AI, GCS)
if [ -n "$GCP_CREDENTIALS_JSON" ]; then
  echo "$GCP_CREDENTIALS_JSON" > /app/gcp-credentials.json
  export GOOGLE_APPLICATION_CREDENTIALS=/app/gcp-credentials.json
  echo "GCP credentials written to /app/gcp-credentials.json"
fi

echo "Running migrations..."
python3 manage.py migrate --noinput

echo "Collecting static files..."
python3 manage.py collectstatic --noinput 2>/dev/null || true

# Celery workers em background (compartilham volume /app/media).
# Cada worker roda dentro de um laço: se o processo morrer, sobe de novo em 5 s
# e deixa uma linha [SUPERVISOR] no log. Antes, um worker morto ficava morto até
# o próximo deploy e os processos travavam em "gerando" sem ninguém saber.
supervisionar() {
  local nome="$1"; shift
  while true; do
    "$@" 2>&1 || true
    echo "[SUPERVISOR] ERROR worker ${nome} terminou; reiniciando em 5s"
    sleep 5
  done
}

echo "Starting Celery workers in background (supervisionados)..."
supervisionar fast celery -A config worker --loglevel=info --concurrency=${CELERY_FAST_CONCURRENCY:-4} --queues=fast --max-tasks-per-child=100 &
supervisionar heavy celery -A config worker --loglevel=info --concurrency=${CELERY_HEAVY_CONCURRENCY:-2} --queues=heavy --max-tasks-per-child=20 &

echo "Starting gunicorn ASGI (uvicorn worker)..."
exec gunicorn config.asgi:application \
  -k uvicorn.workers.UvicornWorker \
  --bind 0.0.0.0:$PORT \
  --workers ${GUNICORN_WORKERS:-2} \
  --timeout 300 \
  --graceful-timeout 120 \
  --keep-alive 65 \
  --worker-tmp-dir /dev/shm \
  --log-file -
