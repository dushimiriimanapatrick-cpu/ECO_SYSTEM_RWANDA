#!/usr/bin/env bash
# Render start command: migrate, load demo data once (empty database only), then serve.
set -e
python manage.py migrate --noinput
if ! python manage.py shell -c "import sys; from apps.zones.models import Zone; sys.exit(0 if Zone.objects.exists() else 1)"; then
  echo "Empty database: loading demo data (all demo users: password EcoSmart#2026)"
  python manage.py seed_demo --force --history-days 3
  python manage.py seed_billing --force || true
fi
exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers 2 --timeout 120
