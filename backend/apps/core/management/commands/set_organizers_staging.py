"""One-time staging hook: organizers = Preeti/Meenakshi/Hemant/Amit/Kamal.

    python manage.py set_organizers_staging --dry-run
    python manage.py set_organizers_staging --run --if-not-recorded

Staging/local only. Everyone else becomes volunteer only; no
messages are sent. ``--if-not-recorded`` makes the entrypoint hook
idempotent per set version.
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.organizer_set import last_organizer_report, set_organizers


class Command(BaseCommand):
    help = "Limit organizers to the five named people (staging/local)."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--dry-run", action="store_true")
        group.add_argument("--run", action="store_true")
        parser.add_argument("--if-not-recorded", action="store_true",
                            help="No-op when already recorded.")

    def handle(self, *args, **options):
        environment = (
            getattr(settings, "APP_ENVIRONMENT", "") or "local").lower()
        if environment not in ("staging", "local"):
            raise CommandError(
                "Organizer set only runs on staging or local.")
        if options["if_not_recorded"] and last_organizer_report():
            self.stdout.write("organizer set already recorded; skipping.")
            return
        try:
            report = set_organizers(dry_run=options["dry_run"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(report, indent=2, default=str))
