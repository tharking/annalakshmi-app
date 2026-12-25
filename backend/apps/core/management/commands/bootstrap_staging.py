"""One-shot staging bootstrap without CLI/shell access.

Set BOOTSTRAP_STAGING=true (entrypoint runs this after migrations),
plus BOOTSTRAP_ADMIN_PHONE / BOOTSTRAP_ADMIN_PASSWORD, redeploy, then
unset all three and redeploy again. Idempotent: seed_demo is safe to
re-run and the admin is created-or-updated.

Refuses to run when APP_ENVIRONMENT=production: demo data and an
env-supplied admin password must never reach production.
"""
import os

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User


class Command(BaseCommand):
    help = "Seed demo data + create admin (staging only, env-driven)."

    def handle(self, *args, **options):
        if getattr(settings, "APP_ENVIRONMENT", "") in ("beta", "production"):
            raise CommandError(
                "bootstrap_staging refuses to run in production.")
        call_command("seed_demo")
        phone = os.environ.get("BOOTSTRAP_ADMIN_PHONE", "").strip()
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        if phone and password:
            user, created = User.objects.get_or_create(
                phone=phone, defaults={"name": "Staging Admin"})
            user.is_staff = True
            user.is_superuser = True
            user.set_password(password)
            user.save()
            self.stdout.write(self.style.SUCCESS(
                f"Admin {'created' if created else 'updated'}: {phone}"))
        else:
            self.stdout.write(
                "BOOTSTRAP_ADMIN_PHONE/PASSWORD not set; skipped admin.")
        self.stdout.write(self.style.WARNING(
            "Unset BOOTSTRAP_STAGING and BOOTSTRAP_ADMIN_* and redeploy."))
