"""In-app notifications mirroring WhatsApp: same actions, dedupe
across channels, OTP never mirrored, privacy of visibility."""
import json
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.app_notifications import (
    _deep_link,
    fetch_push_receipts,
    send_push,
)
from apps.communications.inbound import handle_button_payload
from apps.communications.models import (
    AppNotification,
    AppNotificationPreference,
    PushDevice,
    PushTicket,
)
from apps.communications.providers import button_payload, send_whatsapp
from apps.families.models import FamilyMember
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
        self.assertEqual(item["deep_link"], {
            "route": "signup_detail",
            "params": {"shift_id": str(self.shift.id),
                       "section": "invites"}})
        self.assertNotIn("payload", str(item))

    def test_volunteer_cleanup_alerts_land_on_volunteers_filtered(self):
        # Cleanup queues are Volunteers filters, like Signup alerts
        # land on Signups filtered (Dec 28 2026).
        for kind, ref in [("volunteer_claimed", ""),
                          ("organizer_alert", "claim_event")]:
            self.assertEqual(
                _deep_link(kind, ref, "x"),
                {"route": "volunteers",
                 "params": {"filter": "matched_check"}})
        # Signup organizer alerts land on the exact Signup.
        self.assertEqual(
            _deep_link("organizer_alert", "shift", str(self.shift.id)),
            {"route": "signup_detail",
             "params": {"shift_id": str(self.shift.id),
                        "section": "overview"}})
        # Section follows the action named by the reference.
        self.assertEqual(
            _deep_link("signup_update", "shift_menu",
                       str(self.shift.id))["params"]["section"], "menu")
        self.assertEqual(
            _deep_link("signup_pics_needed", "shift",
                       str(self.shift.id))["params"]["section"], "photos")
        # Action-named links land detail + that section; plain
        # action words normalize (host/invite/pics/thankyou/
        # complete/shelter), new sections pass through.
        for section, want in [("host", "people"),
                              ("invite", "invites"),
                              ("pics", "photos"),
                              ("thankyou", "post"),
                              ("complete", "wrapup"),
                              ("shelter", "shelters"),
                              ("cooking", "cooking"),
                              ("bogus", "overview")]:
            self.assertEqual(
                _deep_link("signup_update", "shift",
                           str(self.shift.id),
                           section=section)["params"]["section"],
                want, section)
        self.assertEqual(
            _deep_link("signup_update", "shift_unlinked",
                       str(self.shift.id))["params"]["section"],
            "shelters")
        self.assertEqual(
            _deep_link("replacement", "shift",
                       str(self.shift.id))["params"]["section"],
            "substitute")
        # Unknown/deleted reference keeps the list fallback.
        self.assertEqual(
            _deep_link("offer", "shift_offer",
                       "00000000-0000-0000-0000-000000000000")["route"],
            "signups")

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

    def test_push_preference_defaults_on(self):
        # No preference row yet: push is ON by default, so the
        # app may show its one-time OS prompt after onboarding.
        resp = self.client.get("/api/v1/me/notifications/preferences/")
        self.assertTrue(resp.data["push_enabled"])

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


class _FakeExpoResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class PushDeliveryTests(AnnalakshmiAPITestCase):
    """Expo push fan-out, payload shape, tickets and receipts.

    Fictional 555 numbers throughout; is_test_number is patched
    off so the delivery path (not the test-number guard) runs.
    The Expo HTTP call is mocked: no real push is ever sent.
    """

    def setUp(self):
        self.program = Program.objects.create(
            name="Annalakshmi", slug="annalakshmi-push")
        self.user = make_user("+14255550110", "Priya Sharma")
        self.family, self.member = make_family(
            "Sharma", phone="+14255550110", user=self.user)
        self.spouse = make_user("+14255550112", "Arun Sharma")
        FamilyMember.objects.create(
            family=self.family, user=self.spouse,
            name="Arun Sharma", relationship="spouse",
            phone="+14255550112", phone_verified=True)
        self.minor_user = make_user("+14255550113", "Young Sharma")
        FamilyMember.objects.create(
            family=self.family, user=self.minor_user,
            name="Young Sharma", relationship="child",
            phone="+14255550113", is_minor_override=True)
        self.devices = {}
        for label, owner in (("primary", self.user),
                             ("spouse", self.spouse),
                             ("minor", self.minor_user)):
            self.devices[label] = PushDevice.objects.create(
                user=owner, platform="android",
                expo_push_token=f"ExponentPushToken[{label}]")
        self.requests = []

    def _notification(self, kind="offer", family=None, user=None):
        return AppNotification.objects.create(
            recipient_user=user or self.user,
            recipient_phone="+14255550110",
            family=self.family if family is None else family,
            program=self.program, kind=kind,
            title="A Signup is available for your family",
            body="Porchlight needs a family.",
            deep_link={"route": "signups",
                       "params": {"filter": "needs"}})

    def _mock_expo(self, tickets):
        def fake_urlopen(req, timeout=None):
            self.requests.append(req)
            return _FakeExpoResponse({"data": tickets})
        return patch(
            "apps.communications.app_notifications."
            "urllib.request.urlopen", side_effect=fake_urlopen)

    def _sent_messages(self):
        messages = []
        for req in self.requests:
            messages.extend(json.loads(req.data.decode()))
        return messages

    def test_family_push_fans_out_to_adults_not_minor(self):
        notification = self._notification()
        tickets = [{"status": "ok", "id": "ticket-1"},
                   {"status": "ok", "id": "ticket-2"}]
        with patch("apps.core.utils.is_test_number",
                   return_value=False), self._mock_expo(tickets):
            status = send_push(notification)
        self.assertEqual(status, "sent")
        messages = self._sent_messages()
        self.assertEqual(
            {m["to"] for m in messages},
            {"ExponentPushToken[primary]",
             "ExponentPushToken[spouse]"})
        for message in messages:
            self.assertEqual(message["channelId"], "default")
            self.assertEqual(message["priority"], "high")
            self.assertEqual(
                message["data"]["deep_link"]["route"], "signups")
        self.assertEqual(
            set(PushTicket.objects.values_list(
                "ticket_id", flat=True)),
            {"ticket-1", "ticket-2"})
        # No access token configured: no Authorization header.
        self.assertNotIn(
            "Authorization", self.requests[0].headers)

    def test_opted_out_adult_is_skipped_others_still_pushed(self):
        AppNotificationPreference.objects.create(
            user=self.spouse, push_enabled=False)
        notification = self._notification()
        with patch("apps.core.utils.is_test_number",
                   return_value=False), self._mock_expo(
                       [{"status": "ok", "id": "ticket-1"}]):
            self.assertEqual(send_push(notification), "sent")
        self.assertEqual(
            [m["to"] for m in self._sent_messages()],
            ["ExponentPushToken[primary]"])

    def test_organizer_kind_pushes_direct_not_family(self):
        notification = self._notification(kind="volunteer_claimed")
        with patch("apps.core.utils.is_test_number",
                   return_value=False), self._mock_expo(
                       [{"status": "ok", "id": "ticket-1"}]):
            self.assertEqual(send_push(notification), "sent")
        self.assertEqual(
            [m["to"] for m in self._sent_messages()],
            ["ExponentPushToken[primary]"])

    @override_settings(EXPO_ACCESS_TOKEN="test-access-token")
    def test_access_token_header_sent_when_configured(self):
        notification = self._notification(kind="volunteer_claimed")
        with patch("apps.core.utils.is_test_number",
                   return_value=False), self._mock_expo(
                       [{"status": "ok", "id": "ticket-1"}]):
            send_push(notification)
        self.assertEqual(
            self.requests[0].headers.get("Authorization"),
            "Bearer test-access-token")

    def test_device_not_registered_ticket_disables_device(self):
        notification = self._notification(kind="volunteer_claimed")
        tickets = [{"status": "error",
                    "details": {"error": "DeviceNotRegistered"}}]
        with patch("apps.core.utils.is_test_number",
                   return_value=False), self._mock_expo(tickets):
            self.assertEqual(send_push(notification), "failed")
        self.devices["primary"].refresh_from_db()
        self.assertFalse(self.devices["primary"].enabled)
        self.assertEqual(PushTicket.objects.count(), 0)

    def test_receipts_mark_delivered_and_disable_dead_device(self):
        notification = self._notification()
        old = timezone.now() - timedelta(hours=1)
        ok_ticket = PushTicket.objects.create(
            notification=notification,
            device=self.devices["primary"], ticket_id="ticket-ok")
        dead_ticket = PushTicket.objects.create(
            notification=notification,
            device=self.devices["spouse"], ticket_id="ticket-dead")
        PushTicket.objects.filter(
            pk__in=[ok_ticket.pk, dead_ticket.pk]).update(
                created_at=old)
        receipts = {
            "ticket-ok": {"status": "ok"},
            "ticket-dead": {
                "status": "error",
                "details": {"error": "DeviceNotRegistered"}},
        }

        def fake_urlopen(req, timeout=None):
            self.requests.append(req)
            return _FakeExpoResponse({"data": receipts})

        with patch("apps.communications.app_notifications."
                   "urllib.request.urlopen",
                   side_effect=fake_urlopen):
            counts = fetch_push_receipts()
        self.assertEqual(counts["ok"], 1)
        self.assertEqual(counts["error"], 1)
        ok_ticket.refresh_from_db()
        dead_ticket.refresh_from_db()
        self.assertEqual(ok_ticket.status, PushTicket.Status.OK)
        self.assertEqual(dead_ticket.status, PushTicket.Status.ERROR)
        self.assertEqual(
            dead_ticket.error_code, "DeviceNotRegistered")
        self.devices["spouse"].refresh_from_db()
        self.assertFalse(self.devices["spouse"].enabled)
        sent_ids = json.loads(self.requests[0].data.decode())["ids"]
        self.assertEqual(set(sent_ids), {"ticket-ok", "ticket-dead"})

    def test_receipts_command_no_pending_makes_no_call(self):
        with patch("apps.communications.app_notifications."
                   "urllib.request.urlopen") as urlopen:
            call_command("fetch_push_receipts")
        urlopen.assert_not_called()
