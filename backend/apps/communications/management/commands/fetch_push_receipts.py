"""Fetch Expo push receipts for pending push tickets.

Cron-ready: run every 15-30 minutes alongside send_reminders
(Expo recommends waiting ~15 minutes after send; receipts are
kept ~24 hours):

    python manage.py fetch_push_receipts

Marks tickets ok/error, disables devices Expo reports as
DeviceNotRegistered, and flips fully-resolved notifications to
push_status delivered/failed. Safe to run when nothing is
pending (no Expo call is made).
"""
from django.core.management.base import BaseCommand

from apps.communications.app_notifications import fetch_push_receipts


class Command(BaseCommand):
    help = "Fetch Expo receipts for pending push tickets."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=1000)
        parser.add_argument("--min-age-minutes", type=int, default=15)

    def handle(self, *args, **options):
        counts = fetch_push_receipts(
            limit=options["limit"],
            min_age_minutes=options["min_age_minutes"])
        self.stdout.write(
            "Push receipts: checked={checked} ok={ok} "
            "error={error} missing={missing}".format(**counts))
