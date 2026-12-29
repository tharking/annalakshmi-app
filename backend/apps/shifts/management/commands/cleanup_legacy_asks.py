"""One-time cleanup of legacy pending asks (Kamal, Dec 28 2026).

Asks to serve and host-approved party joins were removed: signing
up and joining a cooking party now confirm instantly. Pending
ShiftApplication / JoinRequest rows from before that change are
resolved by services.cleanup_legacy_asks: earliest waiting family
confirmed for a future open role (others told the slot filled),
past/filled rows closed quietly, future party joins auto-accepted
while capacity and the contributor cap allow.

Dry-run is the default and sends/changes nothing. Pass --apply to
run it for real (families are notified). Idempotent: a second
--apply run finds no pending rows and sends nothing.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.shifts.services import cleanup_legacy_asks


class Command(BaseCommand):
    help = ("Resolve legacy pending asks to serve / party joins. "
            "Dry-run by default; --apply confirms/closes rows and "
            "notifies families.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true",
            help="Actually confirm/close pending rows and notify "
                 "families. Without this, only report counts.")
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Report counts only (the default).")

    def handle(self, *args, **options):
        if options["apply"] and options["dry_run"]:
            raise CommandError("Pass only one of --apply / --dry-run.")
        counts = cleanup_legacy_asks(apply=options["apply"])
        mode = "apply" if options["apply"] else "dry run"
        self.stdout.write(f"Legacy asks cleanup ({mode}):")
        for key, value in counts.items():
            if key != "dry_run":
                self.stdout.write(f"  {key}={value}")
        if not options["apply"]:
            self.stdout.write(
                "Nothing changed or sent. Re-run with --apply to "
                "confirm/close these rows and notify families.")
