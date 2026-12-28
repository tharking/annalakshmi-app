"""Asks to serve removed (Kamal, Dec 28 2026): instant signup and
instant cook-together contributor join, 410 approval endpoints, and
the one-time legacy pending cleanup. Fictional data only."""
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.models import NotificationLog
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    Shift,
    ShiftApplication,
    ShiftOffer,
)
from apps.shifts.services import cleanup_legacy_asks

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class AsksRemovedBase(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", city="Bellevue",
            meals_needed=80)
        self.host_user = make_user("+14255550110", "Host Parent")
        self.host, _ = make_family(
            "Host Family", phone="+14255550110", user=self.host_user,
            address="9 Host Home Ln")
        join_program(self.host, self.program)
        self.guest_user = make_user("+14255550111", "Guest Parent")
        self.guest, _ = make_family(
            "Guest Family", phone="+14255550111", user=self.guest_user)
        join_program(self.guest, self.program)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=80)
        ShiftOffer.objects.create(
            shift=self.shift, family=self.host, role="cook",
            status="accepted")
        self.party = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            shift=self.shift, title="Cook together",
            date=self.shift.date, address="9 Host Home Ln",
            capacity_guests=8)

    def family(self, name, phone):
        fam, _ = make_family(name, phone=phone)
        join_program(fam, self.program)
        return fam


class InstantPartyJoinTests(AsksRemovedBase):
    def test_join_confirms_contributor_and_shares_address(self):
        auth(self.client, self.guest_user)
        rows = self.client.get("/api/v1/parties/").data
        self.assertIsNone(rows[0]["address"])
        resp = self.client.post(
            f"/api/v1/parties/{self.party.id}/join-requests/",
            {"guest_count": 2}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "accepted")
        join_id = resp.data["id"]
        self.assertTrue(ShiftOffer.objects.filter(
            shift=self.shift, family=self.guest, role="contributor",
            status="accepted").exists())
        self.assertTrue(ShiftApplication.objects.filter(
            shift=self.shift, family=self.guest, role="contributor",
            status="approved").exists())
        # Host notified the family joined (not asked).
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255550110",
            body__contains="joined your cooking group").exists())
        rows = self.client.get("/api/v1/parties/").data
        self.assertEqual(rows[0]["address"], "9 Host Home Ln")
        # Idempotent re-join.
        resp = self.client.post(
            f"/api/v1/parties/{self.party.id}/join-requests/",
            {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(JoinRequest.objects.filter(
            party=self.party, family=self.guest,
            status="accepted").count(), 1)
        # Host accept/decline are gone.
        auth(self.client, self.host_user)
        for action in ("accept", "decline"):
            resp = self.client.post(
                f"/api/v1/join-requests/{join_id}/{action}/",
                {}, format="json")
            self.assertEqual(resp.status_code, 410, resp.data)
            self.assertEqual(
                resp.data["code"], "party_join_approval_removed")

    def test_join_guards_capacity_cap_blocked_past_full(self):
        auth(self.client, self.guest_user)
        # Capacity: party-only, already at capacity.
        small = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            title="Small party", date=self.today + timedelta(days=7),
            capacity_guests=1)
        other = self.family("Other Family", "+14255550112")
        JoinRequest.objects.create(
            party=small, family=other, guest_count=1, status="accepted")
        resp = self.client.post(
            f"/api/v1/parties/{small.id}/join-requests/", {},
            format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "party_full")
        self.assertFalse(JoinRequest.objects.filter(
            party=small, family=self.guest).exists())
        # Contributor cap of 8 on the Signup.
        capped_shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=14))
        ShiftOffer.objects.create(
            shift=capped_shift, family=self.host, role="cook",
            status="accepted")
        for i in range(8):
            fam = self.family(f"Contributor {chr(65 + i)} Family",
                              f"+1425555012{i}")
            ShiftOffer.objects.create(
                shift=capped_shift, family=fam, role="contributor",
                status="accepted")
        capped = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            shift=capped_shift, title="Capped party",
            date=capped_shift.date, capacity_guests=20)
        resp = self.client.post(
            f"/api/v1/parties/{capped.id}/join-requests/", {},
            format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "party_full")
        # Past and full-status parties.
        past = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            title="Past party", date=self.today - timedelta(days=1))
        resp = self.client.post(
            f"/api/v1/parties/{past.id}/join-requests/", {},
            format="json")
        self.assertEqual(resp.data["code"], "party_past")
        full = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            title="Full party", date=self.today + timedelta(days=7),
            status="full")
        resp = self.client.post(
            f"/api/v1/parties/{full.id}/join-requests/", {},
            format="json")
        self.assertEqual(resp.data["code"], "party_full")
        # Blocked family cannot join.
        self.program.blocked_phone_numbers = ["+14255550111"]
        self.program.save(update_fields=["blocked_phone_numbers"])
        resp = self.client.post(
            f"/api/v1/parties/{self.party.id}/join-requests/", {},
            format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")


class AskEndpointsGoneTests(AsksRemovedBase):
    def test_application_endpoints_410_apply_stays_instant(self):
        app = ShiftApplication.objects.create(
            shift=self.shift, family=self.guest, role="delivery")
        auth(self.client, self.guest_user)
        for method, url in [
                ("get", f"/api/v1/shifts/{self.shift.id}/applications/"),
                ("get", "/api/v1/applications/mine/"),
                ("post", f"/api/v1/applications/{app.id}/approve/"),
                ("post", f"/api/v1/applications/{app.id}/reject/"),
                ("post", f"/api/v1/applications/{app.id}/withdraw/")]:
            resp = getattr(self.client, method)(url, {}, format="json")
            self.assertEqual(resp.status_code, 410, (url, resp.data))
            self.assertEqual(resp.data["code"], "asks_removed")
        app.refresh_from_db()
        self.assertEqual(app.status, "pending")
        # Apply still instant-confirms an open role.
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/apply/",
            {"role": "contributor"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "approved")
        # No pending-application count on the Signup payload.
        resp = self.client.get(f"/api/v1/shifts/{self.shift.id}/")
        self.assertNotIn("pending_applications", resp.data)


class LegacyCleanupTests(AsksRemovedBase):
    def _pending_app(self, shift, family, role="cook_delivery"):
        return ShiftApplication.objects.create(
            shift=shift, family=family, role=role, status="pending")

    def test_cleanup_dry_run_apply_and_idempotent(self):
        # Future open role: earliest confirms, later asks notified.
        open_shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=21))
        winner = self.family("Winner Family", "+14255550130")
        later = self.family("Later Family", "+14255550131")
        delivery_ask = self.family("Delivery Family", "+14255550132")
        app_winner = self._pending_app(open_shift, winner)
        app_later = self._pending_app(open_shift, later)
        app_delivery = self._pending_app(
            open_shift, delivery_ask, role="delivery")
        # Past Signup and already-filled slot close quietly.
        past_shift = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=7))
        past_family = self.family("Past Family", "+14255550133")
        app_past = self._pending_app(past_shift, past_family)
        filled_family = self.family("Filled Family", "+14255550134")
        app_filled = self._pending_app(self.shift, filled_family)
        ShiftOffer.objects.create(
            shift=self.shift, family=self.host, role="delivery",
            status="accepted")
        # Blocked earliest is skipped quietly; next family confirms.
        blocked_shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=28))
        blocked = self.family("Blocked Family", "+14255550135")
        next_family = self.family("Next Family", "+14255550136")
        app_blocked = self._pending_app(blocked_shift, blocked)
        app_next = self._pending_app(blocked_shift, next_family)
        self.program.blocked_phone_numbers = ["+14255550135"]
        self.program.save(update_fields=["blocked_phone_numbers"])
        # Party joins: earliest fits capacity, next does not; past
        # party join closes.
        party = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            title="Legacy party", date=self.today + timedelta(days=21),
            capacity_guests=2)
        join_winner = JoinRequest.objects.create(
            party=party, family=winner, guest_count=2)
        join_later = JoinRequest.objects.create(
            party=party, family=later, guest_count=1)
        past_party = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            title="Legacy past party",
            date=self.today - timedelta(days=7))
        join_past = JoinRequest.objects.create(
            party=past_party, family=past_family)

        logs_before = NotificationLog.objects.count()
        dry = cleanup_legacy_asks()
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["applications_pending"], 7)
        self.assertEqual(dry["applications_confirmed"], 2)
        self.assertEqual(dry["applications_closed_notified"], 2)
        self.assertEqual(dry["applications_closed_quietly"], 3)
        self.assertEqual(dry["join_requests_pending"], 3)
        self.assertEqual(dry["join_requests_accepted"], 1)
        self.assertEqual(dry["join_requests_closed"], 2)
        # Dry run changed and sent nothing.
        self.assertEqual(ShiftApplication.objects.filter(
            status="pending").count(), 7)
        self.assertEqual(JoinRequest.objects.filter(
            status="pending").count(), 3)
        self.assertEqual(NotificationLog.objects.count(), logs_before)

        applied = cleanup_legacy_asks(apply=True)
        self.assertFalse(applied["dry_run"])
        for key in dry:
            if key != "dry_run":
                self.assertEqual(applied[key], dry[key], key)
        for app, status in [
                (app_winner, "approved"), (app_later, "rejected"),
                (app_delivery, "rejected"), (app_past, "rejected"),
                (app_filled, "rejected"), (app_blocked, "rejected"),
                (app_next, "approved")]:
            app.refresh_from_db()
            self.assertEqual(app.status, status, app.id)
        self.assertTrue(ShiftOffer.objects.filter(
            shift=open_shift, family=winner, role="cook_delivery",
            status="accepted").exists())
        self.assertTrue(ShiftOffer.objects.filter(
            shift=blocked_shift, family=next_family,
            status="accepted").exists())
        # Later families told the slot filled; quiet closures not.
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255550131",
            body__contains="that slot is now filled").exists())
        self.assertFalse(NotificationLog.objects.filter(
            phone="+14255550133",
            body__contains="that slot is now filled").exists())
        self.assertFalse(NotificationLog.objects.filter(
            phone="+14255550134",
            body__contains="that slot is now filled").exists())
        join_winner.refresh_from_db()
        join_later.refresh_from_db()
        join_past.refresh_from_db()
        self.assertEqual(join_winner.status, "accepted")
        self.assertEqual(join_later.status, "cancelled")
        self.assertEqual(join_past.status, "cancelled")

        # Idempotent: second apply is all zeroes, sends nothing.
        logs_after = NotificationLog.objects.count()
        again = cleanup_legacy_asks(apply=True)
        self.assertEqual(again["applications_pending"], 0)
        self.assertEqual(again["join_requests_pending"], 0)
        self.assertEqual(again["applications_confirmed"], 0)
        self.assertEqual(again["join_requests_accepted"], 0)
        self.assertEqual(NotificationLog.objects.count(), logs_after)

    def test_cleanup_command_dry_run_default_then_apply(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=21))
        app = self._pending_app(shift, self.guest)
        out = StringIO()
        call_command("cleanup_legacy_asks", stdout=out)
        self.assertIn("dry run", out.getvalue())
        self.assertIn("applications_confirmed=1", out.getvalue())
        app.refresh_from_db()
        self.assertEqual(app.status, "pending")
        out = StringIO()
        call_command("cleanup_legacy_asks", "--apply", stdout=out)
        self.assertIn("(apply)", out.getvalue())
        app.refresh_from_db()
        self.assertEqual(app.status, "approved")
        out = StringIO()
        call_command("cleanup_legacy_asks", "--apply", stdout=out)
        self.assertIn("applications_pending=0", out.getvalue())
