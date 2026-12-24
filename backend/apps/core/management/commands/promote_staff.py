import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Promote PROMOTE_STAFF_PHONE user to staff/superuser (staging ops)."
    def handle(self, *args, **options):
        phone = os.environ.get("PROMOTE_STAFF_PHONE", "").strip()
        if not phone:
            return
        user, _ = get_user_model().objects.get_or_create(phone=phone, defaults={"name": "Staging Admin"})
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser"])
        self.stdout.write(f"Promoted staff: {phone}")
