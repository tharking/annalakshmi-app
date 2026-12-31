"""Auto-cancel past unfilled Signups after a grace week, delivery
auto-invites, and organizer invite history. Fictional data only."""
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.communications.models import AppNotification, WhatsAppOptIn
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import (
    CookingParty,
    DeliveryRun,
    Photo,
    ServiceRecord,
    Shift,
    ShiftOffer,
)
from apps.shifts.services import (
    assign_family,
    auto_cancel_past_unfilled,
    invite_status_rows,
    past_unfilled_info,
    run_daily_auto_scheduling,
    top_up_auto_invites,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class AutoCancelInviteHistoryTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Grace Shelter", program=self.program,
            city="Fictional", meals_needed=30)
        self.organizer = User.objects.create_user(
            phone="+14255550701", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.host_user = User.objects.create_user(
            phone="+14255550702", name="Host")
        self.host, _ = make_family(
            "Grace Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)

    def auth(self, user):
        from rest_framework.authtoken.models import Token

        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")

    def make_auto(self, name, phone):
        user = User.objects.create_user(phone=phone, name=name)
        family, _ = make_family(name, phone=phone, user=user)
        join_program(family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=True)
        return family

    def past_shift(self, days=7, shelter=None):
        return Shift.objects.create(
            shelter=shelter or self.shelter,
            date=self.today - timedelta(days=days),
            meals_needed=30)

    def test_grace_week_label_and_no_cancel_before_day7(self):
        shift = self.past_shift(days=3)
        info = past_unfilled_info(shift, today=self.today)
        self.assertEqual(info["missing_roles"], ["host", "delivery"])
        self.assertEqual(
            info["auto_cancel_date"],
            (self.today + timedelta(days=4)).isoformat())
        self.assertIn("auto-cancels", info["label"])
        result = auto_cancel_past_unfilled(today=self.today)
        self.assertEqual(result["cancelled"], [])
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.OPEN)

    def test_auto_cancel_no_host_expires_pending_no_credit(self):
        shift = self.past_shift(days=7)
        pending_family = self.make_auto(
            "Pending Family", "+14255550703")
        pending = ShiftOffer.objects.create(
            shift=shift, family=pending_family,
            status=ShiftOffer.Status.OFFERED, source="auto")
        contributor = self.make_auto(
            "Contributor Family", "+14255550704")
        assign_family(shift, contributor, "contributor",
                      notify=False)
        party = CookingParty.objects.filter(shift=shift).first()
        result = auto_cancel_past_unfilled(today=self.today)
        self.assertEqual(result["cancelled"], [str(shift.id)])
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.CANCELLED)
        self.assertEqual(shift.cancel_reason, "no_host_found")
        self.assertIsNotNone(shift.cancelled_at)
        pending.refresh_from_db()
        self.assertEqual(pending.status, ShiftOffer.Status.EXPIRED)
        self.assertFalse(ServiceRecord.objects.filter(
            shift=shift).exists())
        if party is not None:
            party.refresh_from_db()
            self.assertEqual(party.status, CookingParty.Status.CANCELLED)
        # Batched organizer summary, no family spam.
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=self.organizer).exists())
        self.assertFalse(AppNotification.objects.filter(
            family=pending_family).exists())
        # History retained, ending with auto-cancel event.
        rows = invite_status_rows(shift)
        self.assertEqual(rows[-1]["kind"], "auto_cancel")
        self.assertEqual(rows[-1]["cancel_reason"], "no_host_found")

    def test_host_only_grouped_auto_completes_not_cancels(self):
        near = Shelter.objects.create(
            name="Grace Near Shelter", program=self.program,
            city="Fictional", latitude=47.01, longitude=-122.0,
            meals_needed=20)
        self.shelter.latitude = 47.0
        self.shelter.longitude = -122.0
        self.shelter.save()
        future = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=7), meals_needed=30)
        linked = Shift.objects.create(
            shelter=near, date=future.date, meals_needed=20)
        assign_family(future, self.host, "cook", notify=False)
        Shift.objects.filter(pk__in=[future.pk, linked.pk]).update(
            date=self.today - timedelta(days=8))
        result = auto_cancel_past_unfilled(today=self.today)
        self.assertEqual(result["cancelled"], [])
        from apps.shifts.services import auto_complete_past_signups
        done = auto_complete_past_signups(today=self.today)
        self.assertEqual(done["completed"], [str(future.id)])
        for row in Shift.objects.filter(
                pk__in=[future.pk, linked.pk]):
            self.assertEqual(row.status, Shift.Status.READY_FOR_POST)
            self.assertEqual(row.completion_source, "app")
        run = DeliveryRun.objects.filter(shift=future).first()
        self.assertIsNotNone(run)
        self.assertEqual(run.status, DeliveryRun.Status.DELIVERED)
        self.assertEqual(run.family, self.host)

    def test_recorded_service_never_auto_cancels(self):
        cases = []
        pics = self.past_shift(days=10)
        assign_family(pics, self.host, "cook", notify=False)
        Photo.objects.create(
            shift=pics, image_url="https://example.com/p.jpg",
            consent_confirmed=True, uploaded_by=self.host_user)
        cases.append(pics)
        shelter2 = Shelter.objects.create(
            name="Credit Shelter", program=self.program,
            meals_needed=30)
        credit = self.past_shift(days=10, shelter=shelter2)
        ServiceRecord.objects.create(
            family=self.host, shelter=shelter2, shift=credit,
            service_date=credit.date, meals_served=30,
            verified=True)
        cases.append(credit)
        shelter3 = Shelter.objects.create(
            name="Ready Shelter", program=self.program,
            meals_needed=30)
        ready = self.past_shift(days=10, shelter=shelter3)
        Shift.objects.filter(pk=ready.pk).update(
            status=Shift.Status.READY_FOR_POST)
        ready.refresh_from_db()
        cases.append(ready)
        result = auto_cancel_past_unfilled(today=self.today)
        self.assertEqual(result["cancelled"], [])
        self.assertEqual(set(result["flagged"]), {str(credit.id)})
        for case in cases:
            case.refresh_from_db()
            self.assertNotEqual(case.status, Shift.Status.CANCELLED)

    def test_delivery_auto_invites_target3_and_host_intent(self):
        future = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=7), meals_needed=30)
        assign_family(future, self.host, "cook", notify=False)
        for i in range(4):
            self.make_auto(
                f"Auto Family {chr(65 + i)}",
                f"+1425555071{i}")
        created, _skipped = top_up_auto_invites(
            future, today=self.today)
        self.assertEqual(len(created), 3)
        self.assertTrue(all(
            o.role == ShiftOffer.Role.DELIVERY for o in created))
        # Next-auto payload matches the open delivery role.
        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{future.id}/invites/")
        self.assertEqual(resp.data["open_role_intent"], "delivery")
        self.assertEqual(resp.data["auto_invite_role"], "delivery")
        self.assertEqual(len(resp.data["next_auto_candidates"]), 1)

    def test_both_open_any_and_delivery_filled_host_intent(self):
        future = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=7), meals_needed=30)
        self.make_auto("Any Family", "+14255550720")
        created, _ = top_up_auto_invites(future, today=self.today)
        self.assertEqual(created[0].role,
                         ShiftOffer.Role.COOK_DELIVERY)
        ShiftOffer.objects.all().delete()
        driver = self.make_auto("Driver Family", "+14255550721")
        assign_family(future, driver, "delivery", notify=False)
        created, _ = top_up_auto_invites(future, today=self.today)
        self.assertTrue(created)
        self.assertTrue(all(
            o.role == ShiftOffer.Role.COOK for o in created))

    def test_daily_cron_cancels_and_tops_up_delivery(self):
        past = self.past_shift(days=9)
        future = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=7), meals_needed=30)
        assign_family(future, self.host, "cook", notify=False)
        self.make_auto("Cron Auto Family", "+14255550722")
        report = run_daily_auto_scheduling(today=self.today)
        self.assertEqual(report["auto_cancelled"], 1, report)
        self.assertEqual(report["offered"], 1, report)
        past.refresh_from_db()
        self.assertEqual(past.status, Shift.Status.CANCELLED)
        offer = ShiftOffer.objects.get(
            shift=future, status=ShiftOffer.Status.OFFERED)
        self.assertEqual(offer.role, ShiftOffer.Role.DELIVERY)

    def test_invite_history_organizer_only_and_family_page(self):
        shift = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=7), meals_needed=30)
        family = self.make_auto("History Family", "+14255550723")
        ShiftOffer.objects.create(
            shift=shift, family=family, source="auto",
            status=ShiftOffer.Status.DECLINED,
            terminal_reason=ShiftOffer.TerminalReason.SKIPPED,
            reminders_sent=2, responded_at=timezone.now())
        # Volunteer detail: no invite history.
        self.auth(self.host_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertNotIn("invite_history", resp.data)
        self.assertIsNone(resp.data["past_unfilled"])
        # Organizer detail: chronological history with outcome.
        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        rows = resp.data["invite_history"]
        self.assertEqual(rows[0]["status"], "skipped")
        self.assertEqual(rows[0]["reminders_sent"], 2)
        self.assertEqual(rows[0]["source"], "auto")
        # Family page: organizer sees history, other volunteer not.
        resp = self.client.get(
            f"/api/v1/families/{family.id}/detail/")
        self.assertEqual(
            resp.data["invites"]["history"][0]["status"], "skipped")
        self.auth(self.host_user)
        resp = self.client.get(
            f"/api/v1/families/{family.id}/detail/")
        self.assertNotIn("invites", resp.data)

    def test_past_unfilled_list_organizer_only_cancelled_past(self):
        past = self.past_shift(days=2)
        cancelled = Shift.objects.create(
            shelter=Shelter.objects.create(
                name="Cancelled Shelter", program=self.program,
                meals_needed=30),
            date=self.today - timedelta(days=2), meals_needed=30,
            status=Shift.Status.CANCELLED,
            cancel_reason="no_host_found",
            cancelled_at=timezone.now())
        self.auth(self.host_user)
        resp = self.client.get("/api/v1/shifts/?view=all")
        # view=all is the explicit escape hatch; default list:
        resp = self.client.get(
            f"/api/v1/shifts/?from={self.today - timedelta(days=30)}"
            f"&to={self.today}")
        ids = [str(r["id"]) for r in resp.data]
        self.assertNotIn(str(past.id), ids)
        self.assertIn(str(cancelled.id), ids)
        row = [r for r in resp.data
               if str(r["id"]) == str(cancelled.id)][0]
        self.assertEqual(row["cancel_reason_label"], "No host found")
        self.auth(self.organizer)
        resp = self.client.get(
            f"/api/v1/shifts/?from={self.today - timedelta(days=30)}"
            f"&to={self.today}")
        ids = [str(r["id"]) for r in resp.data]
        self.assertIn(str(past.id), ids)
        row = [r for r in resp.data if str(r["id"]) == str(past.id)][0]
        self.assertIn("auto-cancels", row["past_unfilled"]["label"])

    def test_grace_assign_allowed_beyond_grace_refused(self):
        past = self.past_shift(days=2)
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{past.id}/assign/",
            {"family_id": str(self.host.id),
             "role": "cook_delivery"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        old = Shift.objects.create(
            shelter=Shelter.objects.create(
                name="Old Shelter", program=self.program,
                meals_needed=30),
            date=self.today - timedelta(days=9), meals_needed=30)
        resp = self.client.post(
            f"/api/v1/shifts/{old.id}/assign/",
            {"family_id": str(self.host.id),
             "role": "cook_delivery"}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
