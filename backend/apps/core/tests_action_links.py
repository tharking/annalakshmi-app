"""Phone-only volunteers + secure action links (Kamal, Dec 20 2026):
no login account required; WhatsApp link to invite card / photo
upload / join-request approval; hashed, expiring, revocable tokens;
later OTP signup with the same phone claims the record."""
import re
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.services import request_otp, verify_otp
from apps.communications.models import NotificationLog
from apps.families.models import Family, FamilyMember
from apps.programs.models import Program, ProgramMembership, ProgramSupervisor
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts.action_links import create_action_link
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    Photo,
    ServiceRecord,
    Shift,
    VolunteerActionToken,
)
from apps.shifts.services import assign_family, send_due_reminders

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import PNG_1PX, auth


class PhoneOnlyVolunteerTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = Program.objects.create(name="Program A", slug="program-a",
                                              brand_name="Annalakshmi A")
        self.shelter = Shelter.objects.create(program=self.program,
                                              name="A One", meals_needed=50)
        self.supervisor = make_user("+14255552001", "Supervisor")
        ProgramSupervisor.objects.create(program=self.program,
                                         user=self.supervisor)
        self.coordinator = make_user("+14255552002", "Coordinator")
        CoordinatorAssignment.objects.create(user=self.coordinator,
                                             shelter=self.shelter)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=6))

    def upload_phone_only(self):
        auth(self.client, self.supervisor)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/volunteers/import/confirm/",
            # Supervisor attests this existing volunteer agreed to
            # WhatsApp coordination (basis recorded; see optin.py).
            {"rows": [{"name": "Phone Only Parent", "phone": "4255552099",
                       "shelter": "A One"}],
             "attest_whatsapp_opt_in": True}, format="json")
        self.assertEqual(resp.status_code, 201)
        return Family.objects.get(name="Phone Only Parent")

    def test_supervisor_upload_creates_non_user_volunteer(self):
        family = self.upload_phone_only()
        member = family.members.get()
        self.assertIsNone(member.user)
        self.assertIsNone(family.created_by)
        self.assertFalse(User.objects.filter(phone="+14255552099").exists())
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family, status="active").exists())
        # Supervisor can also create one directly via members endpoint.
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/",
            {"phone": "4255552098", "name": "Direct Phone Only"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertIsNone(Family.objects.get(
            name="Direct Phone Only").members.get().user)

    def test_assigned_and_reminder_contains_action_link(self):
        family = self.upload_phone_only()
        assign_family(self.shift, family, "cook_delivery")
        log = NotificationLog.objects.filter(phone="+14255552099").latest(
            "created_at")
        match = re.search(r"/party/([A-Za-z0-9_\-]+)/", log.body)
        self.assertIsNotNone(match, log.body)
        raw = match.group(1)
        token = VolunteerActionToken.objects.get(family=family)
        self.assertNotEqual(token.token_hash, raw)  # hashed at rest
        self.assertNotIn(raw, token.token_hash)
        # Reminder also carries a (fresh) link.
        send_due_reminders(today=self.today)
        reminder = NotificationLog.objects.filter(
            phone="+14255552099", template__contains="reminder").latest(
            "created_at")
        self.assertIn("/party/", reminder.body)
        return family, raw

    def test_link_actions_without_auth(self):
        family, raw = self.test_assigned_and_reminder_contains_action_link()
        party = CookingParty.objects.get(shift=self.shift)
        party.address = "9 Host Home Ln"
        party.save()
        guest_user = make_user("+14255552011", "Guest")
        guest_family, _ = make_family("Guest Family", phone="+14255552011",
                                      user=guest_user)
        join_program(guest_family, self.program)
        join = JoinRequest.objects.create(party=party, family=guest_family,
                                          guest_count=2)
        self.client.credentials()  # no login at all
        resp = self.client.get(f"/party/{raw}/")
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("Invite Card", body)
        self.assertIn("A One", body)
        self.assertIn("9 Host Home Ln", body)  # host sees own address
        self.assertIn("Guest", body)  # requester first name only
        self.assertNotIn("+14255552011", body)
        resp = self.client.get(f"/party/{raw}/?download=1")
        self.assertIn("attachment", resp["Content-Disposition"])
        # Host approval via link was removed (410); the legacy
        # pending row is untouched until cleanup runs.
        resp = self.client.post(
            f"/party/{raw}/join-requests/{join.id}/accept/", {})
        self.assertEqual(resp.status_code, 410)
        join.refresh_from_db()
        self.assertEqual(join.status, "pending")
        # Upload a picture via link.
        with override_settings(MEDIA_ROOT="/tmp/annalakshmi-test-media"):
            resp = self.client.post(f"/party/{raw}/photos/", {
                "image": SimpleUploadedFile("cook.png", PNG_1PX,
                                            content_type="image/png"),
                "caption": "Cooking", "consent_confirmed": "true"})
            self.assertEqual(resp.status_code, 302)
        photo = Photo.objects.get(party=party)
        self.assertIsNone(photo.uploaded_by)
        self.assertTrue(photo.consent_confirmed)

    def test_expired_tampered_revoked_wrong_party_and_scope_fail(self):
        family, raw = self.test_assigned_and_reminder_contains_action_link()
        party = CookingParty.objects.get(shift=self.shift)
        self.client.credentials()
        # Tampered.
        self.assertEqual(self.client.get(f"/party/{raw}x/").status_code, 404)
        self.assertEqual(self.client.get("/party/not-a-token/").status_code, 404)
        # Wrong party join id.
        other_party = CookingParty.objects.create(
            host_family=family, program=self.program, title="Other",
            date=self.today + timedelta(days=7))
        guest_family, _ = make_family("Guest Two", phone="+14255552012")
        join_program(guest_family, self.program)
        join = JoinRequest.objects.create(party=other_party,
                                          family=guest_family)
        self.assertEqual(self.client.post(
            f"/party/{raw}/join-requests/{join.id}/accept/", {}
        ).status_code, 404)
        join.refresh_from_db()
        self.assertEqual(join.status, "pending")
        # Wrong scope: view-only token cannot upload or manage joins.
        _, view_raw, _ = create_action_link(
            family, party=party, actions=["view_invite"])
        self.assertEqual(self.client.get(f"/party/{view_raw}/").status_code, 200)
        self.assertEqual(self.client.post(f"/party/{view_raw}/photos/", {
            "consent_confirmed": "true"}).status_code, 404)
        # Expired.
        token = VolunteerActionToken.objects.filter(family=family).first()
        token.expires_at = timezone.now() - timedelta(minutes=1)
        token.save(update_fields=["expires_at"])
        # (the reminder token is a different row; expire all for family)
        VolunteerActionToken.objects.filter(family=family).update(
            expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(f"/party/{raw}/").status_code, 404)
        # Revoked via API by coordinator.
        _, fresh_raw, _ = create_action_link(family, party=party)
        fresh = VolunteerActionToken.objects.order_by("-created_at").first()
        self.assertEqual(self.client.get(f"/party/{fresh_raw}/").status_code, 200)
        auth(self.client, self.coordinator)
        resp = self.client.post(f"/api/v1/action-links/{fresh.id}/revoke/", {},
                                format="json")
        self.assertEqual(resp.status_code, 200)
        self.client.credentials()
        self.assertEqual(self.client.get(f"/party/{fresh_raw}/").status_code, 404)

    def test_later_otp_signup_claims_record_keeping_history(self):
        family = self.upload_phone_only()
        ServiceRecord.objects.create(family=family, shelter=self.shelter,
                                     service_date=self.today - timedelta(days=30),
                                     meals_served=50)
        assign_family(self.shift, family, "cook_delivery")
        _, code = request_otp("+14255552099")
        user, _, created = verify_otp("+14255552099", code)
        self.assertTrue(created)
        member = FamilyMember.objects.get(family=family)
        self.assertEqual(member.user, user)  # claimed, not duplicated
        self.assertTrue(member.phone_verified)
        self.assertEqual(Family.objects.filter(
            members__phone="+14255552099").distinct().count(), 1)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family, status="active").exists())
        self.assertEqual(family.service_records.count(), 1)
        auth(self.client, user)
        me = self.client.get("/api/v1/auth/me/").data
        self.assertEqual(me["family_id"], str(family.id))
        self.assertEqual(me["volunteer_program_slugs"], ["program-a"])
