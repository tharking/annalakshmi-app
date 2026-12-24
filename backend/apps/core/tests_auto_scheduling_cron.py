"""Daily auto-scheduling cron: expiry, one-week eligibility scan,
off-by-default, decline cooldown, dry-run. Fictional 555 numbers;
console provider, no real WhatsApp sends."""
from datetime import timedelta

from django.core.management import call_command
from django.utils import timezone

from apps.communications.models import NotificationLog, WhatsAppOptIn
from apps.programs.models import Program
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer
from apps.shifts.services import next_sundays, run_daily_auto_scheduling

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class AutoSchedulingCronTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.sundays = next_sundays(self.today, 6)
        self.program = Program.objects.create(
            name="Cron Program", slug="cron-program",
            brand_name="Annalakshmi")
        self.main = Shelter.objects.create(
            program=self.program, name="Main Shelter", slug="main-shelter",
            city="Bellevue", meals_needed=30)
        self.family, _ = make_family("Cron Family", phone="+14255550801")
        join_program(self.family, self.program)
        self.family.preferred_shelter = self.main
        self.family.save(update_fields=["preferred_shelter"])
        self.record = WhatsAppOptIn.objects.create(
            program=self.program, family=self.family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=True)

    def open_sunday(self, index=1):
        return Shift.objects.create(
            shelter=self.main, date=self.sundays[index],
            meals_needed=self.main.meals_needed)

    def test_eligible_enabled_family_offered_next_sunday(self):
        target = self.open_sunday(0)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 1, report)
        offer = ShiftOffer.objects.get(family=self.family)
        self.assertEqual(offer.shift, target)
        self.assertEqual(offer.status, ShiftOffer.Status.OFFERED)
        # Idempotent: second pass offers nothing new.
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertEqual(ShiftOffer.objects.filter(
            family=self.family).count(), 1)

    def test_off_by_default_never_scanned(self):
        self.record.auto_scheduling_enabled = False
        self.record.save(update_fields=["auto_scheduling_enabled"])
        self.open_sunday(1)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["scanned"], 0, report)
        self.assertFalse(ShiftOffer.objects.exists())

    def test_waits_one_week_after_last_party(self):
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=self.today - timedelta(days=3),
            meals_served=30, verified=True,
            kind=ServiceRecord.Kind.COOK_DELIVERY)
        self.open_sunday(2)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertEqual(
            report["skipped"].get("waiting_one_week_after_party"), 1)
        # Eight days after the party the same scan offers.
        report = run_daily_auto_scheduling(
            today=self.today + timedelta(days=5))
        self.assertEqual(report["offered"], 1, report)

    def test_stale_offer_expires_and_retries_later_sunday(self):
        stale_shift = self.open_sunday(1)
        stale_shift.status = Shift.Status.OFFERED
        stale_shift.save(update_fields=["status"])
        stale = ShiftOffer.objects.create(
            shift=stale_shift, family=self.family)
        ShiftOffer.objects.filter(pk=stale.pk).update(
            offered_at=timezone.now() - timedelta(days=4))
        later = self.open_sunday(0)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["expired"], 1, report)
        stale.refresh_from_db()
        self.assertEqual(stale.status, ShiftOffer.Status.EXPIRED)
        stale_shift.refresh_from_db()
        self.assertEqual(stale_shift.status, Shift.Status.OPEN)
        self.assertEqual(report["offered"], 1, report)
        live = ShiftOffer.objects.get(
            family=self.family, status=ShiftOffer.Status.OFFERED)
        self.assertEqual(live.shift, later)

    def test_recent_decline_cooldown(self):
        declined_shift = self.open_sunday(1)
        ShiftOffer.objects.create(
            shift=declined_shift, family=self.family,
            status=ShiftOffer.Status.DECLINED,
            responded_at=timezone.now() - timedelta(days=2))
        self.open_sunday(2)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertEqual(report["skipped"].get("decline_cooldown"), 1)

    def test_dry_run_changes_and_sends_nothing(self):
        self.open_sunday(1)
        logs_before = NotificationLog.objects.count()
        call_command("run_auto_scheduling", "--dry-run")
        self.assertFalse(ShiftOffer.objects.exists())
        self.assertEqual(NotificationLog.objects.count(), logs_before)
