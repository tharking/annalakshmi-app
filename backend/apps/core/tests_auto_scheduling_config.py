"""Phase 2 deleted auto knobs: only the program kill switch
remains; expiry fixed at 3 days, reminders day 1/day 2.
Fictional 555 numbers, console provider."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.models import WhatsAppOptIn
from apps.programs.models import Program, ProgramSupervisor
from apps.shelters.models import Shelter
from apps.shifts.models import Shift, ShiftOffer
from apps.shifts.services import (
    auto_scheduling_config,
    next_sundays,
    run_daily_auto_scheduling,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user


class AutoSchedulingConfigTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.sundays = next_sundays(self.today, 8)
        self.program = Program.objects.create(
            name="Config Program", slug="config-program",
            brand_name="Annalakshmi")
        self.main = Shelter.objects.create(
            program=self.program, name="Main Shelter", slug="main-shelter",
            city="Bellevue", meals_needed=30)
        self.family, _ = make_family("Config Family", phone="+14255550901")
        join_program(self.family, self.program)
        self.family.preferred_shelter = self.main
        self.family.save(update_fields=["preferred_shelter"])
        self.record = WhatsAppOptIn.objects.create(
            program=self.program, family=self.family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=True)
        Shift.objects.create(shelter=self.main, date=self.sundays[1],
                             meals_needed=30)

    def test_program_off_kill_switch_pauses_cron(self):
        self.program.auto_scheduling_enabled = False
        self.program.save(update_fields=["auto_scheduling_enabled"])
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertFalse(auto_scheduling_config(
            self.program, self.family)["program_enabled"])

    def test_config_has_no_knobs(self):
        self.assertEqual(
            auto_scheduling_config(self.program, self.family),
            {"program_enabled": True})

    def test_fixed_three_day_expiry(self):
        shift = Shift.objects.create(
            shelter=self.main, date=self.sundays[2], meals_needed=30,
            status=Shift.Status.OFFERED)
        offer = ShiftOffer.objects.create(
            shift=shift, family=self.family, source="auto",
            expires_at=timezone.now() + timedelta(days=1))
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["expired"], 0, report)
        ShiftOffer.objects.filter(pk=offer.pk).update(
            expires_at=timezone.now() - timedelta(hours=1))
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["expired"], 1, report)

    def test_day1_day2_reminders_only(self):
        shift = Shift.objects.create(
            shelter=self.main, date=self.sundays[2], meals_needed=30,
            status=Shift.Status.OFFERED)
        offer = ShiftOffer.objects.create(
            shift=shift, family=self.family, source="auto",
            expires_at=timezone.now() + timedelta(days=2))
        ShiftOffer.objects.filter(pk=offer.pk).update(
            offered_at=timezone.now() - timedelta(days=1, hours=1))
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["reminded"], 1, report)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["reminded"], 0, report)

    def test_organizer_config_api_removed(self):
        organizer = make_user("+14255550902", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        token, _ = Token.objects.get_or_create(user=organizer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.patch(
            f"/api/v1/programs/{self.program.slug}/",
            {"auto_scheduling_enabled": False}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["auto_scheduling_enabled"])
        self.assertNotIn("auto_gap_days", resp.data)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.family.id}/whatsapp-opt-in/",
            {"status": "config", "gap_days": 3}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data.get("code"), "config_removed")
