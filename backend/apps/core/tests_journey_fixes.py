"""Journey-test breaks: parties, shelter join mapping, merge confirm,
minor phone/claim, waitlist leave, application withdraw, phone-change
staging code. Fictional 555 numbers only."""
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import User, VolunteerClaimConflict
from apps.accounts.services import request_otp, verify_otp_detailed
from apps.families.models import Family, FamilyMember
from apps.programs.models import Program, get_default_program
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    Shift,
    ShiftApplication,
    WaitlistEntry,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class JourneyFixesTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Journey Shelter", slug="journey-shelter",
            program=self.program, meals_needed=30)
        self.me = make_user("+14255550601", "Me")
        self.my_family, _ = make_family(
            "Journey Family", phone="+14255550601", user=self.me)
        join_program(self.my_family, self.program)
        auth(self.client, self.me)

    def _party(self, title, days, status="open", capacity=8, host=None):
        host = host or self.my_family
        return CookingParty.objects.create(
            host_family=host, program=self.program, title=title,
            date=self.today + timedelta(days=days), status=status,
            capacity_guests=capacity)

    def _other_family(self, phone="+14255550602"):
        other, _ = make_family("Host Family", phone=phone)
        join_program(other, self.program)
        return other

    def test_parties_default_future_open_only(self):
        host = self._other_family()
        future = self._party("Future", 7, host=host)
        self._party("Past", -7, host=host)
        self._party("Full status", 7, status="full", host=host)
        self._party("Cancelled", 7, status="cancelled", host=host)
        resp = self.client.get("/api/v1/parties/")
        self.assertEqual([r["id"] for r in resp.data], [str(future.id)])
        # Explicit view=all still reaches history.
        resp = self.client.get("/api/v1/parties/?view=all")
        self.assertEqual(len(resp.data), 4)

    def test_party_join_rejects_past_and_full(self):
        host = self._other_family()
        past = self._party("Past", -1, host=host)
        resp = self.client.post(
            f"/api/v1/parties/{past.id}/join-requests/", {}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "party_past")

        full = self._party("Full", 7, capacity=2, host=host)
        guest, _ = make_family("Guest Family", phone="+14255550603")
        JoinRequest.objects.create(
            party=full, family=guest, guest_count=2, status="accepted")
        resp = self.client.post(
            f"/api/v1/parties/{full.id}/join-requests/",
            {"guest_count": 1}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "party_full")
        self.assertFalse(JoinRequest.objects.filter(
            party=full, family=self.my_family).exists())

        open_party = self._party("Open", 7, capacity=4, host=host)
        resp = self.client.post(
            f"/api/v1/parties/{open_party.id}/join-requests/",
            {"guest_count": 2}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)

    def test_program_join_with_shelter_slug_creates_no_mapping(self):
        # Signup never maps a family to a shelter; a legacy
        # shelter_slug is accepted and ignored.
        other_program = Program.objects.create(
            name="Other", slug="other-journey", brand_name="Annalakshmi")
        shelter = Shelter.objects.create(
            name="Other Shelter", slug="other-shelter",
            program=other_program)
        resp = self.client.post(
            f"/api/v1/programs/{other_program.slug}/join/",
            {"shelter_slug": "other-shelter"}, format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        self.assertFalse(ShelterVolunteer.objects.filter(
            shelter=shelter, family=self.my_family).exists())
        self.my_family.refresh_from_db()
        self.assertIsNone(self.my_family.preferred_shelter)
        self.assertIsNone(resp.data["main_shelter_id"])

    def test_family_create_with_shelter_slug_creates_no_mapping(self):
        new_user = make_user("+14255550604", "New")
        auth(self.client, new_user)
        resp = self.client.post("/api/v1/families/", {
            "name": "New Family", "program_slug": self.program.slug,
            "shelter_slug": "journey-shelter",
            "preferred_shelter": str(self.shelter.id)}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        family = Family.objects.get(name="New Family")
        self.assertFalse(ShelterVolunteer.objects.filter(
            shelter=self.shelter, family=family).exists())
        self.assertIsNone(family.preferred_shelter)

    def test_merge_requires_confirm_flag(self):
        other, _ = make_family("Other Family", phone="+14255550605")
        join_program(other, self.program)
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Spouse", "relationship": "spouse",
            "phone": "+14255550605"}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "needs_merge_confirm")
        self.assertTrue(resp.data["needs_merge_confirm"])
        # Nothing merged yet.
        self.assertTrue(Family.objects.filter(pk=other.pk).exists())
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Spouse", "relationship": "spouse",
            "phone": "+14255550605", "confirm_merge": True},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["merged"])
        self.assertFalse(Family.objects.filter(pk=other.pk).exists())

    def test_minor_phone_stripped_and_never_merges(self):
        other, _ = make_family("Other Family", phone="+14255550606")
        join_program(other, self.program)
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Kid", "relationship": "child",
            "phone": "+14255550606", "is_minor_override": True},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["phone"], "")
        self.assertTrue(resp.data["phone_stripped_for_minor"])
        self.assertTrue(Family.objects.filter(pk=other.pk).exists())
        # DOB-under-18 also strips.
        dob = self.today.replace(year=self.today.year - 10).isoformat()
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Kid Two", "relationship": "child",
            "phone": "+14255550607", "date_of_birth": dob},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["phone"], "")

    def test_minor_record_cannot_be_claimed_by_otp(self):
        family, _ = make_family("Kid Family", phone="+14255550608")
        kid = FamilyMember.objects.create(
            family=family, name="Kid", relationship="child",
            phone="+14255550609", is_minor_override=True)
        join_program(family, self.program)
        _, code = request_otp("+14255550609")
        result = verify_otp_detailed("+14255550609", code)
        self.assertFalse(result["claimed_volunteer_record"])
        self.assertTrue(result["claim_conflict"])
        kid.refresh_from_db()
        self.assertIsNone(kid.user)
        self.assertTrue(VolunteerClaimConflict.objects.filter(
            phone="+14255550609", kind="minor_record").exists())

    def test_waitlist_shelter_name_and_leave(self):
        resp = self.client.post("/api/v1/waitlist/", {
            "shelter": str(self.shelter.id)}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["shelter_name"], "Journey Shelter")
        self.assertTrue(resp.data["is_mine"])
        entry_id = resp.data["id"]
        resp = self.client.get("/api/v1/waitlist/mine/")
        self.assertEqual(resp.data[0]["shelter_name"], "Journey Shelter")
        resp = self.client.delete(f"/api/v1/waitlist/{entry_id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "withdrawn")
        # Gone from my live list; leaving again is idempotent.
        self.assertEqual(self.client.get("/api/v1/waitlist/mine/").data, [])
        resp = self.client.delete(f"/api/v1/waitlist/{entry_id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(WaitlistEntry.objects.get(pk=entry_id).status,
                         "withdrawn")

    def test_application_withdraw_own_pending_only(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7))
        app = ShiftApplication.objects.create(
            shift=shift, family=self.my_family, status="pending")
        resp = self.client.post(
            f"/api/v1/applications/{app.id}/withdraw/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "withdrawn")
        # Idempotent.
        resp = self.client.post(
            f"/api/v1/applications/{app.id}/withdraw/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        # Approved cannot withdraw here.
        app2 = ShiftApplication.objects.create(
            shift=shift, family=self.my_family, role="cook",
            status="approved")
        resp = self.client.post(
            f"/api/v1/applications/{app2.id}/withdraw/", {}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        # Another family's application is invisible.
        other, _ = make_family("Other Family", phone="+14255550610")
        app3 = ShiftApplication.objects.create(
            shift=shift, family=other, status="pending")
        resp = self.client.post(
            f"/api/v1/applications/{app3.id}/withdraw/", {}, format="json")
        self.assertEqual(resp.status_code, 404, resp.data)

    @override_settings(APP_ENVIRONMENT="staging", DEBUG=False,
                       WHATSAPP_PROVIDER="console")
    def test_phone_change_staging_code_returned_honestly(self):
        resp = self.client.post("/api/v1/me/phone-change/request/", {
            "new_phone": "+14255550611"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("staging_demo_code", resp.data)
        self.assertIn("no WhatsApp message was sent", resp.data["detail"])
        # And the returned code actually verifies.
        resp = self.client.post("/api/v1/me/phone-change/verify/", {
            "code": resp.data["staging_demo_code"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(User.objects.get(pk=self.me.pk).phone,
                         "+14255550611")

    @override_settings(APP_ENVIRONMENT="staging", DEBUG=False,
                       WHATSAPP_PROVIDER="cloud",
                       WHATSAPP_ACCESS_TOKEN="",
                       WHATSAPP_PHONE_NUMBER_ID="")
    def test_phone_change_no_staging_code_when_cloud_provider(self):
        # Cloud provider (here unconfigured for this program): no
        # staging/dev code in the response, and the send failure is
        # surfaced (502) instead of claiming the code was sent.
        resp = self.client.post("/api/v1/me/phone-change/request/", {
            "new_phone": "+14255550612"}, format="json")
        self.assertEqual(resp.status_code, 502, resp.data)
        self.assertEqual(resp.data["code"], "whatsapp_send_failed")
        self.assertNotIn("staging_demo_code", resp.data)
        self.assertNotIn("dev_code", resp.data)
