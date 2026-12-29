"""Invite engine Phase 2: organizer multi-invite + status dashboard,
shelter-driven daily auto top-up to 3, stale-first sort, eligibility,
day1/day2 reminders, day3 expiry + organizer notify + next family,
never re-invite, knobs deleted, signup_invite template fallback.
Fictional data only; console WhatsApp, no real sends."""
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.communications.models import (
    AppNotification,
    NotificationLog,
    WhatsAppOptIn,
)
from apps.programs.models import Program
from apps.shelters.models import ShelterVolunteer
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer
from apps.shifts.services import (
    invite_candidates,
    remind_waiting_offers,
    run_daily_auto_scheduling,
    send_invite_notification,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family
from .tests_shelter_grouping import ShelterGroupingBase, next_sunday


class InviteEnginePhase2Tests(ShelterGroupingBase, AnnalakshmiAPITestCase):
    def make(self, name, phone, auto=False, last_served_days=None):
        user = User.objects.create_user(phone=phone, name=name)
        family, _ = make_family(name, phone=phone, user=user)
        join_program(family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=auto)
        if last_served_days is not None:
            ServiceRecord.objects.create(
                family=family, shelter=self.base,
                service_date=timezone.localdate()
                - timedelta(days=last_served_days),
                meals_served=40, verified=True,
                kind=ServiceRecord.Kind.COOK_DELIVERY)
        return user, family

    def test_organizer_multi_invite_status_and_suggestions(self):
        base = self.shifts["Base Shelter"]
        _u1, stale = self.make("Stale Family", "+14255550501",
                               last_served_days=200)
        _u2, never = self.make("Never Family", "+14255550502")
        _u3, recent = self.make("Recent Family", "+14255550503",
                                last_served_days=10)
        _u4, declined = self.make("Declined Family", "+14255550504")
        ShiftOffer.objects.create(
            shift=base, family=declined,
            status=ShiftOffer.Status.DECLINED,
            terminal_reason=ShiftOffer.TerminalReason.DECLINED,
            responded_at=timezone.now())
        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{base.id}/invites/")
        self.assertEqual(resp.status_code, 200, resp.data)
        suggested = [r["family_name"]
                     for r in resp.data["suggestions"]]
        # Never served first, then longest since last Signup.
        self.assertLess(suggested.index("Never Family"),
                        suggested.index("Stale Family"))
        self.assertLess(suggested.index("Stale Family"),
                        suggested.index("Recent Family"))
        # Terminal invite never suggested again for this Signup.
        self.assertNotIn("Declined Family", suggested)
        self.assertEqual(resp.data["invites"][0]["status"], "declined")

        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/invites/",
            {"family_ids": [str(never.id), str(stale.id),
                            str(declined.id)]}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["created_count"], 2)
        self.assertEqual(resp.data["skipped"][0]["reason"],
                         "terminal_invite")
        self.assertEqual(resp.data["pending_count"], 2)
        statuses = {r["family_name"]: r["status"]
                    for r in resp.data["invites"]}
        self.assertEqual(statuses["Never Family"], "pending")
        self.assertEqual(statuses["Declined Family"], "declined")
        offer = ShiftOffer.objects.get(family=never)
        self.assertEqual(offer.source, "organizer")
        self.assertEqual(offer.invited_by, self.organizer)
        # Fallback template (signup_invite not approved): existing
        # offer template logged, inbox mirror created.
        log = NotificationLog.objects.filter(
            reference_id=str(offer.id)).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.template, "sunday_cooking_slot")
        self.assertTrue(AppNotification.objects.filter(
            family=never, kind="signup_invite").exists())
        # Accepted shows role on the dashboard.
        offer.status = ShiftOffer.Status.ACCEPTED
        offer.accepted_role = "contributor"
        offer.save(update_fields=["status", "accepted_role"])
        resp = self.client.get(f"/api/v1/shifts/{base.id}/invites/")
        row = [r for r in resp.data["invites"]
               if r["family_name"] == "Never Family"][0]
        self.assertEqual(row["status"], "accepted")
        self.assertEqual(row["accepted_role"], "contributor")

    def test_organizer_lookup_override_reinvites_declined(self):
        base = self.shifts["Base Shelter"]
        _u, declined = self.make("Declined Again Family",
                                 "+14255550650")
        ShiftOffer.objects.create(
            shift=base, family=declined,
            status=ShiftOffer.Status.DECLINED,
            terminal_reason=ShiftOffer.TerminalReason.DECLINED,
            responded_at=timezone.now())
        self.auth(self.organizer)
        # Without explicit override: still terminal, never re-invited.
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/invites/",
            {"family_ids": [str(declined.id)], "role": "cook"},
            format="json")
        self.assertEqual(resp.data["created_count"], 0, resp.data)
        # Explicit organizer lookup/add overrides terminal only.
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/invites/",
            {"family_ids": [str(declined.id)], "role": "cook",
             "override_terminal": True}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["created_count"], 1)
        offer = ShiftOffer.objects.get(
            family=declined, status=ShiftOffer.Status.OFFERED)
        self.assertEqual(offer.role, "cook")
        self.assertEqual(offer.source, "organizer")

    def test_remind_all_pending_same_day_guard_and_next_auto(self):
        base = self.shifts["Base Shelter"]
        _u1, pending = self.make("Pending Family", "+14255550660")
        _u2, fresh = self.make("Fresh Family", "+14255550661")
        _u3, auto_next = self.make("Auto Next Family",
                                   "+14255550662", auto=True)
        old = ShiftOffer.objects.create(
            shift=base, family=pending, source="organizer",
            expires_at=timezone.now() + timedelta(days=2))
        ShiftOffer.objects.filter(pk=old.pk).update(
            offered_at=timezone.now() - timedelta(days=1, hours=1))
        ShiftOffer.objects.create(
            shift=base, family=fresh, source="organizer",
            expires_at=timezone.now() + timedelta(days=3))
        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{base.id}/invites/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("Auto Next Family",
                      [r["family_name"] for r in
                       resp.data["next_auto_candidates"]])
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/invites/remind/", {},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        # Yesterday's invite reminded; today's invite skipped.
        self.assertEqual(resp.data["reminded_count"], 1)
        self.assertEqual(resp.data["reminder_skipped_count"], 1)
        old.refresh_from_db()
        self.assertEqual(old.reminders_sent, 1)
        # Second click same day reminds nobody again.
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/invites/remind/", {},
            format="json")
        self.assertEqual(resp.data["reminded_count"], 0)

    def test_organizer_invite_beyond_three_warns(self):
        base = self.shifts["Base Shelter"]
        ids = []
        for i in range(4):
            _u, fam = self.make(f"Invitee {chr(65+i)} Family",
                                f"+142555506{i:02d}")
            ids.append(str(fam.id))
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/invites/",
            {"family_ids": ids}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["pending_count"], 4)
        self.assertTrue(resp.data["over_pending_target"])
        self.assertIn("warning", resp.data)

    def test_auto_top_up_three_stale_first_one_pending_per_family(self):
        base = self.shifts["Base Shelter"]
        fams = []
        for i, days in enumerate([None, 300, 100, 20, 5]):
            _u, fam = self.make(f"Auto {chr(65+i)} Family",
                                f"+142555507{i:02d}", auto=True,
                                last_served_days=days)
            fams.append(fam)
        _u, off = self.make("Auto Off Family", "+14255550799",
                            auto=False)
        report = run_daily_auto_scheduling()
        # Base/Near/Far Signups exist; one pending auto per family
        # caps total auto invites at the 5 auto-ON families, and
        # the earliest Signup (same date, shelter order) fills
        # stale-first. Base gets never + 300d + 100d.
        base_invited = set(ShiftOffer.objects.filter(
            shift=base, source="auto",
            status=ShiftOffer.Status.OFFERED)
            .values_list("family_id", flat=True))
        self.assertEqual(base_invited,
                         {fams[0].id, fams[1].id, fams[2].id})
        self.assertFalse(ShiftOffer.objects.filter(family=off).exists())
        self.assertGreaterEqual(report["offered"], 3)
        # Second run: no duplicates, one pending auto per family.
        run_daily_auto_scheduling()
        for fam in fams:
            self.assertLessEqual(ShiftOffer.objects.filter(
                family=fam, source="auto",
                status=ShiftOffer.Status.OFFERED).count(), 1)

    def test_auto_eligibility_exclusions(self):
        base = self.shifts["Base Shelter"]
        _u, same_date = self.make("Same Date Family", "+14255550801",
                                  auto=True)
        other_shift = self.shifts["Far Shelter"]
        ShiftOffer.objects.create(
            shift=other_shift, family=same_date,
            status=ShiftOffer.Status.ACCEPTED, role="cook")
        _u, ineligible = self.make("Ineligible Family",
                                   "+14255550802", auto=True)
        ShelterVolunteer.objects.create(
            shelter=self.base, family=ineligible, eligible=False)
        _u, terminal = self.make("Terminal Family", "+14255550803",
                                 auto=True)
        ShiftOffer.objects.create(
            shift=base, family=terminal,
            status=ShiftOffer.Status.EXPIRED,
            terminal_reason=ShiftOffer.TerminalReason.EXPIRED)
        names = [c["family"].name
                 for c in invite_candidates(base, auto=True)]
        self.assertNotIn("Same Date Family", names)
        self.assertNotIn("Ineligible Family", names)
        self.assertNotIn("Terminal Family", names)

    def test_reminders_day1_day2_expiry_day3_next_family(self):
        base = self.shifts["Base Shelter"]
        # Only these two auto families can fill Base (host/other
        # are auto-off), so expiry must invite the next one.
        _u, first = self.make("First Family", "+14255550901",
                              auto=True)
        _u, second = self.make("Second Family", "+14255550902",
                               auto=True, last_served_days=30)
        for shift in (self.shifts["Near Shelter"],
                      self.shifts["Far Shelter"]):
            shift.status = Shift.Status.CANCELLED
            shift.save(update_fields=["status"])
        run_daily_auto_scheduling()
        offer = ShiftOffer.objects.get(
            shift=base, family=first, status=ShiftOffer.Status.OFFERED)
        # Day 1 reminder, deduped same day; day 2 reminder; no 3rd.
        ShiftOffer.objects.filter(pk=offer.pk).update(
            offered_at=timezone.now() - timedelta(days=1, hours=1))
        self.assertEqual(remind_waiting_offers(), 1)  # first due day 1
        self.assertEqual(remind_waiting_offers(), 0)
        offer.refresh_from_db()
        self.assertEqual(offer.reminders_sent, 1)
        ShiftOffer.objects.filter(pk=offer.pk).update(
            offered_at=timezone.now() - timedelta(days=2, hours=1),
            last_offer_reminder_at=timezone.now() - timedelta(days=1))
        remind_waiting_offers()
        offer.refresh_from_db()
        self.assertEqual(offer.reminders_sent, 2)
        # Day 3: expire, organizer notified, next family same run.
        # Second already pending, so add a third stale family.
        _u, third = self.make("Third Family", "+14255550903",
                              auto=True, last_served_days=10)
        ShiftOffer.objects.filter(pk=offer.pk).update(
            offered_at=timezone.now() - timedelta(days=3, hours=1),
            expires_at=timezone.now() - timedelta(hours=1))
        report = run_daily_auto_scheduling()
        self.assertEqual(report["expired"], 1, report)
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.EXPIRED)
        self.assertEqual(offer.terminal_reason, "expired")
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=self.organizer,
            kind="organizer_alert").exists())
        self.assertTrue(ShiftOffer.objects.filter(
            shift=base, family=third, source="auto",
            status=ShiftOffer.Status.OFFERED).exists())
        # Expired family never re-invited to this Signup.
        self.assertFalse(ShiftOffer.objects.filter(
            shift=base, family=first,
            status=ShiftOffer.Status.OFFERED).exists())

    def test_host_filled_delivery_invite_and_kill_switch(self):
        base = self.shifts["Base Shelter"]
        _u, fam = self.make("Kill Family", "+14255551001", auto=True)
        self.program.auto_scheduling_enabled = False
        self.program.save(update_fields=["auto_scheduling_enabled"])
        report = run_daily_auto_scheduling()
        self.assertEqual(report["offered"], 0, report)
        self.program.auto_scheduling_enabled = True
        self.program.save(update_fields=["auto_scheduling_enabled"])
        # Host filled, delivery open: Delivery-intent auto invite.
        ShiftOffer.objects.create(
            shift=base, family=self.host,
            status=ShiftOffer.Status.ACCEPTED, role="cook")
        for shift in (self.shifts["Near Shelter"],
                      self.shifts["Far Shelter"]):
            shift.status = Shift.Status.CANCELLED
            shift.save(update_fields=["status"])
        report = run_daily_auto_scheduling()
        self.assertEqual(report["offered"], 1, report)
        offer = ShiftOffer.objects.get(family=fam)
        self.assertEqual(offer.role, ShiftOffer.Role.DELIVERY)

    @override_settings(WHATSAPP_SIGNUP_INVITE_TEMPLATE="signup_invite")
    def test_signup_invite_template_when_approved(self):
        base = self.shifts["Base Shelter"]
        _u, fam = self.make("Template Family", "+14255551101")
        offer = ShiftOffer.objects.create(
            shift=base, family=fam, source="organizer")
        send_invite_notification(offer)
        log = NotificationLog.objects.filter(
            reference_id=str(offer.id)).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.template, "signup_invite")

    def test_knobs_deleted(self):
        self.assertFalse(hasattr(Program, "auto_gap_days"))
        self.assertFalse(hasattr(WhatsAppOptIn, "auto_gap_days"))
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.host.id}/whatsapp-opt-in/",
            {"status": "config", "gap_days": 3}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data.get("code"), "config_removed")

    def test_future_signup_date_sanity(self):
        self.assertGreaterEqual(self.date, timezone.localdate())
        self.assertEqual(next_sunday().weekday(), 6)


class TestFamilyCandidateExclusionTests(
        ShelterGroupingBase, AnnalakshmiAPITestCase):
    """Test/fictional families never appear as invite candidates
    or next auto candidates (Kamal, Dec 28 2026)."""

    def make(self, name, phone, auto=False, is_demo=False):
        user = User.objects.create_user(phone=phone, name=name)
        family, _ = make_family(name, phone=phone, user=user)
        if is_demo:
            family.is_demo = True
            family.save(update_fields=["is_demo"])
        join_program(family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=auto)
        return user, family

    def test_demo_and_fictional_number_families_excluded(self):
        base = self.shifts["Base Shelter"]
        _u, real = self.make("Real Family", "+14255550701",
                             auto=True)
        # Only a fictional 555-01XX number: a test fixture family.
        _u, fictional = self.make("Fixture Family",
                                  "+14255550161", auto=True)
        _u, demo = self.make("Demo Family", "+14255550702",
                             auto=True, is_demo=True)
        # A real number alongside a fictional one stays eligible.
        _u, mixed = self.make("Mixed Family", "+14255550703",
                              auto=True)
        mixed.members.create(name="Mixed Second",
                             phone="+14255550162")

        candidate_ids = {c["family"].id
                         for c in invite_candidates(base)}
        self.assertIn(real.id, candidate_ids)
        self.assertIn(mixed.id, candidate_ids)
        self.assertNotIn(fictional.id, candidate_ids)
        self.assertNotIn(demo.id, candidate_ids)

        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{base.id}/invites/")
        self.assertEqual(resp.status_code, 200, resp.data)
        suggested = [r["family_name"]
                     for r in resp.data["suggestions"]]
        next_auto = [r["family_name"]
                     for r in resp.data["next_auto_candidates"]]
        for names in (suggested, next_auto):
            self.assertNotIn("Fixture Family", names)
            self.assertNotIn("Demo Family", names)
        self.assertIn("Real Family", suggested)
