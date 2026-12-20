"""Send due 1-month / 1-week WhatsApp reminders. Run daily from cron."""
from django.core.management.base import BaseCommand

from apps.shifts.services import send_due_reminders


class Command(BaseCommand):
    help = "Send due shift reminders (1 month and 1 week before)."

    def handle(self, *args, **options):
        self.stdout.write(f"Sent {send_due_reminders()} reminder(s).")
