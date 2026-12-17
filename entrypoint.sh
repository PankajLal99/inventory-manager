#!/bin/bash
set -e

echo "Applying database migrations..."

# Use --fake-initial so pre-existing initial tables are marked as applied.
python manage.py migrate --noinput --fake-initial || {
    echo "Migration failed! Fix migrations manually."
    exit 1
}


echo "Starting Gunicorn..."
exec gunicorn backend.config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-3}" \
    --threads "${GUNICORN_THREADS:-4}" \
    --worker-class gthread \
    --timeout "${GUNICORN_TIMEOUT:-120}" \
    --max-requests "${GUNICORN_MAX_REQUESTS:-1000}" \
    --max-requests-jitter "${GUNICORN_MAX_REQUESTS_JITTER:-100}" \
    --access-logfile - \
    --error-logfile -
