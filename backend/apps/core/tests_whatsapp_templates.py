"""Approved WhatsApp template payloads + button webhook routing."""
import io
import json
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from apps.communications.inbound import handle_button_payload
from apps.communications.providers import (
    TEMPLATE_SPECS,
    build_template_components,
    button_payload,
    send_whatsapp,
)
from apps.programs.models import Program, ProgramMembership
from apps.shelters.models import Shelter
from apps.shifts.models import Shift, ShiftOffer

from .tests import AnnalakshmiAPITestCase, make_family, make_user

PARAMS = {
    "otp": ["123456"],
    "intro": ["Priya"],
    "offer": ["Priya", "Porchlight", "Sunday, January 11"],
    "confirmed": ["Priya", "Porchlight", "Sunday, January 11"],
    "reminder_1month": ["Priya", "Porchlight", "Sunday, January 11"],
    "reminder_1week": ["Priya", "Porchlight", "Sunday, January 11"],
    "replacement": ["Priya", "Porchlight", "Sunday, January 11"],
    "family_invite": ["Priya", "Kamal"],
    "family_join_request": ["Ananya", "Priya Sharma"],
    "party_join": ["Priya", "your request was accepted",
                   "Sunday, January 11", "Porchlight"],
    "service_completed": ["Priya", "Porchlight", "Sunday, January 11"],
    "signup_invite": ["Priya", "216", "Porchlight and nearby shelters",
                      "Sunday, January 11",
                      "You have not volunteered in 6 months, which is "
                      "182 days since your last service."],
    "signup_update": ["Priya", "Porchlight", "Sunday, January 11",
                      "Your family is no longer assigned."],
    "organizer_alert": ["Priya", "A Signup needs a family."],
    "account_update": ["Priya", "Your number was changed."],
    "family_join_decision": [
        "Priya", "Sharma family",
        "approved your request to join their family."],
    "signup_pics_needed": ["Priya", "Porchlight",
                           "Sunday, January 11"],
}
ACTIONS = {
    "intro": ["yes", "manual", "leave"],
    "offer": ["accept", "decline"],
    "reminder_1month": ["confirm", "substitute"],
    "reminder_1week": ["confirm", "substitute"],
    "replacement": ["cover", "decline"],
    "family_invite": ["confirm", "stop"],
    "family_join_request": ["approve", "decline"],
}


class TemplateComponentTests(AnnalakshmiAPITestCase):
    def test_all_templates_build(self):
        # 11 approved templates plus signup_invite and the five
        # config-gated generic templates (blank until Meta
        # approves each; specs still pin arity/buttons).
        self.assertEqual(set(TEMPLATE_SPECS), set(PARAMS))
        for kind, (want_params, want_buttons) in TEMPLATE_SPECS.items():
            payload = {"template_params": PARAMS[kind],
                       "button_payloads": [
                           button_payload(kind, a, "ref")
                           for a in ACTIONS.get(kind, [])]}
            components = build_template_components(kind, payload)
            body = components[0]
            self.assertEqual(body["type"], "body")
            self.assertEqual(len(body["parameters"]), want_params, kind)
            buttons = components[1:]
            self.assertEqual(len(buttons), want_buttons, kind)
            for index, button in enumerate(buttons):
                self.assertEqual(button["index"], str(index), kind)
                if kind == "otp":
                    self.assertEqual(button["sub_type"], "url")
                    self.assertEqual(
                        button["parameters"][0]["text"], "123456")
                else:
                    self.assertEqual(button["sub_type"], "quick_reply")
                    self.assertEqual(
                        button["parameters"][0]["type"], "payload")

    def test_wrong_arity_rejected(self):
        with self.assertRaises(ValueError):
            build_template_components(
                "offer", {"template_params": ["Priya"]})

    @override_settings(WHATSAPP_PROVIDER="cloud",
                       WHATSAPP_ACCESS_TOKEN="token",
                       WHATSAPP_PHONE_NUMBER_ID="12345")
    def test_cloud_send_posts_components_and_unknown_never_sends(self):
        fake = io.BytesIO(json.dumps(
            {"messages": [{"id": "wamid.1"}]}).encode())
        fake.__enter__ = lambda s: s
        fake.__exit__ = lambda s, *a: False
        with patch("apps.communications.providers.urllib.request.urlopen",
                   return_value=fake) as mock:
            log = send_whatsapp(
                "+14255550201", "sunday_cooking_slot",
                payload={"template_params": PARAMS["offer"],
                         "button_payloads": [
                             button_payload("offer", a, "ref")
                             for a in ACTIONS["offer"]]},
                template_kind="offer")
            self.assertEqual(log.status, "sent")
            sent = json.loads(mock.call_args[0][0].data.decode())
            self.assertEqual(sent["template"]["name"],
                             "sunday_cooking_slot")
            self.assertEqual(
                len(sent["template"]["components"]), 3)
            log = send_whatsapp("+14255550201", "phone_change",
                                body="internal")
            self.assertEqual(log.status, "failed")
            self.assertEqual(mock.call_count, 1)


class ButtonWebhookTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Annalakshmi", slug="annalakshmi-test")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", meals_needed=50)
        self.family, self.member = make_family(
            "Sharma", phone="+14255550102")
        ProgramMembership.objects.create(
            program=self.program, family=self.family)
        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=14))
        self.offer = ShiftOffer.objects.create(
            shift=self.shift, family=self.family)

    def test_offer_accept_button_and_wrong_phone_ignored(self):
        payload = button_payload("offer", "accept", self.offer.id)
        result = handle_button_payload("+14255550199", payload)
        self.assertEqual(result["action"], "ignored_unknown_phone")
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "offered")
        result = handle_button_payload(self.member.phone, payload)
        self.assertEqual(result["action"], "offer_accepted")
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "accepted")

    def test_family_invite_confirm_verifies_phone(self):
        self.member.phone_verified = False
        self.member.save(update_fields=["phone_verified"])
        result = handle_button_payload(
            self.member.phone,
            button_payload("family_invite", "confirm", self.member.id))
        self.assertEqual(result["action"], "family_invite_confirmed")
        self.member.refresh_from_db()
        self.assertTrue(self.member.phone_verified)


class NotificationLogsEndpointTests(AnnalakshmiAPITestCase):
    def test_staff_only_masked_no_code(self):
        from rest_framework.authtoken.models import Token

        from apps.communications.models import NotificationLog

        NotificationLog.objects.create(
            phone="+14255550123", template="annalakshmi_otp",
            body="123456 is your code", payload={"code": "123456"},
            status="failed", error="Meta error 132000")
        url = "/api/v1/admin/notification-logs/?template=annalakshmi_otp"
        self.assertIn(self.client.get(url).status_code, (401, 403))
        plain = make_user("+14255550124", "Plain")
        token, _ = Token.objects.get_or_create(user=plain)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(self.client.get(url).status_code, 403)
        staff = make_user("+14255550125", "Staff", staff=True)
        token, _ = Token.objects.get_or_create(user=staff)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        row = resp.data["logs"][0]
        self.assertEqual(row["phone_masked"], "***0123")
        self.assertEqual(row["error"], "Meta error 132000")
        self.assertNotIn("123456", str(resp.data))


class OTPFailureSurfacingTests(AnnalakshmiAPITestCase):
    @override_settings(WHATSAPP_PROVIDER="cloud",
                       WHATSAPP_ACCESS_TOKEN="",
                       WHATSAPP_PHONE_NUMBER_ID="")
    def test_cloud_unconfigured_otp_502_not_sent_claim(self):
        resp = self.client.post(
            "/api/v1/auth/otp/request/",
            {"phone": "+14255550230"}, format="json")
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.data["code"], "whatsapp_send_failed")
        self.assertNotIn("staging_demo_code", resp.data)
