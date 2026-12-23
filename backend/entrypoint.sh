#!/bin/sh
# Container entrypoint: migrate, optional staging bootstrap, serve.
#
# Migrations run here (not only as Railway pre-deploy) so the app can
# never serve traffic against an unmigrated database if the platform
# pre-deploy step is missing/misconfigured — that failure mode made
# /healthz/ pass (SELECT 1) while every DB-backed API returned 500.
# migrate is idempotent; with a single replica there is no race.
# Cron services override the start command and never run this.
set -e
python manage.py migrate --noinput
if [ "$BOOTSTRAP_STAGING" = "true" ]; then
  python manage.py bootstrap_staging
fi
if [ -n "$IMPORT_REAL_DATA_B64" ]; then
  python manage.py import_real_data_env
fi
# One-time staging real-only cleanup, phase 1: record the dry-run
# counts for review (no deletion). Phase 2 flips this to --run
# after the counts are reviewed; the hook is removed afterwards.
if [ "$APP_ENVIRONMENT" = "staging" ]; then
  python manage.py cleanup_real_only_staging --dry-run --record-report --if-not-recorded || true
fi
exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" --timeout 120
