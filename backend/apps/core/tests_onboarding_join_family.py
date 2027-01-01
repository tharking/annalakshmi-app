"""Onboarding join-family backend (Kamal, Dec 27 2026).

OTP -> first/last name -> link-context confirmation -> program
pick/auto -> family suggestions/search/create/skip; family invite
direct add; join-request approval merge + 14-day expiry; invite
1-year single-use; privacy (family name + adult first names/avatar
only); one family per user; established-family merge blocked.
Fictional people/555 numbers only.
"""
import json
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.communications.models import NotificationLog
from apps.families.models import (
    Family,
    FamilyInvite,
    FamilyJoinRequest,
    FamilyMember,
)
from apps.programs.models import (
    Program,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import Shelter
from apps.shifts import invite_links
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer

from .tests import (
    AnnalakshmiAPITestCase,
    join_program,
    make_family,
    make_user,
)
from .tests_roles import auth


class OnboardingBase(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", meals_needed=50)

    def otp_login(self, phone):
        with override_settings(DEBUG=True):
            resp = self.client.post(
                "/api/v1/auth/otp/request/", {"phone": phone},
                format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
            resp = self.client.post(
                "/api/v1/auth/otp/verify/",
                {"phone": phone, "code": resp.data["dev_code"]},
                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {resp.data['token']}")
        return resp.data

    def state(self):
        resp = self.client.get("/api/v1/onboarding/state/")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def submit_name(self, first="Priya", last="Sharma"):
        resp = self.client.post(
            "/api/v1/onboarding/name/",
            {"first_name": first, "last_name": last}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def make_existing_family(self, name="Sharma family",
                             approver_phone="+14255550101",
                             approver_name="Ananya Sharma",
                             extra_members=()):
        approver = make_user(approver_phone, approver_name)
        family = Family.objects.create(
            name=name, home_address="9 Private Lane")
        FamilyMember.objects.create(
            family=family, user=approver, name=approver_name,
            relationship="self", phone=approver_phone,
            phone_verified=True, is_primary=True)
        for member_name, phone, minor in extra_members:
            FamilyMember.objects.create(
                family=family, name=member_name,
                relationship="child" if minor else "spouse",
                phone=phone, is_minor_override=True if minor else None)
        join_program(family, self.program)
        return approver, family


class NewUserFlowTests(OnboardingBase):
    def test_name_program_auto_skip_then_create_family(self):
        self.otp_login("+14255550201")
        data = self.state()
        self.assertTrue(data["needs_name"])
        self.assertTrue(data["needs_program"])
        self.assertTrue(data["needs_family_setup"])
        self.assertTrue(data["blocking"])
        self.assertTrue(data["reprompt_on_launch"])
        self.assertEqual(data["next_step"], "name")
        # Single program, no context: auto-assign available.
        self.assertTrue(data["program_auto_assign"]["available"])

        data = self.submit_name()
        self.assertFalse(data["needs_name"])
        self.assertEqual(data["next_step"], "program")

        resp = self.client.post("/api/v1/onboarding/program/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["auto_assigned"])
        self.assertEqual(resp.data["joined_program"]["slug"],
                         self.program.slug)
        self.assertFalse(resp.data["needs_program"])
        self.assertEqual(resp.data["next_step"], "family")

        # Skip family: default one-member family, resumable.
        resp = self.client.post("/api/v1/onboarding/family/skip/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["needs_family_setup"])
        self.assertTrue(resp.data["family_skipped"])
        self.assertIn("family", resp.data["resumable_steps"])
        self.assertTrue(resp.data["home_alert"])
        self.assertTrue(resp.data["reprompt_on_launch"])
        self.assertFalse(resp.data["blocking"])
        self.assertEqual(resp.data["family"]["name"], "Sharma family")
        # Persists across launches (fresh read).
        self.assertTrue(self.state()["family_skipped"])

        # Resume: create the family group with members.
        resp = self.client.post("/api/v1/onboarding/family/", {
            "last_name": "Sharma",
            "members": [
                {"name": "Rohan Sharma", "phone": "+14255550202",
                 "relationship": "spouse"},
                {"name": "Kabir Sharma", "phone": "+14255550203",
                 "is_minor": True},
            ]}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["members_added"], 2)
        self.assertTrue(resp.data["is_complete"])
        self.assertFalse(resp.data["reprompt_on_launch"])
        family = Family.objects.get(pk=resp.data["family"]["id"])
        kid = family.members.get(name="Kabir Sharma")
        self.assertEqual(kid.phone, "")  # minors never carry a phone
        self.assertTrue(kid.is_minor)
        # Added adult got the family_invite WhatsApp (console log).
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255550202").exists())

    def test_multiple_programs_require_pick_no_skip(self):
        other = Program.objects.create(
            name="Other Program", slug="other-program")
        self.otp_login("+14255550211")
        self.submit_name("Meera", "Iyer")
        resp = self.client.post("/api/v1/onboarding/program/", {},
                                format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "program_required")
        self.assertEqual(len(resp.data["available_programs"]), 2)
        # No program skip (Kamal, Dec 27 2026): must join one.
        resp = self.client.post("/api/v1/onboarding/program/skip/", {},
                                format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "program_required")
        self.assertTrue(self.state()["blocking"])
        resp = self.client.post(
            "/api/v1/onboarding/program/",
            {"program_slug": other.slug}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["auto_assigned"])
        self.assertFalse(resp.data["needs_program"])
        self.assertFalse(resp.data["program_skipped"])

    def test_program_link_context_confirmation_before_joining(self):
        self.otp_login("+14255550221")
        self.submit_name("Dev", "Patel")
        resp = self.client.post("/api/v1/onboarding/context/", {
            "program_slug": self.program.slug,
            "source": "social_link"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        card = resp.data["confirmation"]
        self.assertTrue(card["required"])
        self.assertEqual(card["source"], "social_link")
        self.assertEqual(card["program"]["slug"], self.program.slug)
        self.assertFalse(card["program"]["joined"])
        self.assertTrue(resp.data["needs_program"])  # not joined yet
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["needs_program"])
        self.assertIsNone(resp.data["confirmation"])
        self.assertEqual(
            resp.data["confirmation_result"]["joined_program"]["slug"],
            self.program.slug)


class SuggestionsAndJoinTests(OnboardingBase):
    def setUp(self):
        super().setUp()
        self.approver, self.target = self.make_existing_family(
            extra_members=[("Rohan Sharma", "+14255550102", False),
                           ("Kabir Sharma", "", True)])

    def test_suggestions_and_search_privacy(self):
        self.otp_login("+14255550231")
        data = self.submit_name()
        suggestions = data["same_last_name_suggestions"]
        self.assertEqual([s["id"] for s in suggestions],
                         [str(self.target.id)])
        blob = json.dumps(suggestions)
        for leaked in ("+14255550101", "+14255550102", "5550101",
                       "Private Lane", "Kabir"):
            self.assertNotIn(leaked, blob)
        self.assertEqual(suggestions[0]["adult_first_names"],
                         ["Ananya", "Rohan"])
        self.assertIn("avatar_url", suggestions[0]["adult_members"][0])
        resp = self.client.get("/api/v1/onboarding/family-search/",
                               {"q": "Sharma"})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn("Kabir", json.dumps(resp.data))

    def test_suggestions_wait_for_name_confirmation_and_refresh(self):
        # Imported name is unconfirmed: no suggestions from it yet,
        # so the wrong family is never surfaced (#215).
        user = make_user("+14255550235", "Priya Sharma")
        auth(self.client, user)
        data = self.state()
        self.assertTrue(data["needs_name"])
        self.assertEqual(data["same_last_name_suggestions"], [])
        resp = self.client.get(
            "/api/v1/onboarding/family-suggestions/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["results"], [])
        # Correcting to a no-match last name clears suggestions.
        data = self.submit_name("Priya", "Verma")
        self.assertFalse(data["needs_name"])
        self.assertEqual(data["same_last_name_suggestions"], [])
        # Correcting to a matching last name refreshes them.
        data = self.submit_name("Priya", "Sharma")
        self.assertEqual(
            [s["id"] for s in data["same_last_name_suggestions"]],
            [str(self.target.id)])

    def test_join_request_approval_merges_and_connects_name_record(self):
        # Parent added Priya by name, no number.
        waiting = FamilyMember.objects.create(
            family=self.target, name="Priya Sharma",
            relationship="child")
        ServiceRecord.objects.create(
            family=self.target, shelter=self.shelter,
            service_date=timezone.localdate() - timedelta(days=30),
            meals_served=50)
        login = self.otp_login("+14255550241")
        self.submit_name()
        self.client.post("/api/v1/onboarding/program/", {}, format="json")
        own_family_id = login["family_id"]
        ServiceRecord.objects.create(
            family_id=own_family_id, shelter=self.shelter,
            service_date=timezone.localdate() - timedelta(days=5),
            meals_served=20)
        resp = self.client.post("/api/v1/families/join-requests/",
                                {"family_id": str(self.target.id)},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertIsNotNone(resp.data["expires_at"])
        request_id = resp.data["id"]
        data = self.state()
        self.assertEqual(data["next_step"], "family_join_pending")
        self.assertIsNotNone(data["pending_join_request"])
        # Existing adults notified on WhatsApp (family_join_request).
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255550101").exists())
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255550102").exists())

        auth(self.client, self.approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["merged"])
        # History preserved in the surviving family; default gone.
        self.assertFalse(Family.objects.filter(
            pk=own_family_id).exists())
        self.assertEqual(self.target.service_records.count(), 2)
        # Name-no-number record connected, not duplicated.
        priyas = self.target.members.filter(name="Priya Sharma")
        self.assertEqual(priyas.count(), 1)
        self.assertEqual(priyas.first().pk, waiting.pk)
        self.assertEqual(priyas.first().phone, "+14255550241")
        self.assertIsNotNone(priyas.first().user_id)
        # One number, one family.
        self.assertEqual(FamilyMember.objects.filter(
            phone="+14255550241").count(), 1)

    def test_join_request_expires_after_14_days(self):
        self.otp_login("+14255550251")
        self.submit_name()
        resp = self.client.post("/api/v1/families/join-requests/",
                                {"family_id": str(self.target.id)},
                                format="json")
        request_id = resp.data["id"]
        FamilyJoinRequest.objects.filter(pk=request_id).update(
            expires_at=timezone.now() - timedelta(days=1))
        auth(self.client, self.approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 410, resp.data)
        self.assertEqual(resp.data["code"], "request_expired")
        self.assertEqual(FamilyJoinRequest.objects.get(
            pk=request_id).status, "expired")
        # Requester can ask again.
        from apps.accounts.models import User
        auth(self.client, User.objects.get(phone="+14255550251"))
        data = self.state()
        self.assertIsNone(data["pending_join_request"])
        self.assertTrue(data["needs_family_setup"])
        resp = self.client.post("/api/v1/families/join-requests/",
                                {"family_id": str(self.target.id)},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)

    def test_create_family_member_number_elsewhere_prompts_join(self):
        self.otp_login("+14255550261")
        self.submit_name("Asha", "Verma")
        resp = self.client.post("/api/v1/onboarding/family/", {
            "last_name": "Verma",
            "members": [{"name": "Ananya Sharma",
                         "phone": "+14255550101"}]}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "prompt_join_existing")
        self.assertEqual(resp.data["existing_family"]["id"],
                         str(self.target.id))
        blob = json.dumps(resp.data)
        self.assertNotIn("Private Lane", blob)
        self.assertNotIn("Kabir", blob)
        # No partial write: still needs family setup, no Verma member.
        self.assertTrue(self.state()["needs_family_setup"])
        self.assertFalse(FamilyMember.objects.filter(
            name="Ananya Sharma").exclude(family=self.target).exists())


class InviteTests(OnboardingBase):
    def setUp(self):
        super().setUp()
        self.approver, self.target = self.make_existing_family(
            extra_members=[("Kabir Sharma", "", True)])

    def create_family_invite(self, **body):
        auth(self.client, self.approver)
        resp = self.client.post("/api/v1/families/me/invites/", body,
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp.data

    def test_family_invite_direct_add_single_use_phone_bound(self):
        invite = self.create_family_invite(
            invited_name="Priya Sharma",
            invited_phone="+14255550271")
        self.assertIn("/invite/family/", invite["url"])
        # Public landing is privacy-safe.
        self.client.credentials()
        resp = self.client.get(
            f"/api/v1/onboarding/invites/{invite['token']}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        blob = json.dumps(resp.data)
        for leaked in ("+14255550101", "+14255550271", "Private Lane",
                       "Kabir"):
            self.assertNotIn(leaked, blob)
        self.assertEqual(resp.data["family"]["name"], "Sharma family")

        # Forwarded invite: wrong number ignores it entirely,
        # onboards as a fresh download, invite stays live.
        self.otp_login("+14255550272")
        self.submit_name("Other", "Person")
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": invite["token"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["invite_ignored"])
        self.assertIsNone(resp.data["confirmation"])
        self.assertEqual(FamilyInvite.objects.get(
            pk=invite["id"]).status, "active")
        row = FamilyInvite.objects.get(pk=invite["id"])
        self.assertEqual(row.invited_phone, "")  # hash only
        self.assertTrue(row.invited_phone_hash)

        # Invited number: confirmation card, then direct add.
        self.otp_login("+14255550271")
        self.submit_name()
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": invite["token"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        card = resp.data["confirmation"]
        self.assertEqual(card["source"], "family_invite")
        self.assertEqual(card["family"]["name"], "Sharma family")
        self.assertEqual(card["program"]["slug"], self.program.slug)
        self.assertNotIn("Kabir", json.dumps(card))
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["is_complete"], resp.data)
        self.assertEqual(resp.data["family_mode"], "family_invite")
        self.assertEqual(resp.data["family"]["id"], str(self.target.id))
        self.assertTrue(self.target.members.filter(
            phone="+14255550271").exists())
        self.assertEqual(FamilyInvite.objects.get(
            pk=invite["id"]).status, "redeemed")
        # Single-use: a second person gets 410.
        self.otp_login("+14255550273")
        self.submit_name("Second", "Person")
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": invite["token"]}, format="json")
        self.assertEqual(resp.status_code, 410, resp.data)

    def test_family_invite_expires_in_1_year(self):
        invite = self.create_family_invite()
        row = FamilyInvite.objects.get(pk=invite["id"])
        self.assertGreaterEqual(
            (row.expires_at - timezone.now()).days, 364)
        self.assertLessEqual(
            (row.expires_at - timezone.now()).days, 365)
        FamilyInvite.objects.filter(pk=row.pk).update(
            expires_at=timezone.now() - timedelta(hours=1))
        self.client.credentials()
        resp = self.client.get(
            f"/api/v1/onboarding/invites/{invite['token']}/")
        self.assertEqual(resp.data["status"], "expired")
        self.otp_login("+14255550281")
        self.submit_name()
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": invite["token"]}, format="json")
        self.assertEqual(resp.status_code, 410, resp.data)
        self.assertEqual(resp.data["code"], "invite_expired")

    def test_organizer_invite_joins_program_then_family_setup(self):
        organizer = make_user("+14255550291", "Organizer One")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        auth(self.client, organizer)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/onboarding-invites/",
            {"invited_name": "New Volunteer",
             "invited_phone": "+14255550292"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        token = resp.data["token"]
        self.otp_login("+14255550292")
        self.submit_name("New", "Volunteer")
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": token}, format="json")
        self.assertEqual(resp.data["confirmation"]["source"],
                         "organizer_invite")
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["needs_program"])
        self.assertTrue(resp.data["needs_family_setup"])

    def test_signup_invite_context_confirmation_and_redeem(self):
        host_user, host_family = self.approver, self.target
        shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=10),
            meals_needed=50)
        invite_links.services.assign_family(
            shift, host_family, ShiftOffer.Role.COOK)
        link, raw = invite_links.create_invite_link(
            shift, created_by=host_user, role_intent="any")
        self.otp_login("+14255550301")
        self.submit_name("Dev", "Patel")
        resp = self.client.post("/api/v1/onboarding/context/", {
            "signup_invite_token": raw}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        card = resp.data["confirmation"]
        self.assertEqual(card["source"], "signup_invite")
        self.assertEqual(card["signup"]["host_family_name"],
                         "Sharma family")
        self.assertEqual(card["signup"]["shelters"][0]["name"],
                         "Porchlight")
        self.assertIn("contributor", card["signup"]["open_roles"])
        resp = self.client.post("/api/v1/onboarding/confirm/",
                                {"role": "contributor"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["needs_program"])
        result = resp.data["confirmation_result"]["signup"]
        self.assertEqual(result["role"], "contributor")
        self.assertTrue(ShiftOffer.objects.filter(
            shift=shift, status=ShiftOffer.Status.ACCEPTED,
            role=ShiftOffer.Role.CONTRIBUTOR).exists())


class ExistingNumberAndEstablishedTests(OnboardingBase):
    def test_existing_number_signs_straight_into_family(self):
        _approver, target = self.make_existing_family(
            extra_members=[("Rohan Sharma", "+14255550102", False),
                           ("Kabir Sharma", "", True)])
        # Rohan's number is on the record, no login yet.
        login = self.otp_login("+14255550102")
        self.assertTrue(login["claimed_volunteer_record"])
        self.assertEqual(login["family_id"], str(target.id))
        # Already named by the family, but confirms it once (#215).
        self.assertTrue(self.state()["needs_name"])
        self.submit_name("Rohan", "Sharma")
        data = self.state()
        self.assertFalse(data["needs_name"])
        self.assertFalse(data["needs_family_setup"])
        self.assertFalse(data["needs_program"])
        self.assertTrue(data["is_complete"], data)
        first_names = [m["first_name"]
                       for m in data["family"]["members"]]
        self.assertEqual(first_names, ["Ananya", "Rohan", "Kabir"])
        you = [m for m in data["family"]["members"] if m["is_you"]]
        self.assertEqual(you[0]["first_name"], "Rohan")

    def test_add_member_from_established_family_blocked(self):
        _approver, target = self.make_existing_family(
            extra_members=[("Rohan Sharma", "+14255550102", False)])
        self.otp_login("+14255550311")
        self.submit_name("Asha", "Verma")
        self.client.post("/api/v1/onboarding/family/skip/", {},
                         format="json")
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Rohan Sharma", "phone": "+14255550102",
            "confirm_merge": True}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "prompt_join_existing")
        self.assertTrue(resp.data["established_family"])
        self.assertEqual(resp.data["existing_family"]["id"],
                         str(target.id))
        # Nothing merged: Rohan still only in the target family.
        self.assertEqual(FamilyMember.objects.filter(
            phone="+14255550102").count(), 1)
        self.assertTrue(Family.objects.filter(pk=target.id).exists())

    def test_family_invite_into_established_own_family_blocked(self):
        approver, _target = self.make_existing_family()
        auth(self.client, approver)
        resp = self.client.post("/api/v1/families/me/invites/", {},
                                format="json")
        token = resp.data["token"]
        # A person already in another established family.
        other_user, _other = self.make_existing_family(
            name="Iyer family", approver_phone="+14255550321",
            approver_name="Meera Iyer",
            extra_members=[("Arun Iyer", "+14255550322", False)])
        auth(self.client, other_user)
        self.submit_name("Meera", "Iyer")
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": token}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "established_family")
        # Token not consumed by the blocked attempt.
        self.assertEqual(FamilyInvite.objects.get(
            token_hash__isnull=False).status, "active")


class Phase2RulesTests(OnboardingBase):
    """Kamal, Dec 27 2026 phase 2: invite-only program setting,
    minor mark on approval, blocked join, merge dedupe,
    case/format-insensitive matching."""

    def test_invite_only_program_blocks_self_join_invite_works(self):
        self.program.requires_organizer_invite = True
        self.program.save(update_fields=["requires_organizer_invite"])
        self.otp_login("+14255550401")
        self.submit_name("Priya", "Sharma")
        data = self.state()
        self.assertFalse(data["program_auto_assign"]["available"])
        self.assertTrue(
            data["available_programs"][0]["requires_organizer_invite"])
        resp = self.client.post("/api/v1/onboarding/program/", {},
                                format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"],
                         "organizer_invite_required")
        # Organizer invite still joins.
        organizer = make_user("+14255550402", "Organizer One")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        auth(self.client, organizer)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/onboarding-invites/",
            {"invited_phone": "(425) 555-0401"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        token = resp.data["token"]
        from django.contrib.auth import get_user_model
        auth(self.client, get_user_model().objects.get(
            phone="+14255550401"))
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": token}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["needs_program"])

    def test_blocked_number_cannot_join_program(self):
        self.program.blocked_phone_numbers = ["+14255550411"]
        self.program.save(update_fields=["blocked_phone_numbers"])
        self.otp_login("4255550411")
        self.submit_name("Blocked", "Person")
        resp = self.client.post("/api/v1/onboarding/program/", {},
                                format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")

    def test_organizer_adds_volunteers_to_invite_only_program(self):
        from apps.programs.models import ProgramMembership

        self.program.requires_organizer_invite = True
        self.program.blocked_phone_numbers = ["+14255550412"]
        self.program.save(update_fields=[
            "requires_organizer_invite", "blocked_phone_numbers"])
        organizer = make_user("+14255550402", "Organizer One")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        auth(self.client, organizer)
        url = f"/api/v1/programs/{self.program.slug}/members/"

        # A brand new number, then a family that is not in yet.
        resp = self.client.post(url, {
            "name": "Tara Example", "phone": "(425) 555-0413"},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        make_family("Existing", phone="+14255550414")
        resp = self.client.post(url, {"phone": "+14255550414"},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(ProgramMembership.objects.filter(
            program=self.program, joined_via="supervisor",
            status="active").count(), 2)

        # A blocked number is refused and leaves nothing behind.
        families = Family.objects.count()
        resp = self.client.post(url, {
            "name": "Blocked Example", "phone": "+14255550412"},
            format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")
        self.assertEqual(Family.objects.count(), families)

        # Joining on your own still needs an invite.
        joiner = make_user("+14255550415", "Joiner")
        make_family("Joiner", phone=joiner.phone, user=joiner)
        auth(self.client, joiner)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/join/", {},
            format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "organizer_invite_required")

    def test_approver_marks_minor_on_join_approval(self):
        approver, target = self.make_existing_family()
        self.otp_login("+14255550421")
        self.submit_name("Kabir", "Sharma")
        self.client.post("/api/v1/onboarding/program/", {},
                         format="json")
        resp = self.client.post("/api/v1/families/join-requests/", {
            "family_id": str(target.id)}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        request_id = resp.data["id"]
        auth(self.client, approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/approve/",
            {"mark_minor": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["marked_minor"])
        member = target.members.get(name="Kabir Sharma")
        self.assertTrue(member.is_minor)
        self.assertEqual(member.phone, "")
        self.assertEqual(member.relationship, "child")

    def test_merge_dedupes_name_only_member_and_membership(self):
        from apps.families.merge import merge_families
        from apps.programs.models import ProgramMembership

        _approver, target = self.make_existing_family(
            extra_members=[("kabir sharma", "", True)])
        kid_family = Family.objects.create(name="Kabir family")
        FamilyMember.objects.create(
            family=kid_family, name="Kabir Sharma",
            relationship="child", is_minor_override=True)
        join_program(kid_family, self.program)
        counts = merge_families(target, kid_family)
        self.assertEqual(
            target.members.filter(name__iexact="kabir sharma").count(),
            1)
        self.assertEqual(ProgramMembership.objects.filter(
            program=self.program, family=target).count(), 1)
        self.assertGreaterEqual(counts["duplicate_rows_dropped"], 1)
        self.assertFalse(Family.objects.filter(
            pk=kid_family.pk).exists())

    def test_phone_and_name_format_insensitive(self):
        from apps.core.utils import normalize_phone, phone_hash

        self.assertEqual(normalize_phone("001 (425) 555-0101"),
                         "+14255550101")
        self.assertEqual(normalize_phone("425.555.0101"),
                         "+14255550101")
        self.assertEqual(phone_hash("+91 98110 12345"),
                         phone_hash("00919811012345"))
        self.make_existing_family()
        self.otp_login("+14255550431")
        data = self.submit_name("Priya", "SHARMA")
        self.assertEqual(
            len(data["same_last_name_suggestions"]), 1)


class NumberMatchInviteTests(OnboardingBase):
    """Phase 1: server matches number-bound invites after OTP.

    No token reaches the device (app downloaded separately / link
    lost): state fetch alone surfaces the confirmation card.
    """

    def setUp(self):
        super().setUp()
        self.approver, self.target = self.make_existing_family(
            extra_members=[("Kabir Sharma", "", True)])

    def create_invite(self, phone, name="Priya Sharma", organizer=False):
        if organizer:
            ProgramSupervisor.objects.create(
                program=self.program, user=self.approver)
            auth(self.client, self.approver)
            resp = self.client.post(
                f"/api/v1/programs/{self.program.slug}"
                "/onboarding-invites/",
                {"invited_name": name, "invited_phone": phone},
                format="json")
        else:
            auth(self.client, self.approver)
            resp = self.client.post(
                "/api/v1/families/me/invites/",
                {"invited_name": name, "invited_phone": phone},
                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp.data

    def test_family_invite_matches_by_number_no_token(self):
        invite = self.create_invite("(425) 555-0511")
        # Download-app path: OTP only, token never submitted.
        self.otp_login("+14255550511")
        data = self.state()
        # Name step first, prefilled from the invite, not completed.
        self.assertEqual(data["next_step"], "name")
        self.assertEqual(data["user"]["first_name"], "Priya")
        self.assertEqual(data["user"]["last_name"], "Sharma")
        card = data["confirmation"]
        self.assertEqual(card["matched_by"], "number")
        self.assertEqual(card["source"], "family_invite")
        self.assertEqual(card["family"]["name"], "Sharma family")
        self.assertEqual(card["program"]["slug"], self.program.slug)
        self.assertNotIn("Kabir", json.dumps(card))
        # Nothing joined before confirmation.
        self.assertFalse(self.target.members.filter(
            phone="+14255550511").exists())
        self.assertEqual(FamilyInvite.objects.get(
            pk=invite["id"]).status, "active")
        data = self.submit_name()
        self.assertEqual(data["next_step"], "confirm_context")
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["is_complete"], resp.data)
        self.assertEqual(resp.data["family"]["id"], str(self.target.id))
        self.assertEqual(FamilyInvite.objects.get(
            pk=invite["id"]).status, "redeemed")
        # No re-match after redeem.
        self.assertIsNone(self.state()["confirmation"])

    def test_other_number_never_matches(self):
        self.create_invite("+14255550521")
        self.otp_login("+14255550522")
        data = self.state()
        self.assertIsNone(data["confirmation"])
        data = self.submit_name("Other", "Person")
        self.assertIsNone(data["confirmation"])
        self.assertEqual(data["next_step"], "program")

    def test_organizer_invite_matches_by_number(self):
        self.create_invite("+14255550531", name="New Volunteer",
                           organizer=True)
        self.otp_login("+14255550531")
        data = self.submit_name("New", "Volunteer")
        self.assertEqual(data["next_step"], "confirm_context")
        self.assertEqual(data["confirmation"]["matched_by"], "number")
        self.assertEqual(data["confirmation"]["source"],
                         "organizer_invite")
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["needs_program"])
        self.assertTrue(resp.data["needs_family_setup"])

    def test_expired_and_revoked_never_match(self):
        invite = self.create_invite("+14255550541")
        FamilyInvite.objects.filter(pk=invite["id"]).update(
            expires_at=timezone.now() - timedelta(hours=1))
        self.otp_login("+14255550541")
        self.assertIsNone(self.state()["confirmation"])
        invite2 = self.create_invite("+14255550542")
        FamilyInvite.objects.filter(pk=invite2["id"]).update(
            revoked_at=timezone.now())
        self.otp_login("+14255550542")
        self.assertIsNone(self.state()["confirmation"])

    def test_family_invite_wins_over_organizer_invite(self):
        self.create_invite("+14255550551", organizer=True)
        self.create_invite("+14255550551")
        self.otp_login("+14255550551")
        data = self.submit_name()
        self.assertEqual(data["confirmation"]["source"], "family_invite")
        resp = self.client.post("/api/v1/onboarding/confirm/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        # Organizer invite for the now-joined program stays dormant.
        self.assertIsNone(self.state()["confirmation"])

    def test_invite_created_after_signup_surfaces_next_launch(self):
        self.otp_login("+14255550561")
        self.submit_name()
        self.assertIsNone(self.state()["confirmation"])
        token = self.client._credentials["HTTP_AUTHORIZATION"]
        self.create_invite("+14255550561")
        # Next launch = next state fetch with the same login.
        self.client.credentials(HTTP_AUTHORIZATION=token)
        data = self.state()
        self.assertEqual(data["next_step"], "confirm_context")
        self.assertEqual(data["confirmation"]["matched_by"], "number")

    def test_link_context_not_overwritten_by_number_match(self):
        self.create_invite("+14255550571")
        link_invite = self.create_invite("+14255550572",
                                         name="Link Person")
        self.otp_login("+14255550571")
        self.submit_name()
        resp = self.client.post("/api/v1/onboarding/context/", {
            "family_invite_token": link_invite["token"]}, format="json")
        # Bound to another number: forwarded, ignored; the user's
        # own number-matched invite then surfaces on next state.
        self.assertTrue(resp.data["invite_ignored"])
        data = self.state()
        self.assertEqual(data["confirmation"]["matched_by"], "number")
