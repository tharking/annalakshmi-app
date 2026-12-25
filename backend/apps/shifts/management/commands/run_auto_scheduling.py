"""Daily auto-scheduling cron.

Expires stale offers (3 days, or Signup passed), then scans families
with auto-scheduling explicitly enabled whose one-week-after-last-
party date has arrived and offers each the next open Signup at their
main shelter. Off-by-default families are never scanned. Sends use
the normal policy-checked WhatsApp path; console mode sends nothing
real. Run daily from Railway cron (see docs/railway-deployment.md).
"""
from django.core.management.base import BaseCommand

from apps.shifts.services import run_daily_auto_scheduling


class Command(BaseCommand):
    help = ("Expire stale Signup offers and offer the next open "
            "Signup to eligible auto-scheduling families.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Report who would be scanned/offered; change and "
                 "send nothing.")

    def handle(self, *args, **options):
        report = run_daily_auto_scheduling(dry_run=options["dry_run"])
        skipped = ", ".join(
            f"{reason}={count}"
            for reason, count in sorted(report["skipped"].items()))
        self.stdout.write(
            f"Auto-scheduling{' (dry run)' if report['dry_run'] else ''}: "
            f"expired={report['expired']} scanned={report['scanned']} "
            f"offered={report['offered']}"
            + (f" skipped: {skipped}" if skipped else ""))
