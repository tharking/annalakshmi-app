"""Remove orphan name-only families (Kamal, Dec 21, 2026).

Family is the unit and every family must have at least one phone
number. Imported name-only families with no number mapping are
removed. Members without a phone inside a family that has a number
are kept. Counts only; --dry-run rolls back; production needs
--confirm-production. Service records of removed families cascade
with the family (counted in output before deletion).
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Exists, OuterRef

from apps.families.models import Family, FamilyMember


def orphan_families():
    has_phone = FamilyMember.objects.filter(
        family=OuterRef("pk")).exclude(phone="")
    return Family.objects.annotate(_has_phone=Exists(has_phone)).filter(
        _has_phone=False)


class Command(BaseCommand):
    help = "Remove families with no phone number (counts only)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--confirm-production", action="store_true")

    def handle(self, *args, **options):
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not options["confirm_production"]:
            raise CommandError(
                "Refusing cleanup in production without "
                "--confirm-production. Dry-run first.")
        counts = {}
        with transaction.atomic():
            orphans = list(orphan_families())
            counts["orphan_families"] = len(orphans)
            counts["members_removed"] = sum(
                f.members.count() for f in orphans)
            counts["service_records_removed"] = sum(
                f.service_records.count() for f in orphans)
            counts["families_removed"] = 0
            if not options["dry_run"]:
                for family in orphans:
                    family.delete()
                    counts["families_removed"] += 1
            if options["dry_run"]:
                transaction.set_rollback(True)
        for key, value in counts.items():
            self.stdout.write(f"  {key}={value}")
