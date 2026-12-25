"""In-app notifications mirroring WhatsApp: same actions, dedupe
across channels, OTP never mirrored, privacy of visibility."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.inbound import handle_button_payload
from apps.communications.models import AppNotification
from apps.communications.providers import button_payload, send_whatsapp
from apps.programs.models import Program, ProgramMembership
from apps.shelters.models import Shelter
from apps.shifts.models import Shift, ShiftOffer

from .tests import AnnalakshmiAPITestCase, make_family, make_user


class AppNotificationTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Annalakshmi", slug="annalakshmi-notif")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", meals_needed=50)
        self.user = make_user("+14255550110", "Priya Sharma")
        self.family, self.member = make_family(
            "Sharma", phone="+14255550110", user=self.user)
        ProgramMembership.objects.create(
            program=self.program, family=self.family)
        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=14))
        self.offer = ShiftOffer.objects.create(
            shift=self.shift, family=self.family)
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")

    def _send_offer(self):
        return send_whatsapp(
            self.member.phone, "sunday_cooking_slot",
            body=("A Signup is available at Porchlight.\n\n"
                  "No app needed — your secure link: "
                  "https://example.test/party/secret-token"),
            payload={
                "template_params": ["Priya", "Porchlight",
                                    "Sunday, January 11"],
                "button_payloads": [
                    button_payload("offer", a, self.offer.id)
                    for a in ("accept", "decline")]},
            user=self.user, reference_type="shift_offer",
            reference_id=self.offer.id, program=self.program,
            template_kind="offer")

    def test_whatsapp_send_mirrors_inbox_sanitized_with_actions(self):
        self._send_offer()
        row = AppNotification.objects.get()
        self.assertEqual(row.kind, "offer")
        self.assertNotIn("secret-token", row.body)
        self.assertNotIn("https://", row.body)
        self.assertEqual(
            [a["label"] for a in row.actions],
            ["Yes, we can serve", "Not available"])
        resp = self.client.get("/api/v1/me/notifications/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["unread_count"], 1)
        item = resp.data["notifications"][0]
        self.assertEqual(item["deep_link"]["route"], "signups")
        self.assertNotIn("payload", str(item))

    def test_otp_never_mirrored(self):
        send_whatsapp(
            self.member.phone, "annalakshmi_otp",
            body="Your code is 123456", payload={"code": "123456"},
            reference_type="otp", template_kind="otp")
        self.assertEqual(AppNotification.objects.count(), 0)

    def test_app_action_accepts_and_whatsapp_tap_is_noop(self):
        self._send_offer()
        row = AppNotification.objects.get()
        resp = self.client.post(
            f"/api/v1/me/notifications/{row.id}/action/",
            {"action": "accept"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "accepted")
        # Second app tap: already done, no double accept.
        resp = self.client.post(
            f"/api/v1/me/notifications/{row.id}/action/",
            {"action": "decline"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data["already_done"])
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "accepted")
        # WhatsApp decline after app accept: stale, ignored.
        result = handle_button_payload(
            self.member.phone,
            button_payload("offer", "decline", self.offer.id))
        self.assertTrue(result["action"].startswith("ignored"))
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "accepted")

    def test_whatsapp_action_marks_inbox_actioned(self):
        self._send_offer()
        result = handle_button_payload(
            self.member.phone,
            button_payload("offer", "decline", self.offer.id))
        self.assertEqual(result["action"], "offer_declined")
        row = AppNotification.objects.get()
        self.assertIsNotNone(row.actioned_at)
        self.assertEqual(row.action_taken, "decline")
        self.assertEqual(row.action_channel, "whatsapp")
        self.assertIsNotNone(row.read_at)

    def test_other_family_cannot_see_or_act(self):
        self._send_offer()
        row = AppNotification.objects.get()
        other = make_user("+14255550111", "Other Person")
        make_family("Patel", phone="+14255550111", user=other)
        token, _ = Token.objects.get_or_create(user=other)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.get("/api/v1/me/notifications/")
        self.assertEqual(resp.data["unread_count"], 0)
        resp = self.client.post(
            f"/api/v1/me/notifications/{row.id}/action/",
            {"action": "accept"}, format="json")
        self.assertEqual(resp.status_code, 404)

    def test_read_and_read_all_and_push_preference(self):
        self._send_offer()
        row = AppNotification.objects.get()
        resp = self.client.post(
            f"/api/v1/me/notifications/{row.id}/read/", {},
            format="json")
        self.assertTrue(resp.data["read"])
        resp = self.client.post(
            "/api/v1/me/notifications/preferences/",
            {"push_enabled": False}, format="json")
        self.assertFalse(resp.data["push_enabled"])
        resp = self.client.post(
            "/api/v1/me/push-devices/",
            {"expo_push_token": "ExponentPushToken[abc123]",
             "platform": "ios"}, format="json")
        self.assertTrue(resp.data["registered"])
        resp = self.client.post(
            "/api/v1/me/push-devices/",
            {"expo_push_token": "not-a-token"}, format="json")
        self.assertEqual(resp.status_code, 400)
