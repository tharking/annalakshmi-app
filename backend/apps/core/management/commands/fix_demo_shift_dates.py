"""Move future non-Signup demo shifts to Signup (staging only).

Service day is Signup. If staging was seeded with Saturday shifts,
run this once (or re-run bootstrap_staging, whose seed_demo calls the
same fix): future strays move to the following Signup in place,
unreferenced duplicates of an existing Signup are deleted, and
referenced duplicates are reported as skipped. Idempotent; past
shifts are history and untouched. Refuses to run in production —
real shift dates are a coordinator decision there.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.shelters.models import Shelter
from apps.shifts.services import fix_non_sunday_shifts, generate_shifts


class Command(BaseCommand):
    help = "Fix future non-Sunday shift dates to Sundays (staging only)."

    def handle(self, *args, **options):
        if getattr(settings, "APP_ENVIRONMENT", "") in ("beta", "production"):
            raise CommandError(
                "fix_demo_shift_dates refuses to run in production.")
        shelters = list(Shelter.objects.filter(is_active=True))
        from apps.shifts.feed import feed_suppressed

        with feed_suppressed():
            result = fix_non_sunday_shifts(shelters)
            created = sum(len(generate_shifts(s, weeks=12))
                          for s in shelters)
        self.stdout.write(self.style.SUCCESS(
            f"Shift dates: moved {result['moved']}, "
            f"deleted {result['deleted']}, skipped {result['skipped']}; "
            f"{created} new signups created."))
