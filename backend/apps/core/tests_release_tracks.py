"""Alpha/beta/production release tracks: beta invite gate,
app-config, production-grade beta validation helpers."""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.release import beta_allowlisted, beta_gate_error, release_track
from apps.core.utils import is_test_number
from apps.programs.access import beta_add, beta_remove
from apps.programs.models import Program

User = get_user_model()


class ReleaseTrackTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.program = Program.objects.create(
            name="Annalakshmi", slug="annalakshmi")
        self.organizer = User.objects.create_user(
            phone="+14255550101", name="Organizer")

    def test_track_mapping(self):
        for env, track in [("local", "local"), ("staging", "alpha"),
                           ("alpha", "alpha"), ("beta", "beta"),
                           ("production", "production")]:
            with override_settings(APP_ENVIRONMENT=env):
                self.assertEqual(release_track(), track)

    @override_settings(APP_ENVIRONMENT="beta",
                       BETA_ALLOWLIST_PHONES=["+14255550102"])
    def test_beta_gate_env_allowlist_and_refusal(self):
        self.assertIsNone(beta_gate_error("+14255550102", self.program))
        gate = beta_gate_error("+14255550103", self.program)
        self.assertEqual(gate[1], "beta_not_invited")
        resp = self.client.post("/api/v1/auth/otp/request/",
                                {"phone": "+14255550103"}, format="json",
                                secure=True)
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["code"], "beta_not_invited")

    @override_settings(APP_ENVIRONMENT="beta", BETA_ALLOWLIST_PHONES=[])
    def test_beta_program_allowlist_add_remove_audit(self):
        self.assertFalse(beta_allowlisted("+14255550104", self.program))
        beta_add(self.program, self.organizer, "4255550104")
        self.assertTrue(beta_allowlisted("+14255550104", self.program))
        self.assertTrue(self.program.access_audit.filter(
            action="beta_added").exists())
        beta_remove(self.program, self.organizer, "+14255550104")
        self.assertFalse(beta_allowlisted("+14255550104", self.program))

    @override_settings(APP_ENVIRONMENT="production",
                       BETA_ALLOWLIST_PHONES=[])
    def test_production_open_no_gate(self):
        self.assertIsNone(beta_gate_error("+14255550105", self.program))

    @override_settings(APP_ENVIRONMENT="staging",
                       BETA_ALLOWLIST_PHONES=[])
    def test_alpha_no_gate(self):
        self.assertIsNone(beta_gate_error("+14255550105", self.program))

    @override_settings(APP_ENVIRONMENT="beta", DEBUG=False)
    def test_beta_pattern_test_numbers_dead(self):
        self.assertFalse(is_test_number("+14255550199", self.program))

    @override_settings(APP_ENVIRONMENT="beta",
                       MIN_SUPPORTED_APP_VERSION="0.2.0",
                       LATEST_APP_VERSION="0.3.0",
                       FEATURE_PROFILE_PICTURE=False)
    def test_app_config_payload(self):
        resp = self.client.get("/api/v1/app-config/", secure=True)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["release_track"], "beta")
        self.assertTrue(data["beta_invite_only"])
        self.assertEqual(data["min_supported_app_version"], "0.2.0")
        self.assertFalse(data["feature_flags"]["profile_picture"])
        self.assertTrue(data["force_update_enabled"])
        self.assertEqual(data["min_android_version_code"], 5)
        self.assertEqual(data["min_ios_build_number"], 9)
        self.assertEqual(data["latest_android_version_code"], 5)
        self.assertEqual(data["latest_ios_build_number"], 9)
        self.assertEqual(data["force_update_after"], "2027-01-04")
        self.assertIn("play.google.com", data["android_update_url"])
        self.assertIn("itms-beta://", data["ios_update_url"])

    @override_settings(FORCE_UPDATE_ENABLED=False,
                       MIN_ANDROID_VERSION_CODE=7,
                       FORCE_UPDATE_AFTER="2027-02-01")
    def test_app_config_force_update_kill_switch(self):
        resp = self.client.get("/api/v1/app-config/", secure=True)
        data = resp.json()
        self.assertFalse(data["force_update_enabled"])
        self.assertEqual(data["min_android_version_code"], 7)
        self.assertEqual(data["force_update_after"], "2027-02-01")
