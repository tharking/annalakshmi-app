"""Ensure the 555-555-5555 test organizer exists (staging/local).

Creates/promotes +15555555555 as organizer (supervisor + coordinator
for every shelter) in the default program and puts it on the
program test-number list, so sign-in shows a prefilled code with a
clear test label and no WhatsApp is sent.

WARNING: anyone who knows this number can sign in as organizer
(the code is shown in the app), so on staging with real volunteer
data this exposes real names/numbers to anyone with the staging
link. Keep the link private, and remove the number from the test
list (Setup -> Annalakshmi settings) / demote it before any public
or production use. Refuses to run in production.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

TEST_PHONE = "+15555555555"


class Command(BaseCommand):
    help = "Create/promote the 555-555-5555 test organizer (staging/local only)."

    def handle(self, *args, **options):
        if getattr(settings, "APP_ENVIRONMENT", "") in ("beta", "production"):
            raise CommandError(
                "Refusing: test organizer must never exist in production.")
        from apps.accounts.models import User
        from apps.programs.models import ProgramSupervisor, get_default_program
        from apps.shelters.models import CoordinatorAssignment, Shelter

        program = get_default_program()
        user, created = User.objects.get_or_create(
            phone=TEST_PHONE, defaults={"name": "Test Organizer"})
        ProgramSupervisor.objects.update_or_create(
            program=program, user=user, defaults={"is_active": True})
        shelters = Shelter.objects.filter(program=program, is_active=True)
        for shelter in shelters:
            CoordinatorAssignment.objects.get_or_create(
                user=user, shelter=shelter)
        numbers = list(program.test_phone_numbers or [])
        if TEST_PHONE not in numbers:
            numbers.append(TEST_PHONE)
            program.test_phone_numbers = numbers
            program.save(update_fields=["test_phone_numbers", "updated_at"])
        self.stdout.write(
            f"Test organizer {TEST_PHONE} "
            f"{'created' if created else 'promoted'}: supervisor + "
            f"coordinator for {shelters.count()} shelter(s), on the "
            "test-number list. WARNING: anyone with the staging link "
            "can sign in as this organizer and see real staging data.")
