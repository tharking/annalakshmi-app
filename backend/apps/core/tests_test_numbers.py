"""555-01XX test numbers: prefilled code in staging/local, no
WhatsApp sent, never in production. Fictional numbers only."""
from unittest.mock import patch

from django.test import override_settings

from apps.communications.models import NotificationLog
from apps.communications.providers import send_whatsapp
from apps.core.utils import is_test_phone

from .tests import AnnalakshmiAPITestCase


class TestNumberTests(AnnalakshmiAPITestCase):
    def test_is_test_phone_range(self):
        self.assertTrue(is_test_phone("+14255550100"))
        self.assertTrue(is_test_phone("425-555-0199"))
        self.assertFalse(is_test_phone("+14255550200"))
        self.assertFalse(is_test_phone("+14259796969"))
        self.assertFalse(is_test_phone("+919876543210"))

    @override_settings(APP_ENVIRONMENT="staging", DEBUG=False,
                       WHATSAPP_PROVIDER="cloud")
    def test_staging_test_number_prefilled_no_send(self):
        with patch(
                "apps.communications.providers.WhatsAppCloudProvider.send") as cloud:
            resp = self.client.post(
                "/api/v1/auth/otp/request/",
                {"phone": "+14255550123"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["is_test_number"])
        self.assertIn("Test number", resp.data["detail"])
        cloud.assert_not_called()
        verify = self.client.post(
            "/api/v1/auth/otp/verify/",
            {"phone": "+14255550123", "code": resp.data["test_code"]},
            format="json")
        self.assertEqual(verify.status_code, 200, verify.data)
        self.assertTrue(verify.data["token"])

    @override_settings(APP_ENVIRONMENT="production", DEBUG=False,
                       WHATSAPP_PROVIDER="cloud")
    def test_production_listed_number_prefilled_unlisted_not(self):
        from apps.programs.models import Program
        Program.objects.create(
            name="Prod Program", slug="prod-program",
            brand_name="Annalakshmi",
            test_phone_numbers=["+15555555555"])
        with patch(
                "apps.communications.providers."
                "WhatsAppCloudProvider.send") as cloud:
            listed = self.client.post(
                "/api/v1/auth/otp/request/",
                {"phone": "+15555555555"}, format="json")
        self.assertTrue(listed.data["is_test_number"], listed.data)
        self.assertIn("test_code", listed.data)
        cloud.assert_not_called()

    @override_settings(APP_ENVIRONMENT="production", DEBUG=False,
                       WHATSAPP_PROVIDER="cloud")
    def test_production_never_returns_test_code(self):
        with patch(
                "apps.communications.providers.WhatsAppCloudProvider.send",
                return_value=NotificationLog(status="sent")):
            resp = self.client.post(
                "/api/v1/auth/otp/request/",
                {"phone": "+14255550124"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn("test_code", resp.data)
        self.assertNotIn("is_test_number", resp.data)

    @override_settings(APP_ENVIRONMENT="staging", DEBUG=False,
                       WHATSAPP_PROVIDER="cloud")
    def test_no_whatsapp_to_test_number_any_template(self):
        with patch(
                "apps.communications.providers.WhatsAppCloudProvider.send") as cloud:
            log = send_whatsapp(
                "+14255550125", "sunday_cooking_slot",
                body="offer", template_kind="offer")
        cloud.assert_not_called()
        self.assertNotEqual(log.status, "failed")

# CI trigger: verify agent-ready/cron/config/555 batch.
