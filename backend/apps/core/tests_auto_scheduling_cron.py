"""Daily auto cron: top-up, off-by-default families never invited,
anti-nagging guards (upcoming/recent/pending/frequency/cooldowns,
urgency relax), cluster shortfall alerts, dry-run.
Fictional 555 numbers; console provider."""
from datetime import timedelta

from django.core.management import call_command
from django.utils import timezone

from apps.communications.models import (
    AppNotification,
    NotificationLog,
    WhatsAppOptIn,
)
from apps.programs.models import Program, ProgramSupervisor
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer
from apps.shifts.services import (
    invite_ineligibility_reason,
    next_sundays,
    run_daily_auto_scheduling,
    top_up_auto_invites,
)

from .tests import (
    AnnalakshmiAPITestCase,
    join_program,
    make_family,
    make_user,
)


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
        ShelterVolunteer.objects.create(
            shelter=self.main, family=self.family)
        self.record = WhatsAppOptIn.objects.create(
            program=self.program, family=self.family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=True)

    def open_sunday(self, index=1):
        return Shift.objects.create(
            shelter=self.main, date=self.sundays[index],
            meals_needed=self.main.meals_needed)

    def test_enabled_family_invited_to_no_host_signup(self):
        target = self.open_sunday(0)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 1, report)
        offer = ShiftOffer.objects.get(family=self.family)
        self.assertEqual(offer.shift, target)
        self.assertEqual(offer.source, "auto")
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertEqual(ShiftOffer.objects.filter(
            family=self.family).count(), 1)

    def test_off_by_default_never_invited(self):
        self.record.auto_scheduling_enabled = False
        self.record.save(update_fields=["auto_scheduling_enabled"])
        self.open_sunday(1)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertFalse(ShiftOffer.objects.exists())

    def test_recent_service_blocks_auto_invite(self):
        # Served 3 days ago: no auto invite for a non-urgent
        # Signup (anti-nagging recent-service guard, 30 days).
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=self.today - timedelta(days=3),
            meals_served=30, verified=True,
            kind=ServiceRecord.Kind.COOK_DELIVERY)
        self.open_sunday(2)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertFalse(ShiftOffer.objects.exists())

    def test_stale_invite_expires_and_no_reply_cooldown(self):
        # Expiry (no reply) starts a 45-day auto cooldown: the
        # family is not immediately re-asked for another Signup,
        # even an urgent one (cooldowns never urgency-relax).
        stale_shift = self.open_sunday(1)
        stale_shift.status = Shift.Status.OFFERED
        stale_shift.save(update_fields=["status"])
        stale = ShiftOffer.objects.create(
            shift=stale_shift, family=self.family, source="auto",
            expires_at=timezone.now() - timedelta(hours=1))
        self.open_sunday(0)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["expired"], 1, report)
        stale.refresh_from_db()
        self.assertEqual(stale.status, ShiftOffer.Status.EXPIRED)
        self.assertFalse(ShiftOffer.objects.filter(
            family=self.family,
            status=ShiftOffer.Status.OFFERED).exists())

    def test_decline_cooldown_other_signup(self):
        # Decline is terminal for that Signup and starts a 30-day
        # auto cooldown for other Signups.
        declined_shift = self.open_sunday(1)
        ShiftOffer.objects.create(
            shift=declined_shift, family=self.family,
            status=ShiftOffer.Status.DECLINED,
            terminal_reason=ShiftOffer.TerminalReason.DECLINED,
            responded_at=timezone.now() - timedelta(days=2))
        self.open_sunday(2)
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertFalse(ShiftOffer.objects.filter(
            family=self.family,
            status=ShiftOffer.Status.OFFERED).exists())

    def test_dry_run_changes_and_sends_nothing(self):
        self.open_sunday(1)
        logs_before = NotificationLog.objects.count()
        call_command("run_auto_scheduling", "--dry-run")
        self.assertFalse(ShiftOffer.objects.exists())
        self.assertEqual(NotificationLog.objects.count(), logs_before)


class AntiNaggingGuardTests(AutoSchedulingCronTests):
    """Guards apply to auto invites only, with named reasons."""

    def make_auto_family(self, name, phone, shelter=None):
        family, _ = make_family(name, phone=phone)
        join_program(family, self.program)
        ShelterVolunteer.objects.create(
            shelter=shelter or self.main, family=family)
        WhatsAppOptIn.objects.create(
            program=self.program, family=family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=True)
        return family

    def reason(self, shift, family, **kwargs):
        return invite_ineligibility_reason(
            shift, family, auto=True, today=self.today, **kwargs)

    def test_upcoming_host_delivery_30_contributor_21(self):
        target = self.open_sunday(2)
        host_shift = Shift.objects.create(
            shelter=self.main, date=self.today + timedelta(days=30))
        ShiftOffer.objects.create(
            shift=host_shift, family=self.family,
            status=ShiftOffer.Status.ACCEPTED, role="cook")
        self.assertEqual(self.reason(target, self.family),
                         "upcoming_signup")
        # Organizer invites are unrestricted by the guards.
        self.assertEqual(invite_ineligibility_reason(
            target, self.family, today=self.today), "")
        # Contributor 22 days out is clear for a far target;
        # 21 days out blocks.
        contributor = self.make_auto_family(
            "Contributor Family", "+14255550811")
        far_target = Shift.objects.create(
            shelter=self.main, date=self.today + timedelta(days=60))
        contrib_shift = Shift.objects.create(
            shelter=self.main, date=self.today + timedelta(days=22))
        offer = ShiftOffer.objects.create(
            shift=contrib_shift, family=contributor,
            status=ShiftOffer.Status.ACCEPTED, role="contributor")
        self.assertEqual(self.reason(far_target, contributor), "")
        contrib_shift.date = self.today + timedelta(days=21)
        contrib_shift.save(update_fields=["date"])
        self.assertEqual(self.reason(far_target, contributor),
                         "upcoming_signup")
        offer.delete()

    def test_any_pending_invite_blocks_auto(self):
        target = self.open_sunday(2)
        other = self.open_sunday(3)
        ShiftOffer.objects.create(
            shift=other, family=self.family, source="organizer")
        self.assertEqual(self.reason(target, self.family),
                         "pending_invite_any_source")

    def test_frequency_cap_and_cooldown_windows(self):
        target = self.open_sunday(2)
        past = Shift.objects.create(
            shelter=self.main, date=self.today - timedelta(days=40))
        # Auto invite sent 10 days ago (since cancelled by an
        # organizer): frequency cap, max 1 auto per 30 days.
        sent = ShiftOffer.objects.create(
            shift=past, family=self.family, source="auto",
            status=ShiftOffer.Status.CANCELLED,
            terminal_reason=ShiftOffer.TerminalReason.CANCELLED,
            responded_at=timezone.now() - timedelta(days=9))
        ShiftOffer.objects.filter(pk=sent.pk).update(
            offered_at=timezone.now() - timedelta(days=10))
        self.assertEqual(self.reason(target, self.family),
                         "auto_frequency_cap")
        ShiftOffer.objects.filter(pk=sent.pk).update(
            offered_at=timezone.now() - timedelta(days=30))
        self.assertEqual(self.reason(target, self.family), "")
        # Decline 29 days ago blocks; 30 days ago clears.
        sent.status = ShiftOffer.Status.DECLINED
        sent.terminal_reason = ShiftOffer.TerminalReason.DECLINED
        sent.responded_at = timezone.now() - timedelta(days=29)
        sent.save(update_fields=[
            "status", "terminal_reason", "responded_at"])
        self.assertEqual(self.reason(target, self.family),
                         "decline_cooldown")
        sent.responded_at = timezone.now() - timedelta(days=30)
        sent.save(update_fields=["responded_at"])
        self.assertEqual(self.reason(target, self.family), "")
        # No reply (expiry) 44 days ago blocks; 45 clears.
        sent.status = ShiftOffer.Status.EXPIRED
        sent.terminal_reason = ShiftOffer.TerminalReason.EXPIRED
        sent.responded_at = timezone.now() - timedelta(days=44)
        sent.save(update_fields=[
            "status", "terminal_reason", "responded_at"])
        self.assertEqual(self.reason(target, self.family),
                         "no_reply_cooldown")
        sent.responded_at = timezone.now() - timedelta(days=45)
        sent.save(update_fields=["responded_at"])
        self.assertEqual(self.reason(target, self.family), "")

    def test_urgency_relax_recent_and_frequency_only(self):
        # Signup within 7 days, strict pool empty: a recently
        # served family is invited and the relax is stamped.
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=self.today - timedelta(days=3),
            meals_served=30, verified=True,
            kind=ServiceRecord.Kind.COOK_DELIVERY)
        urgent = Shift.objects.create(
            shelter=self.main, date=self.today + timedelta(days=5),
            meals_needed=30)
        created, skipped = top_up_auto_invites(
            urgent, today=self.today)
        self.assertEqual([o.family_id for o in created],
                         [self.family.id])
        self.assertEqual(skipped.get("urgency_relaxed"), 1)
        urgent.refresh_from_db()
        self.assertIn("urgency_relax", urgent.notes)
        # Upcoming is never relaxed, even at T-5.
        busy = self.make_auto_family("Busy Family", "+14255550812")
        soon = Shift.objects.create(
            shelter=self.main, date=self.today + timedelta(days=12))
        ShiftOffer.objects.create(
            shift=soon, family=busy,
            status=ShiftOffer.Status.ACCEPTED, role="delivery")
        self.assertEqual(
            self.reason(urgent, busy, urgency_relax=True),
            "upcoming_signup")
        # Pending is never relaxed either.
        pending_family = self.make_auto_family(
            "Pending Family", "+14255550813")
        ShiftOffer.objects.create(
            shift=self.open_sunday(3), family=pending_family,
            source="organizer")
        self.assertEqual(
            self.reason(urgent, pending_family, urgency_relax=True),
            "pending_invite_any_source")

    def test_cluster_shortfall_alert_once_per_threshold(self):
        organizer = make_user("+14255550820", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        # Nearby shelter in the same 10-mile cluster as main.
        self.main.latitude, self.main.longitude = 47.6101, -122.2007
        self.main.save(update_fields=["latitude", "longitude"])
        nearby = Shelter.objects.create(
            program=self.program, name="Nearby Shelter",
            slug="nearby-shelter", city="Bellevue", meals_needed=20,
            latitude=47.6200, longitude=-122.2100)
        date = self.sundays[2]  # 14-20 days out: T-21 threshold
        Shift.objects.create(shelter=self.main, date=date,
                             meals_needed=30)
        Shift.objects.create(shelter=nearby, date=date,
                             meals_needed=20)
        # Pool exhausted: the one auto family is already cooking
        # soon (upcoming guard); no other families.
        soon = Shift.objects.create(
            shelter=self.main, date=self.today + timedelta(days=10))
        ShiftOffer.objects.create(
            shift=soon, family=self.family,
            status=ShiftOffer.Status.ACCEPTED, role="cook_delivery")
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["offered"], 0, report)
        self.assertEqual(report["shortfalls"], 2, report)
        alerts = AppNotification.objects.filter(
            recipient_user=organizer, kind="organizer_alert",
            reference_type="auto_shortfall")
        # One cluster message covering both shelters, not one
        # per shelter, with reason counts and no family names.
        self.assertEqual(alerts.count(), 1)
        body = alerts.get().body
        self.assertIn("Main Shelter", body)
        self.assertIn("Nearby Shelter", body)
        self.assertIn("upcoming Signup 1", body)
        self.assertNotIn("Cron Family", body)
        # Same threshold next run: deduped, no repeat.
        run_daily_auto_scheduling(today=self.today)
        self.assertEqual(alerts.count(), 1)
        # T-7 threshold alerts again.
        run_daily_auto_scheduling(today=date - timedelta(days=7))
        self.assertEqual(alerts.count(), 2)
        # T-2 threshold alerts again.
        run_daily_auto_scheduling(today=date - timedelta(days=2))
        self.assertEqual(alerts.count(), 3)
