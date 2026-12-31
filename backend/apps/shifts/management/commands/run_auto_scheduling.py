"""Daily invite-engine cron (Phase 2, shelter-driven).

Expires day-3 invites (organizers notified), sends day-1/day-2
reminders, then tops every future no-host Signup up to 3 pending
invites from auto-ON families sorted by days since last Signup
(never served first), one pending auto invite per family, never
re-inviting a terminal family+Signup. Sends use the policy-checked
WhatsApp path with signup_invite template fallback to the existing
offer template + inbox/push; console mode sends nothing real.
Run daily from Railway cron (see docs/railway-deployment.md).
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
            f"auto_completed={report.get('auto_completed', 0)} "
            f"auto_cancelled={report.get('auto_cancelled', 0)} "
            f"expired={report['expired']} scanned={report['scanned']} "
            f"offered={report['offered']}"
            + (f" skipped: {skipped}" if skipped else ""))
