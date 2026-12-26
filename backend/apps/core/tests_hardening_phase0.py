"""Issue #4 Phase 0: PII log scrubbing + OTP IP/device throttle."""
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.communications.providers import ConsoleProvider
from apps.communications.social import ConsoleSocialProvider
from apps.core.log_scrub import scrub_text
from apps.core.tests import AnnalakshmiAPITestCase


class LogScrubTests(TestCase):
    def test_scrub_text_redacts_pii_and_secrets(self):
        out = scrub_text(
            "call +1 425-555-0100 or a@example.com code=123456 "
            "Authorization: Bearer abc.def")
        for leaked in ("425", "a@example.com", "123456", "abc.def"):
            self.assertNotIn(leaked, out)

    def test_console_whatsapp_log_has_no_phone_or_body(self):
        with self.assertLogs(
                "apps.communications.providers", level="INFO") as logs:
            ConsoleProvider().send(
                "+14255550100", "annalakshmi_otp",
                body="Your code is 123456")
        joined = "\n".join(logs.output)
        self.assertNotIn("4255550100", joined)
        self.assertNotIn("123456", joined)
        self.assertIn("***-***-0100", joined)

    def test_social_dry_run_log_has_no_text_or_tags(self):
        with self.assertLogs(
                "apps.communications.social", level="INFO") as logs:
            ConsoleSocialProvider("facebook").post(
                "Thank you Sharma family", tags=["@sharma"])
        joined = "\n".join(logs.output)
        self.assertNotIn("Sharma", joined)
        self.assertNotIn("@sharma", joined)


@override_settings(OTP_IP_THROTTLE_ENABLED=True,
                   OTP_IP_THROTTLE_LIMIT=100,
                   OTP_IP_PHONE_THROTTLE_LIMIT=2,
                   OTP_DEVICE_THROTTLE_LIMIT=100,
                   OTP_RESEND_COOLDOWN_SECONDS=0)
class OtpThrottleTests(AnnalakshmiAPITestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_ip_phone_throttle_returns_429(self):
        for _ in range(2):
            resp = self.client.post(
                "/api/v1/auth/otp/request/",
                {"phone": "+14255550111"}, format="json")
            self.assertEqual(resp.status_code, 200)
        resp = self.client.post(
            "/api/v1/auth/otp/request/",
            {"phone": "+14255550111"}, format="json")
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["code"], "otp_rate_limited")

    def test_other_phone_not_blocked_by_ip_phone_limit(self):
        for _ in range(2):
            self.client.post("/api/v1/auth/otp/request/",
                             {"phone": "+14255550112"}, format="json")
        resp = self.client.post("/api/v1/auth/otp/request/",
                                {"phone": "+14255550113"}, format="json")
        self.assertEqual(resp.status_code, 200)
