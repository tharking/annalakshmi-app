"""Self-service after claiming (Kamal, Dec 20 2026): a phone-only
volunteer who promotes to a user gains full self-service (join other
shelters/programs, own cross-program history, family/social/consent
updates, verified phone change) while the non-user path stays fully
functional with zero account creation, and claim conflicts surface to
supervisors instead of silently merging."""
import re
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import (
    OTPChallenge,
    PhoneChangeLog,
    User,
    VolunteerClaimConflict,
)
from apps.communications.models import NotificationLog
from apps.families.models import Family, FamilyMember
from apps.programs.models import Program, ProgramMembership, ProgramSupervisor
from apps.shelters.models import CoordinatorAssignment, Shelter, ShelterVolunteer
from apps.shifts.action_links import create_action_link
from apps.shifts.models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    Photo,
    ServiceRecord,
    Shift,
    ShiftOffer,
    VolunteerActionToken,
)
from apps.shifts.services import assign_family, send_due_reminders

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import PNG_1PX, auth


def latest_code(phone):
    """OTP code from the console-provider notification log (dev path)."""
    log = NotificationLog.objects.filter(phone=phone).latest("created_at")
    match = re.search(r"code is (\d{6})", log.body)
    assert match, log.body
    return match.group(1)


def backdate_otp():
    OTPChallenge.objects.all().update(
        created_at=timezone.now() - timedelta(minutes=5))


class SelfServiceFixture(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.prog_a = Program.objects.create(name="Program A", slug="program-a",
                                             brand_name="Annalakshmi A")
        self.prog_b = Program.objects.create(name="Program B", slug="program-b",
                                             brand_name="Annalakshmi B")
        self.shelter_a1 = Shelter.objects.create(
            program=self.prog_a, name="A One", meals_needed=50)
        self.shelter_a2 = Shelter.objects.create(
            program=self.prog_a, name="A Two", meals_needed=40)
        self.shelter_b1 = Shelter.objects.create(
            program=self.prog_b, name="B One", meals_needed=60)
        self.sup_a = make_user("+14255553001", "Supervisor A")
        ProgramSupervisor.objects.create(program=self.prog_a, user=self.sup_a)
        self.sup_b = make_user("+14255553002", "Supervisor B")
        ProgramSupervisor.objects.create(program=self.prog_b, user=self.sup_b)
        self.coord_a1 = make_user("+14255553003", "Coordinator A1")
        CoordinatorAssignment.objects.create(user=self.coord_a1,
                                             shelter=self.shelter_a1)

    def upload_phone_only(self, phone="4255553099", name="Phone Only Parent",
                          program=None, shelter_name="A One"):
        program = program or self.prog_a
        auth(self.client, self.sup_a if program == self.prog_a else self.sup_b)
        resp = self.client.post(
            f"/api/v1/programs/{program.slug}/volunteers/import/confirm/",
            {"rows": [{"name": name, "phone": phone,
                       "shelter": shelter_name}],
             # Supervisor attestation for an existing volunteer.
             "attest_whatsapp_opt_in": True}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return Family.objects.get(name=name)

    def login_via_api(self, phone, **extra):
        self.client.credentials()
        resp = self.client.post("/api/v1/auth/otp/request/",
                                {"phone": phone}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.post(
            "/api/v1/auth/otp/verify/",
            {"phone": phone, "code": latest_code(phone), **extra},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {resp.data['token']}")
        return resp


class NonUserJourneyTests(SelfServiceFixture):
    def test_complete_non_user_journey_zero_account(self):
        family = self.upload_phone_only()
        member = family.members.get()
        self.assertIsNone(member.user)
        self.assertFalse(User.objects.filter(phone="+14255553099").exists())
        # Coordinator assigns today's shift; offer message carries link.
        shift = Shift.objects.create(shelter=self.shelter_a1, date=self.today)
        auth(self.client, self.coord_a1)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/assign/",
            {"family_id": str(family.id), "role": "cook_delivery"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        log = NotificationLog.objects.filter(phone="+14255553099").latest(
            "created_at")
        raw = re.search(r"/party/([A-Za-z0-9_\-]+)/", log.body).group(1)
        # Reminder also carries a fresh link.
        self.assertGreaterEqual(send_due_reminders(today=self.today), 1)
        reminder = NotificationLog.objects.filter(
            phone="+14255553099", template__contains="reminder").latest(
            "created_at")
        self.assertIn("/party/", reminder.body)
        party = CookingParty.objects.get(shift=shift)
        party.address = "9 Host Home Ln"
        party.save()
        guest_user = make_user("+14255553011", "Guest")
        guest_family, _ = make_family("Guest Family", phone="+14255553011",
                                      user=guest_user)
        join_program(guest_family, self.prog_a)
        auth(self.client, guest_user)
        resp = self.client.post(f"/api/v1/parties/{party.id}/join-requests/",
                                {"guest_count": 2}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        join = JoinRequest.objects.get(party=party, family=guest_family)
        # Guest join already confirmed instantly; host acts with
        # no login at all: invite card, photo upload. Host join
        # approval links are gone (410).
        self.client.credentials()
        resp = self.client.get(f"/party/{raw}/?download=1")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("attachment", resp["Content-Disposition"])
        resp = self.client.post(
            f"/party/{raw}/join-requests/{join.id}/accept/", {})
        self.assertEqual(resp.status_code, 410)
        join.refresh_from_db()
        self.assertEqual(join.status, "accepted")
        with override_settings(MEDIA_ROOT="/tmp/annalakshmi-test-media"):
            resp = self.client.post(f"/party/{raw}/photos/", {
                "image": SimpleUploadedFile("cook.png", PNG_1PX,
                                            content_type="image/png"),
                "caption": "Cooking", "consent_confirmed": "true"})
            self.assertEqual(resp.status_code, 302)
        self.assertTrue(Photo.objects.filter(party=party).exists())
        # Coordinator completes the delivery: service + awards count
        # the phone-only family exactly like a user family.
        run = DeliveryRun.objects.get(shift=shift)
        auth(self.client, self.coord_a1)
        resp = self.client.patch(
            f"/api/v1/delivery-runs/{run.id}/status/",
            {"status": "delivered", "meals_delivered": 50}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(ServiceRecord.objects.filter(
            family=family, kind=ServiceRecord.Kind.COOK_DELIVERY).exists())
        self.assertTrue(ServiceRecord.objects.filter(
            family=guest_family,
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN).exists())
        self.client.credentials()
        awards = self.client.get(
            f"/api/v1/awards/?program={self.prog_a.slug}").data["awards"]
        mine = [a for a in awards if a["family_id"] == str(family.id)]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["services_last_12m"], 1)
        self.assertEqual(mine[0]["tier"], "platinum")
        # Still zero account after the whole journey.
        member.refresh_from_db()
        self.assertIsNone(member.user)
        self.assertFalse(User.objects.filter(phone="+14255553099").exists())


class ClaimThenSelfServiceTests(SelfServiceFixture):
    def test_claim_join_history_profile_and_phone_change(self):
        family = self.upload_phone_only()
        ServiceRecord.objects.create(
            family=family, shelter=self.shelter_a1,
            service_date=self.today - timedelta(days=30), meals_served=50)
        shift = Shift.objects.create(shelter=self.shelter_a1,
                                     date=self.today + timedelta(days=14))
        assign_family(shift, family, "cook_delivery")
        party = CookingParty.objects.get(shift=shift)
        _, raw_link, _ = create_action_link(family, party=party)
        # Claim via program B's signup link: A record claimed, B
        # membership added to the SAME family. Signup shelter_slug
        # creates no shelter mapping.
        resp = self.login_via_api("+14255553099", program_slug="program-b",
                                  shelter_slug="b-one")
        self.assertTrue(resp.data["claimed_volunteer_record"])
        self.assertFalse(resp.data["claim_conflict"])
        self.assertEqual(resp.data["family_id"], str(family.id))
        self.assertEqual(resp.data["joined_program_slug"], "program-b")
        user = User.objects.get(phone="+14255553099")
        member = family.members.get()
        self.assertEqual(member.user, user)
        self.assertEqual(
            set(ProgramMembership.objects.filter(family=family, status="active")
                .values_list("program__slug", flat=True)),
            {"program-a", "program-b"})
        self.assertFalse(ShelterVolunteer.objects.filter(
            shelter=self.shelter_b1, family=family).exists())
        # Own history across programs (A history preserved, B joined).
        history = self.client.get("/api/v1/me/history/").data
        self.assertEqual(history["family_id"], str(family.id))
        by_slug = {e["program"]["slug"]: e for e in history["programs"]}
        self.assertEqual(set(by_slug), {"program-a", "program-b"})
        self.assertEqual(by_slug["program-a"]["counts"]["service_records"], 1)
        self.assertEqual(by_slug["program-a"]["counts"]["upcoming"], 1)
        self.assertEqual(
            by_slug["program-a"]["award"]["services_last_12m"], 1)
        self.assertEqual(by_slug["program-b"]["membership_status"], "active")
        self.assertEqual(history["totals"]["service_records"], 1)
        filtered = self.client.get(
            "/api/v1/me/history/?program=program-b").data
        self.assertEqual([e["program"]["slug"] for e in filtered["programs"]],
                         ["program-b"])
        # Join another shelter in A by self-service.
        resp = self.client.post(f"/api/v1/shelters/{self.shelter_a2.id}/join/",
                                {}, format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        self.assertTrue(ShelterVolunteer.objects.filter(
            shelter=self.shelter_a2, family=family, is_active=True).exists())
        # Family profile + privacy opt-outs (FB/IG/DOB not collected).
        # Legacy city/area/contact_email from old clients are
        # ignored on PATCH, never stored or echoed back.
        resp = self.client.patch("/api/v1/families/me/", {
            "name": "Phone Only Family", "city": "Bothell",
            "area": "Bothell",
            "contact_email": "family@example.org"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["name"], "Phone Only Family")
        for removed in ("city", "area", "contact_email"):
            self.assertNotIn(removed, resp.data)
        resp = self.client.patch(
            f"/api/v1/families/me/members/{member.id}/", {
                "facebook_id": "fb.phoneonly", "instagram_id": "@phoneonly",
                "consents": {"hide_phone": True, "no_tagging": True,
                             "photo": True, "birthday": True}},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn("facebook_id", resp.data)
        self.assertNotIn("instagram_id", resp.data)
        granted = {c["kind"] for c in resp.data["consents"] if c["granted"]}
        self.assertEqual(granted, {"hide_phone", "no_tagging"})
        resp = self.client.post(
            f"/api/v1/families/me/members/{member.id}/consents/",
            {"hide_phone": False, "birthday": True, "photo": False},
            format="json")
        self.assertEqual(resp.status_code, 200)
        granted = {c["kind"] for c in resp.data if c["granted"]}
        self.assertEqual(granted, {"no_tagging"})
        # Direct member phone edit is refused: verified flow only.
        resp = self.client.patch(
            f"/api/v1/families/me/members/{member.id}/",
            {"phone": "+14255553098"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "use_phone_change")
        # Phone change: OTP to the new number, wrong code first.
        resp = self.client.post("/api/v1/me/phone-change/request/",
                                {"new_phone": "425-555-3098"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["new_phone"], "+14255553098")
        code = latest_code("+14255553098")
        wrong = "000000" if code != "000000" else "111111"
        resp = self.client.post("/api/v1/me/phone-change/verify/",
                                {"code": wrong}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "incorrect_code")
        user.refresh_from_db()
        self.assertEqual(user.phone, "+14255553099")  # nothing switched
        resp = self.client.post("/api/v1/me/phone-change/verify/",
                                {"code": code}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["phone"], "+14255553098")
        self.assertGreaterEqual(resp.data["revoked_action_links"], 1)
        user.refresh_from_db()
        member.refresh_from_db()
        self.assertEqual(user.phone, "+14255553098")
        self.assertEqual(member.phone, "+14255553098")
        self.assertTrue(member.phone_verified)
        # Old action link revoked; assignment/party/history intact.
        self.assertTrue(VolunteerActionToken.objects.filter(
            family=family, revoked_at__isnull=False).exists())
        self.client.credentials()
        self.assertEqual(self.client.get(f"/party/{raw_link}/").status_code,
                         404)
        self.assertTrue(ShiftOffer.objects.filter(
            shift=shift, family=family, status="accepted").exists())
        party.refresh_from_db()
        self.assertEqual(party.host_family, family)
        log = PhoneChangeLog.objects.get(user=user)
        self.assertEqual((log.old_phone, log.new_phone),
                         ("+14255553099", "+14255553098"))
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255553098", template="account_update").exists())
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255553099", template="account_update").exists())
        # Login with the new number: same account, same family/history.
        backdate_otp()
        resp = self.login_via_api("+14255553098")
        self.assertFalse(resp.data["is_new_user"])
        self.assertEqual(resp.data["user"]["id"], str(user.id))
        self.assertEqual(resp.data["family_id"], str(family.id))
        history = self.client.get("/api/v1/me/history/").data
        self.assertEqual(history["totals"]["service_records"], 1)
        self.assertEqual(history["totals"]["upcoming"], 1)
        # Old number no longer signs in to this account: at most a
        # fresh empty account/family with no history.
        backdate_otp()
        resp = self.login_via_api("+14255553099")
        self.assertNotEqual(resp.data["user"]["id"], str(user.id))
        # Fresh one-person family, never the old family's history.
        self.assertNotEqual(resp.data["family_id"], str(family.id))
        self.assertFalse(resp.data["claimed_volunteer_record"])

    def test_claimed_family_post_families_with_program_slug_joins(self):
        family = self.upload_phone_only()
        self.login_via_api("+14255553099")
        resp = self.client.post("/api/v1/families/",
                                {"name": "Duplicate?", "program_slug": "program-b"},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["id"], str(family.id))
        self.assertEqual(resp.data["joined_program_slug"], "program-b")
        self.assertEqual(Family.objects.filter(
            members__phone="+14255553099").distinct().count(), 1)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.prog_b, family=family, status="active").exists())

    def test_history_empty_for_supervisor_only_user(self):
        auth(self.client, self.sup_a)
        resp = self.client.get("/api/v1/me/history/")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.data["family_id"])
        self.assertEqual(resp.data["programs"], [])
        self.assertEqual(resp.data["totals"]["service_records"], 0)


class ClaimConflictTests(SelfServiceFixture):
    def test_already_claimed_by_different_user_no_merge_supervisor_sees(self):
        other_user = make_user("+14255553101", "Original Owner")
        family, member = make_family("Claimed Family", phone="+14255553199",
                                     user=other_user)
        join_program(family, self.prog_a)
        resp = self.login_via_api("+14255553199")
        self.assertFalse(resp.data["claimed_volunteer_record"])
        self.assertTrue(resp.data["claim_conflict"])
        # Own one-person family, never the claimed family's history.
        self.assertNotEqual(resp.data["family_id"], str(family.id))
        member.refresh_from_db()
        self.assertEqual(member.user, other_user)  # never merged
        conflict = VolunteerClaimConflict.objects.get()
        self.assertEqual(conflict.kind, "already_claimed")
        self.assertEqual(conflict.status, "open")
        self.assertEqual({p.slug for p in conflict.programs.all()},
                         {"program-a"})
        # Repeat sign-in does not spam a second open conflict.
        backdate_otp()
        self.login_via_api("+14255553199")
        self.assertEqual(VolunteerClaimConflict.objects.count(), 1)
        # Supervisor of A sees it; supervisor of B does not; a plain
        # volunteer gets 404 (manage scope).
        auth(self.client, self.sup_a)
        rows = self.client.get(
            "/api/v1/programs/program-a/claim-conflicts/").data
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["families"][0]["family_name"],
                         "Claimed Family")
        self.assertTrue(rows[0]["families"][0]["has_login"])
        auth(self.client, self.sup_b)
        self.assertEqual(self.client.get(
            "/api/v1/programs/program-b/claim-conflicts/").data, [])
        vol = make_user("+14255553102", "Vol")
        vol_family, _ = make_family("Vol Family", phone="+14255553102",
                                    user=vol)
        join_program(vol_family, self.prog_a)
        auth(self.client, vol)
        self.assertEqual(self.client.get(
            "/api/v1/programs/program-a/claim-conflicts/").status_code, 404)
        # Supervisor resolves the flag; open list empties.
        auth(self.client, self.sup_a)
        resp = self.client.post(
            f"/api/v1/programs/program-a/claim-conflicts/{conflict.id}/resolve/",
            {"status": "resolved", "note": "Corrected record phone."},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "resolved")
        self.assertEqual(self.client.get(
            "/api/v1/programs/program-a/claim-conflicts/").data, [])
        self.assertEqual(len(self.client.get(
            "/api/v1/programs/program-a/claim-conflicts/?status=all").data), 1)

    def test_ambiguous_multiple_records_impossible_one_number_one_family(self):
        # DB constraint: same phone cannot exist in two families.
        from django.db import IntegrityError, transaction
        make_family("Ambiguous A", phone="+14255553299")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_family("Ambiguous B", phone="+14255553299")

    def test_user_already_in_another_family_no_merge(self):
        user = make_user("+14255553399", "Has Family")
        own_family, _ = make_family("Own Family", phone="+14255553398",
                                    user=user)
        join_program(own_family, self.prog_a)
        other_family, other_member = make_family(
            "Other Record", phone="+14255553399")
        join_program(other_family, self.prog_a)
        resp = self.login_via_api("+14255553399")
        self.assertTrue(resp.data["claim_conflict"])
        self.assertEqual(resp.data["family_id"], str(own_family.id))
        other_member.refresh_from_db()
        self.assertIsNone(other_member.user)
        self.assertEqual(VolunteerClaimConflict.objects.get().kind,
                         "already_has_family")


class PhoneChangeGuardTests(SelfServiceFixture):
    def setUp(self):
        super().setUp()
        self.user = make_user("+14255553401", "Changer")
        self.family, self.member = make_family(
            "Changer Family", phone="+14255553401", user=self.user)
        join_program(self.family, self.prog_a)
        auth(self.client, self.user)

    def request_change(self, new_phone):
        return self.client.post("/api/v1/me/phone-change/request/",
                                {"new_phone": new_phone}, format="json")

    def test_new_phone_taken_by_user_or_volunteer_409(self):
        make_user("+14255553402", "Taken User")
        resp = self.request_change("+14255553402")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "phone_taken_by_user")
        unclaimed, _ = make_family("Unclaimed", phone="+14255553403")
        join_program(unclaimed, self.prog_a)
        resp = self.request_change("+14255553403")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "phone_taken_by_volunteer")
        claimed_user = make_user("+14255553404", "Claimed Owner")
        claimed, _ = make_family("Claimed", phone="+14255553405",
                                 user=claimed_user)
        join_program(claimed, self.prog_a)
        resp = self.request_change("+14255553405")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "phone_taken_by_volunteer")
        resp = self.request_change("+14255553401")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "same_phone")
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, "+14255553401")

    def test_expired_and_attempt_limited_codes(self):
        resp = self.request_change("+14255553410")
        self.assertEqual(resp.status_code, 200)
        code = latest_code("+14255553410")
        OTPChallenge.objects.filter(purpose="phone_change").update(
            expires_at=timezone.now() - timedelta(minutes=1))
        resp = self.client.post("/api/v1/me/phone-change/verify/",
                                {"code": code}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "code_expired")
        # Fresh code, burn all attempts with wrong codes.
        backdate_otp()
        resp = self.request_change("+14255553411")
        self.assertEqual(resp.status_code, 200, resp.data)
        code = latest_code("+14255553411")
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            resp = self.client.post("/api/v1/me/phone-change/verify/",
                                    {"code": wrong}, format="json")
            self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/v1/me/phone-change/verify/",
                                {"code": code}, format="json")
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["code"], "too_many_attempts")
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, "+14255553401")

    def test_number_taken_between_request_and_verify_409(self):
        resp = self.request_change("+14255553420")
        self.assertEqual(resp.status_code, 200)
        code = latest_code("+14255553420")
        make_user("+14255553420", "Sniped")
        resp = self.client.post("/api/v1/me/phone-change/verify/",
                                {"code": code}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "phone_taken_by_user")
        challenge = OTPChallenge.objects.get(purpose="phone_change")
        self.assertIsNone(challenge.consumed_at)  # code not burned
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, "+14255553401")

    def test_member_phone_clash_guards(self):
        # Adding an existing number merges into one family, but
        # never silently: first 409 needs_merge_confirm, then the
        # confirmed retry links the supervisor login here.
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Spouse", "relationship": "spouse",
            "phone": "+14255553001"}, format="json")  # supervisor's login
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "needs_merge_confirm")
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Spouse", "relationship": "spouse",
            "phone": "+14255553001", "confirm_merge": True},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["merged"])
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Spouse", "relationship": "spouse",
            "phone": "+14255553430"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        spouse_id = resp.data["id"]
        other, _ = make_family("Other Volunteers", phone="+14255553431")
        join_program(other, self.prog_a)
        resp = self.client.patch(
            f"/api/v1/families/me/members/{spouse_id}/",
            {"phone": "+14255553431"}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "phone_taken_by_volunteer")
        # FamilyMember import kept for fixture clarity.
        self.assertTrue(FamilyMember.objects.filter(pk=spouse_id).exists())
