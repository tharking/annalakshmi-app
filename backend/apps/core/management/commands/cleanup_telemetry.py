"""Delete telemetry older than the 90-day retention (Phase A).

Run daily from cron alongside send_reminders/run_auto_scheduling:
    python manage.py cleanup_telemetry
"""
from django.core.management.base import BaseCommand

from apps.core.telemetry import RETENTION_DAYS, cleanup_old_telemetry


class Command(BaseCommand):
    help = "Delete ClientError/TelemetryEvent/RequestStat rows past retention."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=RETENTION_DAYS)

    def handle(self, *args, **options):
        deleted = cleanup_old_telemetry(days=options["days"])
        self.stdout.write(f"Deleted {deleted} (retention {options['days']}d).")
