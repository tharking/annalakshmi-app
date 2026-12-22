"""Staging WhatsApp simulation links: every kind end to end through
the organizer API + public /simulate/<token>/ page, plus expiry,
revoke, coordinator scope, rate limit and the production block."""
import re
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from apps.communications.models import (
    NotificationLog,
    WhatsAppOptIn,
    WhatsAppPhoneSuppression,
)
from apps.families.models import FamilyMember
from apps.programs.models import (
    Program,
    ProgramMembership,
    ProgramSupervisor,
)
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    Photo,
    ReplacementRequest,
    Shift,
    ShiftOffer,
    VolunteerActionToken,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import PNG_1PX, auth


@override_settings(APP_ENVIRONMENT="staging")
class SimulationLinkTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = Program.objects.create(
            name="Program A", slug="program-a", brand_name="Annalakshmi A")
        self.shelter = Shelter.objects.create(
            program=self.program, name="A One", meals_needed=50)
        self.other_shelter = Shelter.objects.create(
            program=self.program, name="A Two", meals_needed=50)
        self.supervisor = make_user("+14255552001", "Supervisor")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.supervisor)
        self.coordinator = make_user("+14255552002", "Coordinator")
        CoordinatorAssignment.objects.create(
            user=self.coordinator, shelter=self.shelter)
        self.other_coordinator = make_user("+14255552003", "Other Coord")
        CoordinatorAssignment.objects.create(
            user=self.other_coordinator, shelter=self.other_shelter)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=6))
        self.alt_shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=13))
        self.family_a, self.member_a = make_family(
            "Alpha Family", phone="+14255552099")
        self.family_b, self.member_b = make_family(
            "Beta Family", phone="+14255552098")
        self.family_c, _ = make_family(
            "Gamma Family", phone="+14255552097")
        for family in (self.family_a, self.family_b, self.family_c):
            join_program(family, self.program)

    # -- helpers ------------------------------------------------------
    def mint(self, body, user=None, expect=201):
        auth(self.client, user or self.supervisor)
        resp = self.client.post(
            "/api/v1/simulation-links/",
            {"program_slug": self.program.slug, **body}, format="json")
        self.assertEqual(resp.status_code, expect, resp.content)
        if expect != 201:
            return resp
        raw = re.search(r"/simulate/([A-Za-z0-9_\-]+)/", resp.data["url"])
        self.assertIsNotNone(raw, resp.data)
        return resp.data, raw.group(1)

    def public_get(self, raw, **extra):
        self.client.credentials()
        return self.client.get(f"/simulate/{raw}/", **extra)

    def public_post(self, raw, data, **extra):
        self.client.credentials()
        return self.client.post(f"/simulate/{raw}/", data, **extra)

    def offered(self, family=None, shift=None):
        return ShiftOffer.objects.create(
            shift=shift or self.shift, family=family or self.family_a,
            status=ShiftOffer.Status.OFFERED)

    def accepted(self, family=None, shift=None):
        offer = ShiftOffer.objects.create(
            shift=shift or self.shift, family=family or self.family_a,
            status=ShiftOffer.Status.ACCEPTED)
        (shift or self.shift).status = Shift.Status.ASSIGNED
        (shift or self.shift).save(update_fields=["status"])
        return offer

    # -- kinds --------------------------------------------------------
    def test_offer_accept_hashed_labelled_result_state(self):
        offer = self.offered()
        data, raw = self.mint({"kind": "offer", "offer_id": str(offer.id)})
        token = VolunteerActionToken.objects.get(pk=data["id"])
        self.assertNotEqual(token.token_hash, raw)
        self.assertNotIn(raw, token.token_hash)
        self.assertEqual(token.kind, "offer")
        self.assertEqual(token.actions, [])
        page = self.public_get(raw)
        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        self.assertIn("WhatsApp preview", body)
        self.assertIn("WhatsApp preview", body)
        self.assertIn("Accept (YES)", body)
        self.assertNotIn("+14255552099", body)  # phone masked
        # A reply from another journey is refused.
        resp = self.public_post(raw, {"action": "STOP"})
        self.assertEqual(resp.status_code, 400)
        resp = self.public_post(raw, {"action": "accept"})
        self.assertEqual(resp.status_code, 302)
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.ACCEPTED)
        page = self.public_get(raw)
        self.assertIn("Result:", page.content.decode())
        self.assertIn("confirmed", page.content.decode())
        token.refresh_from_db()
        self.assertEqual(token.last_action, "accept")

    def test_offer_decline_then_choose_alternate(self):
        offer = self.offered()
        _data, raw = self.mint(
            {"kind": "offer", "shift_id": str(self.shift.id),
             "family_id": str(self.family_a.id)})
        resp = self.public_post(raw, {"action": "decline"})
        self.assertEqual(resp.status_code, 302)
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.DECLINED)
        page = self.public_get(raw, HTTP_ACCEPT="application/json")
        alternates = page.json()["alternates"]
        self.assertIn(str(self.alt_shift.id),
                      [a["shift_id"] for a in alternates])
        # The declined Sunday itself is not an alternate.
        resp = self.public_post(
            raw, {"action": "choose_alternate",
                  "shift_id": str(self.shift.id)})
        self.assertEqual(resp.status_code, 400)
        resp = self.public_post(
            raw, {"action": "choose_alternate",
                  "shift_id": str(self.alt_shift.id)})
        self.assertEqual(resp.status_code, 302)
        new_offer = ShiftOffer.objects.get(
            shift=self.alt_shift, family=self.family_a)
        self.assertEqual(new_offer.status, ShiftOffer.Status.ACCEPTED)

    def test_reminder_confirm_and_substitute(self):
        offer = self.accepted()
        _data, raw = self.mint({"kind": "reminder", "offer_id": str(offer.id)})
        page = self.public_get(raw)
        self.assertIn("Confirm we are coming", page.content.decode())
        self.assertEqual(
            self.public_post(raw, {"action": "confirm"}).status_code, 302)
        self.assertIn("Confirmed", self.public_get(raw).content.decode())
        resp = self.public_post(
            raw, {"action": "substitute", "note": "Family emergency"})
        self.assertEqual(resp.status_code, 302)
        req = ReplacementRequest.objects.get(
            shift=self.shift, requested_by_family=self.family_a)
        self.assertEqual(req.status, ReplacementRequest.Status.OPEN)
        self.assertIn("Substitute requested",
                      self.public_get(raw).content.decode())
        # Still assigned until a claim is confirmed.
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.ACCEPTED)

    def test_replacement_decline_cover_and_withdraw(self):
        self.accepted()
        req = ReplacementRequest.objects.create(
            shift=self.shift, requested_by_family=self.family_a,
            status=ReplacementRequest.Status.OPEN)
        _data, raw = self.mint(
            {"kind": "replacement", "replacement_id": str(req.id),
             "family_id": str(self.family_b.id)})
        page = self.public_get(raw)
        self.assertIn("We can cover", page.content.decode())
        self.assertEqual(
            self.public_post(raw, {"action": "decline"}).status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.status, ReplacementRequest.Status.OPEN)
        self.assertEqual(
            self.public_post(raw, {"action": "cover"}).status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.status, ReplacementRequest.Status.CLAIMED)
        self.assertEqual(req.claimed_by_family, self.family_b)
        self.assertEqual(
            self.public_post(raw, {"action": "decline"}).status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.status, ReplacementRequest.Status.OPEN)
        self.assertIsNone(req.claimed_by_family)

    def test_welcome_keywords_via_handle_inbound_keyword(self):
        _data, raw = self.mint(
            {"kind": "welcome", "family_id": str(self.family_b.id)})
        page = self.public_get(raw)
        for label in ("YES", "MANUAL", "LEAVE", "STOP", "START"):
            self.assertIn(label, page.content.decode())

        def optin():
            return WhatsAppOptIn.objects.get(
                program=self.program, family=self.family_b)

        self.public_post(raw, {"action": "MANUAL"})
        self.assertTrue(optin().auto_scheduling_opted_out)
        self.public_post(raw, {"action": "YES"})
        self.assertFalse(optin().auto_scheduling_opted_out)
        self.assertEqual(optin().status, WhatsAppOptIn.Status.CONFIRMED)
        self.public_post(raw, {"action": "LEAVE"})
        self.assertEqual(optin().status, WhatsAppOptIn.Status.OPTED_OUT)
        self.assertEqual(
            ProgramMembership.objects.get(
                program=self.program, family=self.family_b).status,
            ProgramMembership.Status.REMOVED)
        self.public_post(raw, {"action": "START"})
        self.assertEqual(optin().status, WhatsAppOptIn.Status.CONFIRMED)
        self.assertEqual(
            ProgramMembership.objects.get(
                program=self.program, family=self.family_b).status,
            ProgramMembership.Status.ACTIVE)
        self.public_post(raw, {"action": "STOP"})
        self.assertEqual(optin().status, WhatsAppOptIn.Status.OPTED_OUT)
        self.assertTrue(WhatsAppPhoneSuppression.objects.filter(
            phone="+14255552098").exists())
        # YES never overrides a STOP.
        self.public_post(raw, {"action": "YES"})
        self.assertEqual(optin().status, WhatsAppOptIn.Status.OPTED_OUT)
        self.assertIn("ignored", self.public_get(raw).content.decode())

    def test_family_invite_confirm(self):
        spouse = FamilyMember.objects.create(
            family=self.family_a, name="Alpha Spouse",
            relationship="spouse", phone="+14255552096",
            phone_verified=False)
        _data, raw = self.mint(
            {"kind": "family_invite", "member_id": str(spouse.id)})
        page = self.public_get(raw)
        self.assertIn("Confirm my number", page.content.decode())
        self.assertEqual(
            self.public_post(raw, {"action": "confirm"}).status_code, 302)
        spouse.refresh_from_db()
        self.assertTrue(spouse.phone_verified)
        self.assertIn("already confirmed",
                      self.public_get(raw).content.decode())

    def test_party_decision_host_and_guest_view(self):
        party = CookingParty.objects.create(
            host_family=self.family_a, program=self.program,
            shift=self.shift, title="Cook together",
            date=self.shift.date)
        join = JoinRequest.objects.create(
            party=party, family=self.family_c, guest_count=2)
        _data, guest_raw = self.mint(
            {"kind": "party_decision", "party_id": str(party.id),
             "family_id": str(self.family_c.id)})
        page = self.public_get(guest_raw)
        self.assertIn("pending", page.content.decode().lower())
        _data, host_raw = self.mint(
            {"kind": "party_decision", "party_id": str(party.id)})
        page = self.public_get(host_raw)
        body = page.content.decode()
        self.assertIn("Gamma", body)  # first name only
        self.assertNotIn("+14255552097", body)
        resp = self.public_post(
            host_raw, {"action": "accept_join", "join_id": str(join.id)})
        self.assertEqual(resp.status_code, 302)
        join.refresh_from_db()
        self.assertEqual(join.status, JoinRequest.Status.ACCEPTED)
        self.assertIn("accepted",
                      self.public_get(guest_raw).content.decode().lower())
        # Guest link cannot decide.
        resp = self.public_post(
            guest_raw, {"action": "decline_join", "join_id": str(join.id)})
        self.assertEqual(resp.status_code, 409)

    def test_upload_pics(self):
        party = CookingParty.objects.create(
            host_family=self.family_a, program=self.program,
            shift=self.shift, title="Cook together",
            date=self.shift.date)
        _data, raw = self.mint(
            {"kind": "upload_pics", "party_id": str(party.id)})
        page = self.public_get(raw)
        self.assertIn("Upload picture", page.content.decode())
        self.assertIn("Caption (optional)", page.content.decode())
        with override_settings(MEDIA_ROOT="/tmp/annalakshmi-test-media"):
            resp = self.public_post(raw, {
                "action": "upload",
                "image": SimpleUploadedFile(
                    "cook.png", PNG_1PX, content_type="image/png")})
            self.assertEqual(resp.status_code, 400)  # consent required
            resp = self.public_post(raw, {
                "action": "upload", "consent_confirmed": "true",
                "caption": "Cooking",
                "image": SimpleUploadedFile(
                    "cook.png", PNG_1PX, content_type="image/png")})
            self.assertEqual(resp.status_code, 302)
        photo = Photo.objects.get(party=party)
        self.assertTrue(photo.consent_confirmed)
        self.assertIn("Picture uploaded",
                      self.public_get(raw).content.decode())

    def test_otp_staging_code_shown_once_and_verifies(self):
        family, _member = make_family(
            "Delta Family", phone="+14255552095")
        join_program(family, self.program)
        data, raw = self.mint(
            {"kind": "otp", "family_id": str(family.id)})
        page = self.public_get(raw)
        self.assertIn("Show my code", page.content.decode())
        resp = self.public_post(
            raw, {"action": "request_code"}, HTTP_ACCEPT="application/json")
        self.assertEqual(resp.status_code, 200)
        code = resp.json()["staging_code"]
        self.assertRegex(code, r"^\d{6}$")
        token = VolunteerActionToken.objects.get(pk=data["id"])
        self.assertNotIn(code, token.last_result)  # never stored
        resp = self.public_post(raw, {"action": "verify_code", "code": code})
        self.assertEqual(resp.status_code, 302)
        self.assertIn("Code verified",
                      self.public_get(raw).content.decode())
        # Single use.
        resp = self.public_post(raw, {"action": "verify_code", "code": code})
        self.assertIn(resp.status_code, (400, 409, 429))

    # -- scope, expiry, revoke, production ----------------------------
    def test_coordinator_scope_and_validation(self):
        offer = self.offered()
        # Coordinator of the shift's shelter may mint.
        self.mint({"kind": "offer", "offer_id": str(offer.id)},
                  user=self.coordinator)
        # Coordinator of another shelter may not.
        self.mint({"kind": "offer", "offer_id": str(offer.id)},
                  user=self.other_coordinator, expect=403)
        # A plain volunteer may not.
        volunteer = make_user("+14255552099", "Alpha")
        self.mint({"kind": "welcome", "family_id": str(self.family_a.id)},
                  user=volunteer, expect=403)
        # Unknown kind / mismatched ids / missing ids.
        self.mint({"kind": "nope"}, expect=400)
        self.mint({"kind": "offer", "offer_id": str(offer.id),
                   "family_id": str(self.family_b.id)}, expect=400)
        self.mint({"kind": "replacement"}, expect=400)
        self.mint({"kind": "welcome",
                   "family_id": "00000000-0000-0000-0000-000000000000"},
                  expect=404)
        # Expiry bounds.
        self.mint({"kind": "welcome", "family_id": str(self.family_a.id),
                   "expires_in_hours": 99999}, expect=400)

    def test_list_revoke_expiry_tampered_generic_404(self):
        offer = self.offered()
        data, raw = self.mint({"kind": "offer", "offer_id": str(offer.id)})
        auth(self.client, self.supervisor)
        listing = self.client.get(
            f"/api/v1/simulation-links/?program={self.program.slug}")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([r["id"] for r in listing.data], [data["id"]])
        self.assertNotIn("url", listing.data[0])  # URL shown once only
        self.assertEqual(self.public_get(raw + "x").status_code, 404)
        self.assertEqual(self.public_get("not-a-token").status_code, 404)
        # Revoke via API.
        auth(self.client, self.coordinator)
        resp = self.client.post(
            f"/api/v1/simulation-links/{data['id']}/revoke/", {},
            format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNotNone(resp.data["revoked_at"])
        self.assertEqual(self.public_get(raw).status_code, 404)
        self.assertEqual(
            self.public_post(raw, {"action": "accept"}).status_code, 404)
        # Expiry.
        data2, raw2 = self.mint({"kind": "offer", "offer_id": str(offer.id)})
        VolunteerActionToken.objects.filter(pk=data2["id"]).update(
            expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.public_get(raw2).status_code, 404)

    def test_rate_limited(self):
        _data, raw = self.mint(
            {"kind": "welcome", "family_id": str(self.family_a.id)})
        with mock.patch(
                "apps.shifts.action_links.RATE_LIMIT_PER_MINUTE", 3):
            statuses = [self.public_get(raw).status_code for _ in range(5)]
        self.assertIn(429, statuses)

    def test_production_blocks_create_and_use_but_not_revoke(self):
        offer = self.offered()
        data, raw = self.mint({"kind": "offer", "offer_id": str(offer.id)})
        with override_settings(APP_ENVIRONMENT="production"):
            # Create + list refuse (generic 404, nothing advertised).
            self.mint({"kind": "offer", "offer_id": str(offer.id)},
                      expect=404)
            auth(self.client, self.supervisor)
            self.assertEqual(
                self.client.get("/api/v1/simulation-links/").status_code,
                404)
            # A staging-minted link is dead in production, OTP included.
            self.assertEqual(self.public_get(raw).status_code, 404)
            self.assertEqual(
                self.public_post(raw, {"action": "accept"}).status_code,
                404)
            offer.refresh_from_db()
            self.assertEqual(offer.status, ShiftOffer.Status.OFFERED)
            # Revoke still works so the link can always be killed.
            auth(self.client, self.supervisor)
            resp = self.client.post(
                f"/api/v1/simulation-links/{data['id']}/revoke/", {},
                format="json")
            self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.public_get(raw).status_code, 404)

    @override_settings(
        WHATSAPP_PROVIDER="cloud", WHATSAPP_ACCESS_TOKEN="test-token",
        WHATSAPP_PHONE_NUMBER_ID="12345")
    def test_simulation_never_sends_real_whatsapp(self):
        # Even with a live provider configured, downstream sends from
        # a simulated reply are forced to the console (status=dev).
        WhatsAppOptIn.objects.create(
            program=self.program, family=self.family_a,
            status=WhatsAppOptIn.Status.CONFIRMED, basis="test",
            source="test")
        offer = self.offered()
        _data, raw = self.mint({"kind": "offer", "offer_id": str(offer.id)})
        with mock.patch(
                "apps.communications.providers.WhatsAppCloudProvider.send",
                side_effect=AssertionError("real WhatsApp send attempted")):
            resp = self.public_post(raw, {"action": "accept"})
        self.assertEqual(resp.status_code, 302)
        logs = NotificationLog.objects.filter(phone="+14255552099")
        self.assertTrue(logs.exists())
        self.assertTrue(all(
            log.status == NotificationLog.Status.DEV for log in logs))

    @override_settings(APP_ENVIRONMENT="local")
    def test_local_environment_enabled(self):
        _data, raw = self.mint(
            {"kind": "welcome", "family_id": str(self.family_a.id)})
        page = self.public_get(raw)
        self.assertEqual(page.status_code, 200)
        self.assertIn("WhatsApp preview", page.content.decode())
