"""WhatsApp policy guardrails for non-user volunteers (Dec 20 2026):
opt-in attestation/confirmation strictness, first-message intro,
STOP/START, duplicate-phone merge review, unverified supervisor-
supplied DOB/social IDs, sensitive-record claim review, and minor
routing to a parent/guardian contact."""
import hashlib
import hmac
import json
from datetime import date, timedelta

from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import VolunteerClaimEvent
from apps.accounts.services import request_otp
from apps.communications.models import (
    NotificationLog,
    WhatsAppOptIn,
    WhatsAppOptInEvent,
    WhatsAppPhoneSuppression,
)
from apps.communications.optin import (
    DEFAULT_ATTESTATION_BASIS,
    ensure_opt_in,
    handle_inbound_keyword,
)
from apps.families.models import Consent, Family, FamilyMember
from apps.programs.models import (
    DuplicatePhoneReview,
    Program,
    ProgramChannelConfig,
    ProgramMembership,
    ProgramSupervisor,
)
from apps.recognition.models import RecognitionPost
from apps.recognition.services import birthday_wishes_due, consented_tags
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord, Shift
from apps.shifts.services import assign_family, send_due_reminders

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class GuardrailFixture(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = Program.objects.create(
            name="Program A", slug="program-a", brand_name="Annalakshmi A")
        self.other_program = Program.objects.create(
            name="Program B", slug="program-b")
        self.shelter = Shelter.objects.create(
            program=self.program, name="A One", meals_needed=50)
        self.supervisor = make_user("+14255554001", "Supervisor")
        ProgramSupervisor.objects.create(program=self.program,
                                         user=self.supervisor)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=20))

    def upload(self, rows, program=None, **extra):
        program = program or self.program
        auth(self.client, self.supervisor)
        resp = self.client.post(
            f"/api/v1/programs/{program.slug}/volunteers/import/confirm/",
            {"rows": rows, **extra}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp

    def logs_to(self, phone):
        return NotificationLog.objects.filter(phone=phone).order_by(
            "created_at")

    def sent_logs_to(self, phone):
        return self.logs_to(phone).exclude(
            status=NotificationLog.Status.BLOCKED)


class OptInAttestationTests(GuardrailFixture):
    def test_attested_upload_flows_with_intro_once(self):
        resp = self.upload(
            [{"name": "Attested Parent", "phone": "4255554099",
              "shelter": "A One"}], attest_whatsapp_opt_in=True)
        self.assertEqual(
            resp.data["created"][0]["whatsapp_opt_in_status"], "attested")
        family = Family.objects.get(name="Attested Parent")
        record = WhatsAppOptIn.objects.get(program=self.program,
                                           family=family)
        self.assertEqual(record.basis, DEFAULT_ATTESTATION_BASIS)
        self.assertEqual(record.recorded_by, self.supervisor)
        self.assertIsNotNone(record.recorded_at)
        self.assertTrue(WhatsAppOptInEvent.objects.filter(
            opt_in=record, to_status="attested").exists())

        assign_family(self.shift, family, "cook_delivery")
        logs = list(self.sent_logs_to("+14255554099"))
        # Welcome on upload first (approved list, signup messages,
        # YES/MANUAL/LEAVE/STOP), then the assignment confirmation.
        self.assertEqual(logs[0].template, "program_intro")
        self.assertIn("approved volunteers list", logs[0].body)
        self.assertIn("sign up for volunteering", logs[0].body)
        self.assertIn("MANUAL", logs[0].body)
        self.assertIn("LEAVE", logs[0].body)
        self.assertIn("STOP", logs[0].body)
        self.assertIn("confirmed", logs[1].body)
        record.refresh_from_db()
        self.assertIsNotNone(record.intro_sent_at)
        # Reminder does not repeat the intro.
        self.assertEqual(send_due_reminders(today=self.today), 1)
        self.assertEqual(
            self.logs_to("+14255554099").filter(
                template="program_intro").count(), 1)

    def test_welcome_no_opt_out_is_opted_in_without_basis(self):
        # Kamal, Dec 23 2026: no organizer consent step. The welcome
        # is the opt-in notice; no opt-out after it = opted in.
        self.upload([
            {"name": "Row Basis", "phone": "4255554098",
             "whatsapp_opt_in_basis": "Agreed at the Dec volunteer meet"},
            {"name": "No Basis", "phone": "4255554097"},
        ])
        attested = WhatsAppOptIn.objects.get(
            family__name="Row Basis", program=self.program)
        self.assertEqual(attested.status, "attested")
        unknown = WhatsAppOptIn.objects.get(
            family__name="No Basis", program=self.program)
        self.assertEqual(unknown.status, "unknown")
        self.assertIsNotNone(unknown.intro_sent_at)
        family = Family.objects.get(name="No Basis")
        assign_family(self.shift, family, "cook")
        templates = [log.template
                     for log in self.sent_logs_to("+14255554097")]
        self.assertEqual(templates[0], "program_intro")
        self.assertGreaterEqual(len(templates), 2)
        self.assertEqual(send_due_reminders(today=self.today), 1)
        # Volunteer list row carries member names + fairness for the
        # simplified row (family, members, days since, 12m, main).
        auth(self.client, self.supervisor)
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/")
        row = next(r for r in listing.data
                   if r["family_name"] == "No Basis")
        self.assertEqual(row["member_names"], ["No Basis"])
        self.assertIn("days_since_last_served", row["fairness"])
        self.assertIn("services_last_12m", row["fairness"])

    def test_member_names_skip_phone_as_name_members(self):
        # A member whose name is their phone has no name to show
        # or search; the display fallback must not leak into
        # member_names as a label shared by every unnamed family.
        family, member = make_family("+14255554096",
                                     phone="+14255554096")
        member.name = "+14255554096"
        member.save(update_fields=["name"])
        join_program(family, self.program)
        named, _ = make_family("Named Family",
                               phone="+14255554095")
        FamilyMember.objects.create(
            family=named, name="Priya Sharma",
            phone="+14255554094")
        join_program(named, self.program)
        auth(self.client, self.supervisor)
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/")
        rows = {r["family_name"]: r for r in listing.data}
        self.assertEqual(
            rows["+14255554096"]["member_names"], [])
        self.assertIn(
            "Priya Sharma", rows["Named Family"]["member_names"])
        self.assertNotIn(
            "Volunteer family",
            rows["Named Family"]["member_names"])

    def test_family_profile_toggle_off_on_and_stop_protection(self):
        user = make_user("+14255554080", "Toggle Parent")
        family, _ = make_family("Toggle Family",
                                phone="+14255554080", user=user)
        join_program(family, self.program)
        auth(self.client, user)
        url = (f"/api/v1/programs/{self.program.slug}"
               "/me/whatsapp-messages/")
        resp = self.client.get(url)
        self.assertTrue(resp.data["enabled"])
        resp = self.client.post(url, {"enabled": False}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["enabled"])
        record = WhatsAppOptIn.objects.get(program=self.program,
                                           family=family)
        self.assertEqual(record.status, "opted_out")
        self.assertEqual(record.source, "family_profile")
        # Membership stays; messages blocked.
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family, status="active").exists())
        assign_family(self.shift, family, "cook")
        self.assertEqual(send_due_reminders(today=self.today), 0)
        # Sign-in does not override the family's own off.
        from apps.accounts.services import verify_otp_detailed
        _, code = request_otp("+14255554080")
        verify_otp_detailed("+14255554080", code)
        record.refresh_from_db()
        self.assertEqual(record.status, "opted_out")
        # Toggle back on: own re-opt-in, messages flow.
        auth(self.client, user)
        resp = self.client.post(url, {"enabled": True}, format="json")
        self.assertTrue(resp.data["enabled"])
        record.refresh_from_db()
        self.assertEqual(record.status, "confirmed")
        self.assertEqual(send_due_reminders(today=self.today), 1)

    def test_signin_is_opted_in_but_never_overrides_stop(self):
        user = make_user("+14255554081", "Signin Parent")
        family, _ = make_family("Signin Family",
                                phone="+14255554081", user=user)
        join_program(family, self.program)
        ensure_opt_in(self.program, family, status=None,
                      source="import")
        from apps.accounts.services import verify_otp_detailed
        _, code = request_otp("+14255554081")
        verify_otp_detailed("+14255554081", code)
        record = WhatsAppOptIn.objects.get(program=self.program,
                                           family=family)
        self.assertEqual(record.status, "confirmed")
        self.assertEqual(record.source, "signin")
        handle_inbound_keyword("+14255554081", "STOP",
                               program=self.program)
        # Backdate past the OTP resend cooldown.
        from apps.accounts.models import OTPChallenge
        OTPChallenge.objects.filter(phone="+14255554081").update(
            created_at=timezone.now() - timedelta(minutes=5))
        _, code = request_otp("+14255554081")
        verify_otp_detailed("+14255554081", code)
        record.refresh_from_db()
        self.assertEqual(record.status, "opted_out")
        self.assertTrue(WhatsAppPhoneSuppression.objects.filter(
            phone="+14255554081").exists())

    def test_opted_out_no_reminder_and_supervisor_cannot_override(self):
        self.upload([{"name": "Opt Out Parent", "phone": "4255554096"}],
                    attest_whatsapp_opt_in=True)
        family = Family.objects.get(name="Opt Out Parent")
        assign_family(self.shift, family, "cook_delivery")
        result = handle_inbound_keyword("+14255554096", "STOP",
                                        program=self.program)
        self.assertEqual(result["action"], "program_opted_out")
        record = WhatsAppOptIn.objects.get(program=self.program,
                                           family=family)
        self.assertEqual(record.status, "opted_out")
        self.assertIsNotNone(record.opted_out_at)
        self.assertTrue(WhatsAppPhoneSuppression.objects.filter(
            phone="+14255554096").exists())
        before = self.sent_logs_to("+14255554096").count()
        self.assertEqual(send_due_reminders(today=self.today), 0)
        self.assertEqual(self.sent_logs_to("+14255554096").count(), before)
        blocked = self.logs_to("+14255554096").filter(
            status="blocked").latest("created_at")
        self.assertEqual(blocked.payload["blocked_reason"], "opted_out")
        # Supervisor cannot silently override the opt-out.
        auth(self.client, self.supervisor)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/{family.id}"
            "/whatsapp-opt-in/",
            {"status": "attested", "basis": "They probably still want it"},
            format="json")
        self.assertEqual(resp.status_code, 409)
        record.refresh_from_db()
        self.assertEqual(record.status, "opted_out")
        # OTP login codes are user-initiated and unaffected.
        request_otp("+14255554096")
        self.assertTrue(self.logs_to("+14255554096").filter(
            template__contains="otp").exists())
        # START is the volunteer's own re-opt-in; reminders resume.
        handle_inbound_keyword("+14255554096", "START",
                               program=self.program)
        record.refresh_from_db()
        self.assertEqual(record.status, "confirmed")
        self.assertFalse(WhatsAppPhoneSuppression.objects.filter(
            phone="+14255554096").exists())
        self.assertEqual(send_due_reminders(today=self.today), 1)

    def test_confirmation_required_strictness(self):
        auth(self.client, self.supervisor)
        config = self.client.get(
            f"/api/v1/programs/{self.program.slug}/channel-config/")
        self.assertEqual(config.data["whatsapp_opt_in_strictness"],
                         "attestation_allowed")
        resp = self.client.patch(
            f"/api/v1/programs/{self.program.slug}/channel-config/",
            {"whatsapp_opt_in_strictness": "confirmation_required"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.upload([{"name": "Attested Only", "phone": "4255554095"}],
                    attest_whatsapp_opt_in=True)
        family = Family.objects.get(name="Attested Only")
        assign_family(self.shift, family, "cook")
        self.assertFalse(self.sent_logs_to("+14255554095").exists())
        blocked = self.logs_to("+14255554095").filter(
            status="blocked").latest("created_at")
        self.assertEqual(blocked.payload["blocked_reason"],
                         "opt_in_confirmation_required")
        # Recording the volunteer's own confirmation (basis + audit)
        # unblocks under strict mode.
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/{family.id}"
            "/whatsapp-opt-in/",
            {"status": "confirmed",
             "basis": "Volunteer confirmed in person on Dec 20"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(send_due_reminders(today=self.today), 1)

    def test_supervisor_create_direct_with_basis_and_unverified(self):
        auth(self.client, self.supervisor)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/",
            {"phone": "4255554094", "name": "Direct Parent",
             "attest_whatsapp_opt_in": True,
             "date_of_birth": "1990-05-04", "facebook_id": "fb.direct"},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["whatsapp_opt_in"]["status"], "attested")
        member = FamilyMember.objects.get(phone="+14255554094")
        self.assertFalse(member.date_of_birth_verified)
        self.assertEqual(member.facebook_id, "")  # not collected
        self.assertEqual(member.profile_details_source, "supervisor_create")


class WebhookTests(GuardrailFixture):
    @override_settings(WHATSAPP_APP_SECRET="test-secret",
                       WHATSAPP_WEBHOOK_VERIFY_TOKEN="verify-me")
    def test_signed_webhook_stop_start_and_handshake(self):
        self.upload([{"name": "Hook Parent", "phone": "4255554093"}],
                    attest_whatsapp_opt_in=True)
        family = Family.objects.get(name="Hook Parent")
        payload = {"phone": "+14255554093", "text": "STOP",
                   "program_slug": self.program.slug}
        body = json.dumps(payload)
        # Unsigned / badly signed is rejected.
        resp = self.client.post("/api/v1/webhooks/whatsapp/", data=body,
                                content_type="application/json")
        self.assertEqual(resp.status_code, 403)
        signature = hmac.new(b"test-secret", body.encode(),
                             hashlib.sha256).hexdigest()
        resp = self.client.post(
            "/api/v1/webhooks/whatsapp/", data=body,
            content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256=f"sha256={signature}")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["results"][0]["action"],
                         "program_opted_out")
        self.assertEqual(WhatsAppOptIn.objects.get(
            program=self.program, family=family).status, "opted_out")
        # Meta handshake.
        resp = self.client.get(
            "/api/v1/webhooks/whatsapp/",
            {"hub.mode": "subscribe", "hub.verify_token": "verify-me",
             "hub.challenge": "12345"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content.decode(), "12345")
        resp = self.client.get(
            "/api/v1/webhooks/whatsapp/",
            {"hub.mode": "subscribe", "hub.verify_token": "wrong",
             "hub.challenge": "12345"})
        self.assertEqual(resp.status_code, 403)


class DuplicateReviewTests(GuardrailFixture):
    def test_duplicate_phone_queue_and_resolve_merge(self):
        existing, _ = make_family("Existing Family", phone="+14255554092")
        join_program(existing, self.other_program)
        ServiceRecord.objects.create(
            family=existing, shelter=self.shelter,
            service_date=self.today - timedelta(days=30), meals_served=40)
        resp = self.upload([{"name": "Existing Parent",
                             "phone": "4255554092", "shelter": "A One"}],
                           attest_whatsapp_opt_in=True)
        self.assertEqual(resp.data["summary"]["created"], 0)
        self.assertEqual(resp.data["summary"]["queued"], 1)
        self.assertEqual(Family.objects.filter(
            members__phone="+14255554092").count(), 1)
        review = DuplicatePhoneReview.objects.get(phone="+14255554092")
        self.assertEqual(review.reason, "other_family")
        self.assertEqual(review.existing_family, existing)
        auth(self.client, self.supervisor)
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/duplicate-reviews/")
        self.assertEqual(len(listing.data), 1)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/duplicate-reviews/"
            f"{review.id}/resolve/",
            {"action": "merge_into_existing",
             "note": "Same family, joining Program A"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        review.refresh_from_db()
        self.assertEqual(review.status, "resolved")
        self.assertEqual(review.resolved_by, self.supervisor)
        self.assertIsNotNone(review.resolved_at)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=existing,
            status="active").exists())
        # History preserved, nothing deleted.
        self.assertTrue(existing.service_records.exists())
        self.assertEqual(WhatsAppOptIn.objects.get(
            program=self.program, family=existing).status, "attested")

    def test_duplicate_create_separate_and_discard(self):
        existing, _ = make_family("First Family", phone="+14255554091")
        join_program(existing, self.program)
        self.upload([{"name": "Second Parent", "phone": "4255554091"}])
        review = DuplicatePhoneReview.objects.get(
            phone="+14255554091", status="open")
        self.assertEqual(review.reason, "already_in_program")
        auth(self.client, self.supervisor)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/duplicate-reviews/"
            f"{review.id}/resolve/",
            {"action": "create_separate"}, format="json")
        # One number = one family: create-separate is refused.
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(FamilyMember.objects.filter(
            phone="+14255554091").count(), 1)
        review2 = review
        url = (f"/api/v1/programs/{self.program.slug}/duplicate-reviews/"
               f"{review2.id}/resolve/")
        self.assertEqual(self.client.post(
            url, {"action": "discard"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(
            url, {"action": "discard"}, format="json").status_code, 400)


class UnverifiedDetailsTests(GuardrailFixture):
    def test_unverified_social_not_tagged_verified_tagged(self):
        self.upload([{"name": "Tag Parent", "phone": "4255554090",
                      "facebook_id": "fb.supplied",
                      "date_of_birth": "1990-05-04"}],
                    attest_whatsapp_opt_in=True)
        family = Family.objects.get(name="Tag Parent")
        member = family.members.get()
        self.assertEqual(member.facebook_id, "")  # not collected
        Consent.objects.create(member=member, kind="social_tagging",
                               granted=True)
        post = RecognitionPost.objects.create(
            title="Thanks", body="Thanks", family=family,
            program=self.program)
        self.assertEqual(consented_tags(post, "facebook"), [])
        member.facebook_id_verified = True
        member.save(update_fields=["facebook_id_verified"])
        self.assertEqual(consented_tags(post, "facebook"), [])

    def test_birthday_skips_unverified_dob(self):
        family, member = make_family("Birthday Family",
                                     phone="+14255554089")
        join_program(family, self.program)
        member.date_of_birth = date(1990, self.today.month, self.today.day)
        member.save()
        Consent.objects.create(member=member, kind="birthday",
                               granted=True)
        self.assertEqual(birthday_wishes_due(today=self.today), [])
        member.date_of_birth_verified = True
        member.save(update_fields=["date_of_birth_verified"])
        due = birthday_wishes_due(today=self.today)
        self.assertEqual([d["member_id"] for d in due], [str(member.id)])
        self.assertNotIn("year", due[0])


class MinorRoutingTests(GuardrailFixture):
    def _family_with_minor_primary(self, phone_suffix):
        family = Family.objects.create(name="Minor Primary Family")
        FamilyMember.objects.create(
            family=family, name="Kid", relationship="child",
            phone=f"+142555540{phone_suffix}", is_primary=True,
            date_of_birth=date(self.today.year - 12, 1, 1))
        parent = FamilyMember.objects.create(
            family=family, name="Parent", relationship="parent",
            phone=f"+142555541{phone_suffix}", is_primary=False)
        join_program(family, self.program)
        ensure_opt_in(self.program, family, status="attested",
                      basis=DEFAULT_ATTESTATION_BASIS,
                      source="supervisor_csv", recorded_by=self.supervisor)
        return family, parent

    def test_minor_routed_to_parent_contact(self):
        family, parent = self._family_with_minor_primary("88")
        assign_family(self.shift, family, "cook")
        self.assertFalse(self.sent_logs_to("+14255554088").exists())
        self.assertTrue(self.sent_logs_to(parent.phone).exists())

    def test_minor_only_family_blocked(self):
        family = Family.objects.create(name="Minor Only Family")
        FamilyMember.objects.create(
            family=family, name="Kid", relationship="child",
            phone="+14255554087", is_primary=True,
            date_of_birth=date(self.today.year - 12, 1, 1))
        join_program(family, self.program)
        ensure_opt_in(self.program, family, status="attested",
                      basis=DEFAULT_ATTESTATION_BASIS,
                      source="supervisor_csv", recorded_by=self.supervisor)
        assign_family(self.shift, family, "cook")
        self.assertFalse(self.sent_logs_to("+14255554087").exists())
        blocked = self.logs_to("+14255554087").get()
        self.assertEqual(blocked.payload["blocked_reason"],
                         "minor_no_adult_contact")


class ClaimGuardrailTests(GuardrailFixture):
    def _claim_via_api(self, phone, **extra):
        _, code = request_otp(phone)
        self.client.credentials()
        resp = self.client.post(
            "/api/v1/auth/otp/verify/",
            {"phone": phone, "code": code, **extra}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {resp.data['token']}")
        return resp

    def test_sensitive_claim_flagged_notified_and_revocable(self):
        self.upload([{"name": "Real Parent", "phone": "4255554086",
                      "date_of_birth": "1990-05-04",
                      "facebook_id": "fb.real"}],
                    attest_whatsapp_opt_in=True)
        family = Family.objects.get(name="Real Parent")
        ServiceRecord.objects.create(
            family=family, shelter=self.shelter,
            service_date=self.today - timedelta(days=60))
        resp = self._claim_via_api("+14255554086",
                                   name="Completely Different")
        self.assertTrue(resp.data["claimed_volunteer_record"])
        member = family.members.get()
        self.assertIsNotNone(member.user)
        self.assertTrue(member.phone_verified)  # OTP verifies phone
        # DOB/social remain unverified until the person confirms.
        self.assertFalse(member.date_of_birth_verified)
        self.assertEqual(member.facebook_id, "")  # not collected
        event = VolunteerClaimEvent.objects.get(family=family)
        self.assertTrue(event.name_mismatch)
        self.assertTrue(event.has_sensitive_history)
        self.assertEqual(event.status, "flagged")
        self.assertTrue(NotificationLog.objects.filter(
            phone=self.supervisor.phone, template="volunteer_claimed",
            reference_id=str(event.id)).exists())
        # The person confirms their own details.
        resp = self.client.post(
            f"/api/v1/families/me/members/{member.id}/confirm-details/",
            {"confirm": ["date_of_birth"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        member.refresh_from_db()
        self.assertTrue(member.date_of_birth_verified)
        # Supervisor sees the claim and revokes the link pending review.
        auth(self.client, self.supervisor)
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/claim-events/")
        self.assertEqual(len(listing.data), 1)
        self.assertTrue(listing.data[0]["needs_review"])
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/claim-events/"
            f"{event.id}/action/",
            {"action": "revoke_link", "note": "Name mismatch, checking"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        member.refresh_from_db()
        self.assertIsNone(member.user)  # history stays with the family
        self.assertTrue(family.service_records.exists())

    def test_claim_opt_out_stands_without_explicit_consent(self):
        self.upload([{"name": "Quiet Parent", "phone": "4255554085"}],
                    attest_whatsapp_opt_in=True)
        handle_inbound_keyword("+14255554085", "STOP",
                               program=self.program)
        self._claim_via_api("+14255554085")
        record = WhatsAppOptIn.objects.get(
            program=self.program, family__name="Quiet Parent")
        self.assertEqual(record.status, "opted_out")

    def test_claim_with_explicit_consent_reopts_in(self):
        self.upload([{"name": "Back Parent", "phone": "4255554084"}],
                    attest_whatsapp_opt_in=True)
        handle_inbound_keyword("+14255554084", "STOP",
                               program=self.program)
        self._claim_via_api("+14255554084",
                            whatsapp_opt_in_consent=True)
        record = WhatsAppOptIn.objects.get(
            program=self.program, family__name="Back Parent")
        self.assertEqual(record.status, "confirmed")
        self.assertFalse(WhatsAppPhoneSuppression.objects.filter(
            phone="+14255554084").exists())

    def test_normal_claim_confirms_opt_in(self):
        self.upload([{"name": "Normal Parent", "phone": "4255554083"}],
                    attest_whatsapp_opt_in=True)
        self._claim_via_api("+14255554083", name="Normal Parent")
        record = WhatsAppOptIn.objects.get(
            program=self.program, family__name="Normal Parent")
        self.assertEqual(record.status, "confirmed")
        event = VolunteerClaimEvent.objects.get(
            family__name="Normal Parent")
        self.assertEqual(event.status, "claimed")
        self.assertFalse(event.name_mismatch)


class TwoLevelOptOutTests(GuardrailFixture):
    def _upload_attested(self, name="Level Parent", phone="4255554082"):
        self.upload([{"name": name, "phone": phone, "shelter": "A One"}],
                    attest_whatsapp_opt_in=True)
        return Family.objects.get(name=name)

    def test_manual_only_no_offers_but_manual_pick_and_reminders(self):
        from apps.shifts.services import offer_shift_to_next_family

        family = self._upload_attested()
        phone = "+14255554082"
        welcome = self.sent_logs_to(phone).first()
        self.assertIn("approved volunteers list", welcome.body)
        result = handle_inbound_keyword(phone, "MANUAL",
                                        program=self.program)
        self.assertEqual(result["action"], "manual_only")
        record = WhatsAppOptIn.objects.get(program=self.program,
                                           family=family)
        self.assertTrue(record.auto_scheduling_opted_out)
        self.assertIsNotNone(record.auto_scheduling_changed_at)
        self.assertEqual(record.auto_scheduling_source, "inbound_manual")
        self.assertEqual(record.status, "confirmed")
        # Still in the program; supervisor list shows manual-only.
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family, status="active").exists())
        auth(self.client, self.supervisor)
        detail = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/{family.id}/")
        self.assertEqual(
            detail.data["whatsapp_opt_in"]["scheduling_mode"],
            "manual_only")
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/")
        row = [r for r in listing.data
               if r["family_id"] == str(family.id)][0]
        self.assertEqual(row["whatsapp_scheduling_mode"], "manual_only")
        # Never auto-offered (only candidate, so no offer at all).
        self.assertIsNone(offer_shift_to_next_family(self.shift))
        # Manual pick still works: claim the record, apply in app.
        _, code = request_otp(phone)
        self.client.credentials()
        resp = self.client.post("/api/v1/auth/otp/verify/",
                                {"phone": phone, "code": code},
                                format="json")
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {resp.data['token']}")
        resp = self.client.post(f"/api/v1/shifts/{self.shift.id}/apply/",
                                {"role": "cook"}, format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        # Coordinator assigns the shift they chose: confirmation and
        # reminder still go out despite manual-only.
        assign_family(self.shift, family, "cook_delivery")
        self.assertTrue(self.sent_logs_to(phone).filter(
            body__contains="confirmed").exists())
        self.assertEqual(send_due_reminders(today=self.today), 1)
        # YES clears the MANUAL opt-out but does not enable
        # auto-scheduling (organizer-only, off by default).
        handle_inbound_keyword(phone, "YES", program=self.program)
        record.refresh_from_db()
        self.assertFalse(record.auto_scheduling_opted_out)
        self.assertFalse(record.auto_scheduling_enabled)

    def test_leave_program_opt_out_and_reactivation_paths(self):
        family = self._upload_attested("Leave Parent", "4255554081")
        phone = "+14255554081"
        result = handle_inbound_keyword(phone, "LEAVE",
                                        program=self.program)
        self.assertEqual(result["action"], "program_opted_out")
        record = WhatsAppOptIn.objects.get(program=self.program,
                                           family=family)
        self.assertEqual(record.status, "opted_out")
        self.assertEqual(record.source, "inbound_leave")
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family,
            status="removed").exists())
        before = self.sent_logs_to(phone).count()
        assign_family(self.shift, family, "cook")
        self.assertEqual(send_due_reminders(today=self.today), 0)
        self.assertEqual(self.sent_logs_to(phone).count(), before)
        # Supervisor re-add with attestation reactivates after LEAVE
        # (but never after STOP) and sends a fresh welcome.
        auth(self.client, self.supervisor)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/",
            {"phone": phone, "attest_whatsapp_opt_in": True},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        record.refresh_from_db()
        self.assertEqual(record.status, "attested")
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family, status="active").exists())
        self.assertGreater(self.sent_logs_to(phone).filter(
            template="program_intro").count(), 1)
        # LEAVE again, then START reactivates with welcome.
        handle_inbound_keyword(phone, "LEAVE", program=self.program)
        result = handle_inbound_keyword(phone, "START",
                                        program=self.program)
        self.assertEqual(result["action"], "reactivated")
        record.refresh_from_db()
        self.assertEqual(record.status, "confirmed")
        self.assertFalse(record.auto_scheduling_opted_out)
        # START does not enable auto-scheduling (organizer-only).
        self.assertFalse(record.auto_scheduling_enabled)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family, status="active").exists())

    def test_stop_is_program_opt_out_and_yes_does_not_override(self):
        family = self._upload_attested("Stop Parent", "4255554080")
        phone = "+14255554080"
        handle_inbound_keyword(phone, "STOP", program=self.program)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family,
            status="removed").exists())
        result = handle_inbound_keyword(phone, "YES",
                                        program=self.program)
        self.assertEqual(result["action"], "ignored_opted_out")
        record = WhatsAppOptIn.objects.get(program=self.program,
                                           family=family)
        self.assertEqual(record.status, "opted_out")
        before = self.sent_logs_to(phone).count()
        assign_family(self.shift, family, "cook")
        self.assertEqual(self.sent_logs_to(phone).count(), before)


class StagedTrialBatchTests(GuardrailFixture):
    def _upload_many(self, count, start=6000):
        rows = [{"name": f"Trial Parent {i}",
                 "phone": f"425555{start + i}"} for i in range(count)]
        return self.upload(rows, attest_whatsapp_opt_in=True)

    def _batch(self):
        from apps.communications.models import WhatsAppSendBatch

        return WhatsAppSendBatch.objects.get(program=self.program)

    def _welcome_logs(self):
        return NotificationLog.objects.filter(
            template="program_intro").exclude(status="blocked")

    def _continue_url(self, batch):
        return (f"/api/v1/programs/{self.program.slug}"
                f"/whatsapp-send-batches/{batch.id}/continue/")

    def _elapse_observation(self, batch):
        # Simulate the 24h observation window having passed.
        past = timezone.now() - timedelta(hours=25)
        batch.last_chunk_sent_at = past
        batch.save(update_fields=["last_chunk_sent_at", "updated_at"])
        batch.chunks.update(sent_at=past)
        return batch

    def _warning_codes(self, batch):
        batch.refresh_from_db()
        return {(r["chunk_number"], r["code"])
                for r in batch.warning_reasons}

    def test_upload_over_trial_sends_only_first_batch(self):
        self._upload_many(12)
        batch = self._batch()
        self.assertEqual(batch.status, "awaiting_review")
        self.assertEqual(batch.batch_size, 10)
        self.assertEqual(batch.sent_count, 10)
        self.assertEqual(batch.delivered_count, 10)  # console simulates
        self.assertEqual(batch.queued_count, 2)
        self.assertEqual(self._welcome_logs().count(), 10)
        # Volunteer list payload exposes batch state.
        auth(self.client, self.supervisor)
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/whatsapp-send-batches/")
        self.assertEqual(listing.data[0]["metrics"]["sent"], 10)
        self.assertEqual(listing.data[0]["metrics"]["queued"], 2)
        # Observation window: locked for 24h after the trial chunk.
        self.assertEqual(listing.data[0]["observation_window_hours"], 24)
        self.assertTrue(listing.data[0]["observation_locked"])
        self.assertTrue(listing.data[0]["continue_locked"])
        self.assertTrue(listing.data[0]["observation_unlock_at"])
        self.assertEqual(listing.data[0]["chunks"][0]["number"], 1)
        self.assertFalse(listing.data[0]["chunks"][0]["warning_active"])
        # Cleanup scope: the payload names who is in the group
        # (no phone numbers), so the picker cannot offer the
        # whole program list.
        item_names = [i["family_name"] for i in listing.data[0]["items"]]
        self.assertEqual(len(item_names), 12)
        self.assertIn("Trial Parent 11", item_names)
        self.assertNotIn("phone", listing.data[0]["items"][0])
        queued_family = Family.objects.get(name="Trial Parent 11")
        detail = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{queued_family.id}/")
        welcome = detail.data["whatsapp_opt_in"]["welcome_batch"]
        self.assertEqual(welcome["welcome_status"], "queued")
        self.assertEqual(welcome["batch_status"], "awaiting_review")
        # Clean trial: after the observation window, supervisor
        # continues and the rest sends in the next chunk.
        self._elapse_observation(batch)
        resp = self.client.post(self._continue_url(batch), {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "completed")
        self.assertEqual(resp.data["metrics"]["sent"], 12)
        self.assertEqual(self._welcome_logs().count(), 12)

    def test_high_opt_out_warns_and_blocks_until_confirmed(self):
        self._upload_many(12, start=6100)
        batch = self._batch()
        for i in range(3):  # 3/10 = 30% > 25% threshold
            handle_inbound_keyword(f"+1425555610{i}", "STOP",
                                   program=self.program)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "warning")
        self.assertTrue(batch.warning_active)
        self.assertEqual(batch.stop_count, 3)
        self.assertEqual(batch.reply_count, 3)
        self.assertIn("might get blocked", batch.warning_message)
        self.assertIn((1, "program_opt_out_threshold"),
                      self._warning_codes(batch))
        auth(self.client, self.supervisor)
        url = (f"/api/v1/programs/{self.program.slug}"
               f"/whatsapp-send-batches/{batch.id}")
        # Never auto-send / continue without explicit confirmation.
        resp = self.client.post(f"{url}/continue/", {}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"],
                         "warning_confirmation_required")
        self.assertEqual(self._welcome_logs().count(), 10)
        # Supervisor cleans the list (removes a queued volunteer),
        # then continues past the warning with confirmation.
        queued = Family.objects.get(name="Trial Parent 11")
        resp = self.client.post(
            f"{url}/cleanup/",
            {"family_ids": [str(queued.id)], "action": "remove",
             "note": "Stale list entry"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=queued,
            status="removed").exists())
        self._elapse_observation(batch)
        resp = self.client.post(f"{url}/continue/",
                                {"confirm": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["metrics"]["sent"], 11)
        self.assertEqual(resp.data["warning_acknowledged_by_phone"],
                         self.supervisor.phone)
        batch.refresh_from_db()
        self.assertEqual(batch.warning_acknowledged_by, self.supervisor)
        self.assertTrue(batch.events.filter(
            action="warning_acknowledged",
            actor=self.supervisor).exists())
        self.assertTrue(batch.events.filter(
            action="cleanup_remove", actor=self.supervisor).exists())

    def test_metrics_replies_read_invalid_and_pause(self):
        from apps.communications.batches import record_delivery_status

        self._upload_many(12, start=6200)
        batch = self._batch()
        handle_inbound_keyword("+14255556200", "YES",
                               program=self.program)
        handle_inbound_keyword("+14255556201", "MANUAL",
                               program=self.program)
        handle_inbound_keyword("+14255556202", "LEAVE",
                               program=self.program)
        record_delivery_status(phone="+14255556203", status="read")
        record_delivery_status(phone="+14255556204", status="failed",
                               error="131026 invalid number")
        batch.refresh_from_db()
        self.assertEqual(batch.reply_count, 3)
        self.assertEqual(batch.stay_count, 1)
        self.assertEqual(batch.manual_only_count, 1)
        self.assertEqual(batch.program_opt_out_count, 1)
        self.assertEqual(batch.read_count, 1)
        self.assertEqual(batch.invalid_count, 1)
        self.assertFalse(batch.warning_active)  # 1/10 = 10% <= 25%
        auth(self.client, self.supervisor)
        url = (f"/api/v1/programs/{self.program.slug}"
               f"/whatsapp-send-batches/{batch.id}")
        resp = self.client.post(f"{url}/pause/", {}, format="json")
        self.assertEqual(resp.data["status"], "paused")
        self._elapse_observation(batch)
        resp = self.client.post(f"{url}/continue/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["metrics"]["sent"], 12)

    def test_continue_locked_in_window_override_needs_ack_and_reason(self):
        self._upload_many(12, start=6300)
        batch = self._batch()
        auth(self.client, self.supervisor)
        url = self._continue_url(batch)
        # Locked: no override at all.
        resp = self.client.post(url, {}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "observation_window_locked")
        self.assertTrue(resp.data["batch"]["observation_locked"])
        self.assertTrue(resp.data["batch"]["observation_unlock_at"])
        self.assertEqual(self._welcome_logs().count(), 10)
        # Acknowledgement without a reason, reason without
        # acknowledgement, and a blank reason all stay locked.
        for payload in ({"override_observation_window": True},
                        {"override_reason": "Known list"},
                        {"override_observation_window": True,
                         "override_reason": "  "}):
            resp = self.client.post(url, payload, format="json")
            self.assertEqual(resp.status_code, 409, payload)
            self.assertEqual(
                resp.data["code"],
                "observation_override_requires_acknowledgement_and_reason")
        self.assertEqual(self._welcome_logs().count(), 10)
        # Explicit acknowledgement + reason: sends, audit-logged
        # with who/when/reason.
        resp = self.client.post(
            url, {"override_observation_window": True,
                  "override_reason": "Known active list, replies clean"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["metrics"]["sent"], 12)
        self.assertEqual(resp.data["observation"]["override_by_phone"],
                         self.supervisor.phone)
        self.assertEqual(resp.data["observation"]["override_reason"],
                         "Known active list, replies clean")
        self.assertTrue(resp.data["observation"]["override_at"])
        batch.refresh_from_db()
        self.assertEqual(batch.observation_override_by, self.supervisor)
        self.assertIsNotNone(batch.observation_override_at)
        event = batch.events.get(action="observation_window_overridden")
        self.assertEqual(event.actor, self.supervisor)
        self.assertIn("Known active list, replies clean", event.detail)

    def test_observation_zero_disables_and_gates_configurable_via_api(self):
        auth(self.client, self.supervisor)
        config_url = (f"/api/v1/programs/{self.program.slug}"
                      f"/channel-config/")
        resp = self.client.patch(
            config_url,
            {"whatsapp_trial_observation_hours": 0,
             "whatsapp_trial_block_report_threshold_count": 1,
             "whatsapp_trial_opt_out_threshold_count": 2,
             "whatsapp_trial_invalid_threshold_count": 3},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["whatsapp_trial_observation_hours"], 0)
        self._upload_many(12, start=6400)
        batch = self._batch()
        self.assertEqual(batch.observation_window_hours, 0)
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/whatsapp-send-batches/")
        self.assertFalse(listing.data[0]["observation_locked"])
        self.assertIsNone(listing.data[0]["observation_unlock_at"])
        # 0 disables the window: Continue works immediately.
        resp = self.client.post(self._continue_url(batch), {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["metrics"]["sent"], 12)

    def test_block_report_trigger_pauses_until_review(self):
        from apps.communications.batches import record_block_report

        self._upload_many(12, start=6500)
        batch = self._batch()
        record_block_report(phone="+14255556500", program=self.program)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "warning")
        self.assertTrue(batch.warning_active)
        self.assertIn((1, "block_report_threshold"),
                      self._warning_codes(batch))
        auth(self.client, self.supervisor)
        # Override alone is not enough past a warning.
        resp = self.client.post(
            self._continue_url(batch),
            {"override_observation_window": True,
             "override_reason": "Reviewed"}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"],
                         "warning_confirmation_required")
        self.assertEqual(self._welcome_logs().count(), 10)
        resp = self.client.post(
            self._continue_url(batch),
            {"confirm": True, "override_observation_window": True,
             "override_reason": "Reviewed the block, list cleaned"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["metrics"]["sent"], 12)

    def test_two_program_opt_outs_trigger_below_percent_threshold(self):
        self._upload_many(12, start=6600)
        batch = self._batch()
        # 2/10 = 20% is below the 25% rate trigger; the stricter
        # per-chunk count trigger (>=2) must still warn.
        handle_inbound_keyword("+14255556600", "LEAVE",
                               program=self.program)
        batch.refresh_from_db()
        self.assertFalse(batch.warning_active)
        handle_inbound_keyword("+14255556601", "STOP",
                               program=self.program)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "warning")
        codes = self._warning_codes(batch)
        self.assertIn((1, "program_opt_out_threshold"), codes)
        self.assertNotIn((1, "opt_out_rate_threshold"), codes)

    def test_three_invalid_numbers_trigger(self):
        from apps.communications.batches import record_delivery_status

        self._upload_many(12, start=6700)
        batch = self._batch()
        for i in range(2):
            record_delivery_status(phone=f"+1425555670{i}",
                                   status="failed",
                                   error="131026 invalid number")
        batch.refresh_from_db()
        self.assertFalse(batch.warning_active)
        record_delivery_status(phone="+14255556702", status="failed",
                               error="131026 invalid number")
        batch.refresh_from_db()
        self.assertEqual(batch.invalid_count, 3)
        self.assertEqual(batch.status, "warning")
        self.assertIn((1, "invalid_number_threshold"),
                      self._warning_codes(batch))

    def test_percent_trigger_kept_and_count_zero_disables(self):
        ProgramChannelConfig.objects.create(
            program=self.program,
            whatsapp_trial_opt_out_threshold_count=0,
            whatsapp_trial_block_report_threshold_count=0,
            whatsapp_trial_invalid_threshold_count=0)
        self._upload_many(12, start=6800)
        batch = self._batch()
        for i in range(3):  # 3/10 = 30% > 25% rate threshold
            handle_inbound_keyword(f"+1425555680{i}", "STOP",
                                   program=self.program)
        batch.refresh_from_db()
        self.assertTrue(batch.warning_active)
        self.assertEqual(self._warning_codes(batch),
                         {(1, "opt_out_rate_threshold")})

    def test_count_thresholds_configurable_per_program(self):
        ProgramChannelConfig.objects.create(
            program=self.program,
            whatsapp_trial_opt_out_threshold_count=3,
            whatsapp_trial_opt_out_threshold_percent=100)
        self._upload_many(12, start=6900)
        batch = self._batch()
        for i in range(2):
            handle_inbound_keyword(f"+1425555690{i}", "STOP",
                                   program=self.program)
        batch.refresh_from_db()
        self.assertFalse(batch.warning_active)  # below configured 3
        handle_inbound_keyword("+14255556902", "STOP",
                               program=self.program)
        batch.refresh_from_db()
        self.assertTrue(batch.warning_active)
        self.assertIn((1, "program_opt_out_threshold"),
                      self._warning_codes(batch))

    def test_bad_chunk_warning_not_cleared_by_later_clean_chunk(self):
        self._upload_many(25, start=7000)
        batch = self._batch()
        for i in range(2):
            handle_inbound_keyword(f"+1425555700{i}", "STOP",
                                   program=self.program)
        batch.refresh_from_db()
        self.assertTrue(batch.warning_active)
        auth(self.client, self.supervisor)
        override = {"override_observation_window": True,
                    "override_reason": "Reviewed chunk 1, list cleaned"}
        resp = self.client.post(self._continue_url(batch),
                                {"confirm": True, **override},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        # Chunk 2 is clean and the cumulative rate (2/20 = 10%) is
        # under every threshold, but chunk 1's warning must persist.
        self.assertEqual(resp.data["metrics"]["sent"], 20)
        self.assertEqual(resp.data["metrics"]["negative_rate_percent"],
                         10.0)
        self.assertTrue(resp.data["warning_active"])
        self.assertEqual(resp.data["status"], "warning")
        chunks = {c["number"]: c for c in resp.data["chunks"]}
        self.assertTrue(chunks[1]["warning_active"])
        self.assertFalse(chunks[2]["warning_active"])
        self.assertIn((1, "program_opt_out_threshold"),
                      {(r["chunk_number"], r["code"])
                       for r in resp.data["warning_reasons"]})
        # Still paused for review: override without confirm fails.
        resp = self.client.post(self._continue_url(batch), override,
                                format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"],
                         "warning_confirmation_required")
        resp = self.client.post(self._continue_url(batch),
                                {"confirm": True, **override},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["metrics"]["sent"], 25)
        self.assertTrue(resp.data["warning_active"])  # history kept

    def test_trial_ordering_most_recently_active_first(self):
        from apps.communications.batches import (
            enqueue_welcome,
            start_trial_batch,
        )
        from apps.communications.models import WhatsAppOptIn

        ProgramChannelConfig.objects.create(
            program=self.program, whatsapp_trial_batch_size=2,
            whatsapp_trial_observation_hours=0)
        specs = [("No History", "+14255557100", None),
                 ("Older Active", "+14255557101", 60),
                 ("Recent Active", "+14255557102", 2),
                 ("Older Tie", "+14255557103", 60)]
        families = {}
        for name, phone, days_ago in specs:
            family, _ = make_family(name, phone=phone)
            families[name] = family
            ensure_opt_in(self.program, family,
                          status=WhatsAppOptIn.Status.ATTESTED,
                          basis="existing volunteer",
                          source="supervisor_create",
                          recorded_by=self.supervisor)
            if days_ago is not None:
                ServiceRecord.objects.create(
                    family=family, shelter=self.shelter,
                    service_date=self.today - timedelta(days=days_ago))
            # Queue in the order above: no-history first on purpose.
            enqueue_welcome(self.program, family, actor=self.supervisor,
                            defer_trial=True)
        batch = start_trial_batch(self.program, actor=self.supervisor)
        chunk_of = {item.family.name: item.chunk.number
                    for item in batch.items.all() if item.chunk_id}
        # Trial chunk: most recent, then the older pair's first
        # queued (stable tie-break), ahead of no-history.
        self.assertEqual(chunk_of, {"Recent Active": 1,
                                    "Older Active": 1})
        auth(self.client, self.supervisor)
        resp = self.client.post(self._continue_url(batch), {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        batch.refresh_from_db()
        chunk_of = {item.family.name: item.chunk.number
                    for item in batch.items.all() if item.chunk_id}
        self.assertEqual(chunk_of["Older Tie"], 2)
        self.assertEqual(chunk_of["No History"], 2)
