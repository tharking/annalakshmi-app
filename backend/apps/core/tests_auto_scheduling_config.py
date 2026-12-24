"""Program auto-scheduling config + family overrides respected by
cron/offer path. Fictional 555 numbers, console provider."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.models import WhatsAppOptIn
from apps.programs.models import Program, ProgramSupervisor
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer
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

    def test_program_off_pauses_cron(self):
        self.program.auto_scheduling_enabled = False
        self.program.save(update_fields=["auto_scheduling_enabled"])
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertEqual(
            report["skipped"].get("program_auto_scheduling_off"), 1)

    def test_program_gap_and_family_override(self):
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=self.today - timedelta(days=10),
            meals_served=30, verified=True)
        self.program.auto_gap_days = 21
        self.program.save(update_fields=["auto_gap_days"])
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.record.auto_gap_days = 7
        self.record.save(update_fields=["auto_gap_days"])
        self.assertEqual(
            auto_scheduling_config(self.program, self.family)["gap_days"], 7)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 1, report)

    def test_max_cooks_per_quarter(self):
        self.program.auto_max_cooks_per_quarter = 1
        self.program.save(update_fields=["auto_max_cooks_per_quarter"])
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=self.today - timedelta(days=30),
            meals_served=30, verified=True)
        # Same quarter only counts; if 30 days ago crossed a quarter,
        # cap via override 0-cook check is skipped by date math, so
        # assert through config when in-quarter, else offered.
        report = run_daily_auto_scheduling(today=self.today)
        quarter_start = self.today.replace(
            month=((self.today.month - 1) // 3) * 3 + 1, day=1)
        if self.today - timedelta(days=30) >= quarter_start:
            self.assertEqual(report["offered"], 0, report)
            self.assertEqual(
                report["skipped"].get("max_cooks_per_quarter"), 1)
            self.record.auto_max_cooks_per_quarter = 2
            self.record.save(
                update_fields=["auto_max_cooks_per_quarter"])
            report = run_daily_auto_scheduling(today=self.today)
            self.assertEqual(report["offered"], 1, report)
        else:
            self.assertEqual(report["offered"], 1, report)

    def test_confirmation_wait_override_expiry(self):
        shift = Shift.objects.create(
            shelter=self.main, date=self.sundays[2], meals_needed=30,
            status=Shift.Status.OFFERED)
        offer = ShiftOffer.objects.create(shift=shift, family=self.family)
        ShiftOffer.objects.filter(pk=offer.pk).update(
            offered_at=timezone.now() - timedelta(days=2))
        self.record.auto_confirmation_wait_days = 5
        self.record.save(update_fields=["auto_confirmation_wait_days"])
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["expired"], 0, report)
        self.record.auto_confirmation_wait_days = 1
        self.record.save(update_fields=["auto_confirmation_wait_days"])
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["expired"], 1, report)

    def test_reminder_cadence(self):
        shift = Shift.objects.create(
            shelter=self.main, date=self.sundays[2], meals_needed=30,
            status=Shift.Status.OFFERED)
        offer = ShiftOffer.objects.create(shift=shift, family=self.family)
        ShiftOffer.objects.filter(pk=offer.pk).update(
            offered_at=timezone.now() - timedelta(days=2))
        self.record.auto_reminder_cadence_days = 0
        self.record.save(update_fields=["auto_reminder_cadence_days"])
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["reminded"], 0, report)
        self.record.auto_reminder_cadence_days = 1
        self.record.save(update_fields=["auto_reminder_cadence_days"])
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["reminded"], 1, report)
        # Not again the same day.
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["reminded"], 0, report)

    def test_organizer_sets_program_and_family_config_via_api(self):
        organizer = make_user("+14255550902", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        token, _ = Token.objects.get_or_create(user=organizer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.patch(
            f"/api/v1/programs/{self.program.slug}/",
            {"auto_gap_days": 14, "auto_max_cooks_per_quarter": 2,
             "auto_confirmation_wait_days": 5,
             "auto_reminder_cadence_days": 2}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["auto_gap_days"], 14)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.family.id}/whatsapp-opt-in/",
            {"status": "config", "gap_days": 3,
             "reminder_cadence_days": None}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        auto = resp.data["auto_scheduling"]
        self.assertEqual(auto["config"]["gap_days"], 3)
        self.assertEqual(auto["config_overrides"]["gap_days"], 3)
        self.assertEqual(auto["program_config"]["gap_days"], 14)
