"""Clean staging to real shelters/volunteers only.

    python manage.py cleanup_real_only_staging --dry-run
    python manage.py cleanup_real_only_staging --run

Staging/local only. A run writes a full backup export first
(see apps.core.real_only_cleanup.write_backup), then deletes
dummy fixtures in one transaction. ``--if-not-recorded`` makes
the entrypoint hook idempotent per cleanup version/mode.
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.real_only_cleanup import (
    CLEANUP_VERSION,
    cleanup_real_only,
    last_cleanup_report,
    record_dry_run_report,
)


class Command(BaseCommand):
    help = "Remove dummy fixtures; keep real shelters/volunteers."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--dry-run", action="store_true")
        group.add_argument("--run", action="store_true")
        parser.add_argument("--record-report", action="store_true",
                            help="Store the dry-run report for review.")
        parser.add_argument("--if-not-recorded", action="store_true",
                            help="No-op when this version/mode is "
                                 "already recorded.")

    def handle(self, *args, **options):
        environment = (
            getattr(settings, "APP_ENVIRONMENT", "") or "local").lower()
        if environment not in ("staging", "local"):
            raise CommandError(
                "Real-only cleanup only runs on staging or local.")
        mode = "dry-run" if options["dry_run"] else "run"
        if options["if_not_recorded"]:
            last = last_cleanup_report()
            if last and last.get("cleanup_version") == CLEANUP_VERSION \
                    and last.get("mode") == mode:
                self.stdout.write(
                    f"real-only cleanup {CLEANUP_VERSION} {mode} "
                    "already recorded; skipping.")
                return
            if mode == "dry-run" and last and last.get(
                    "cleanup_version") == CLEANUP_VERSION and last.get(
                    "mode") == "run":
                self.stdout.write(
                    "real-only cleanup already run; skipping dry-run.")
                return
        report = cleanup_real_only(dry_run=options["dry_run"])
        if options["dry_run"] and options["record_report"]:
            record_dry_run_report(report)
        self.stdout.write(json.dumps(report, indent=2, default=str))
