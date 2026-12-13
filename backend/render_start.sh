#!/usr/bin/env bash
# Render start command: migrate, start the web server, and load demo data once (empty database
# only) in the background so the server answers Render's port check straight away.
set -e
# The built-in scheduler runs only in the web server, not during migrate / seeding.
export ECOSMART_SCHEDULER=0
python manage.py migrate --noinput
if ! python manage.py shell -c "import sys; from apps.zones.models import Zone; sys.exit(0 if Zone.objects.exists() else 1)"; then
  (
    echo "Empty database: loading demo data in the background (all demo users: password EcoSmart#2026)"
    python manage.py seed_demo --force --history-days 3 && python manage.py seed_billing --force
    echo "Demo data loaded."
  ) &
fi
ECOSMART_SCHEDULER=1 exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers 2 --timeout 120
