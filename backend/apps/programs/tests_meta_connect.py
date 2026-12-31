"""One-tap Meta connect tests: WhatsApp Embedded Signup and Facebook
Login flows with the Graph client mocked at meta_connect._graph_*.

Covered invariants: tokens are encrypted at rest and never appear in
any API response or redirect; connecting never flips *_enabled or
posting_mode; cross-program and non-owner access is 404; bad/expired
state is rejected generically; unconfigured deployments get a 503.
"""
import json
import urllib.parse
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from apps.core.tests import AnnalakshmiAPITestCase, SecureAPIClient, make_user

from .models import (
    ChannelConfigAuditLog,
    MetaConnectSession,
    Program,
    ProgramChannelConfig,
    ProgramSupervisor,
)
from .tests import auth

WA_TOKEN = "wa-system-token-SECRETVALUE"
FB_SHORT_TOKEN = "fb-short-token-SECRETVALUE"
FB_LONG_TOKEN = "fb-long-token-SECRETVALUE"
PAGE_TOKEN = "page-token-SECRETVALUE"
PAGE2_TOKEN = "page2-token-SECRETVALUE"

CONFIGURED = override_settings(
    META_APP_ID="meta-app-123",
    META_APP_SECRET="meta-app-secret",
    META_EMBEDDED_SIGNUP_CONFIG_ID="wa-config-1",
    META_FACEBOOK_LOGIN_CONFIG_ID="fb-config-1",
    META_CONNECT_REDIRECT_URI=(
        "https://api.sewa.example.net/api/v1/meta/connect/callback/"),
    META_CONNECT_APP_RETURN_URL="annalakshmi://meta-connect",
    META_WHATSAPP_REGISTER_PIN="654321",
)


def whatsapp_graph_get(wabas=("waba-1",), calls=None):
    """Fake Graph GET for the WhatsApp flow: code exchange, debug_token
    granular scopes, WABA name, phone numbers."""
    phones = {
        "waba-1": [{"id": "phone-1",
                    "display_phone_number": "+1 425 555 0100",
                    "verified_name": "Annalakshmi Seattle",
                    "status": "CONNECTED"}],
        "waba-2": [{"id": "phone-2",
                    "display_phone_number": "+1 512 555 0100",
                    "verified_name": "Annalakshmi Austin",
                    "status": "CONNECTED"}],
    }

    def fake_get(path, params=None, token=None):
        if calls is not None:
            calls.append(("GET", path, dict(params or {}), token))
        if path == "oauth/access_token":
            # Embedded Signup exchange must NOT send redirect_uri.
            assert "redirect_uri" not in (params or {})
            assert params["client_id"] == "meta-app-123"
            return {"access_token": WA_TOKEN, "token_type": "bearer"}
        if path == "debug_token":
            assert params["input_token"] == WA_TOKEN
            assert params["access_token"] == "meta-app-123|meta-app-secret"
            return {"data": {
                "is_valid": True,
                "granular_scopes": [
                    {"scope": "whatsapp_business_management",
                     "target_ids": list(wabas)},
                    {"scope": "whatsapp_business_messaging",
                     "target_ids": list(wabas)},
                ]}}
        if path in phones:
            return {"id": path, "name": f"WABA {path}"}
        if path.endswith("/phone_numbers"):
            return {"data": phones[path.split("/")[0]]}
        raise AssertionError(f"Unexpected Graph GET {path}")

    return fake_get


def facebook_graph_get(calls=None, pages=None):
    """Fake Graph GET for the Facebook flow: code exchange (with
    redirect_uri), long-lived upgrade, me/accounts."""
    if pages is None:
        pages = [{
            "id": "page-1", "name": "Sewa Annalakshmi",
            "username": "sewa.annalakshmi", "access_token": PAGE_TOKEN,
            "instagram_business_account": {
                "id": "ig-1", "username": "sewa.annalakshmi"},
        }]

    def fake_get(path, params=None, token=None):
        if calls is not None:
            calls.append(("GET", path, dict(params or {}), token))
        if path == "oauth/access_token":
            if params.get("grant_type") == "fb_exchange_token":
                assert params["fb_exchange_token"] == FB_SHORT_TOKEN
                return {"access_token": FB_LONG_TOKEN}
            assert params["redirect_uri"].endswith(
                "/api/v1/meta/connect/callback/")
            return {"access_token": FB_SHORT_TOKEN}
        if path == "me/accounts":
            assert token == FB_LONG_TOKEN
            assert "instagram_business_account" in params["fields"]
            return {"data": pages}
        raise AssertionError(f"Unexpected Graph GET {path}")

    return fake_get


@CONFIGURED
class MetaConnectTests(AnnalakshmiAPITestCase):
    def setUp(self):
        cache.clear()
        self.program = Program.objects.create(
            name="Annalakshmi Seattle", slug="annalakshmi-seattle")
        self.supervisor = make_user("+14255550700", "Supervisor")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.supervisor)
        self.other = Program.objects.create(
            name="Annalakshmi Austin", slug="annalakshmi-austin")
        self.other_supervisor = make_user("+14255550701", "Austin Sup")
        ProgramSupervisor.objects.create(
            program=self.other, user=self.other_supervisor)
        auth(self.client, self.supervisor)
        self.base = f"/api/v1/programs/{self.program.slug}/meta-connect"

    def start(self, channel):
        resp = self.client.post(f"{self.base}/start/",
                                {"channel": channel}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp

    def callback(self, start_resp, code="oauth-code-1"):
        """Hit the public callback as Meta's redirect would (no auth)."""
        query = urllib.parse.parse_qs(urllib.parse.urlparse(
            start_resp.data["authorization_url"]).query)
        anon = SecureAPIClient()
        return anon.get("/api/v1/meta/connect/callback/", {
            "code": code, "state": query["state"][0]})

    def session_url(self, session_id):
        return f"{self.base}/sessions/{session_id}/"

    # -- WhatsApp happy path -------------------------------------------

    def test_whatsapp_start_callback_select_persists_encrypted(self):
        # Pre-existing live settings must survive connecting untouched.
        config = ProgramChannelConfig.objects.create(
            program=self.program, whatsapp_enabled=True,
            posting_mode="live")
        start = self.start("whatsapp")
        self.assertEqual(start.data["channel"], "whatsapp")
        self.assertEqual(start.data["sdk_config"], {
            "app_id": "meta-app-123", "config_id": "wa-config-1",
            "extras": {"sessionInfoVersion": 3}})
        url = start.data["authorization_url"]
        self.assertTrue(url.startswith(
            "https://www.facebook.com/"), url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(query["client_id"], ["meta-app-123"])
        self.assertEqual(query["config_id"], ["wa-config-1"])
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["override_default_response_type"], ["true"])
        self.assertEqual(json.loads(query["extras"][0]),
                         {"sessionInfoVersion": 3})

        posts = []

        def fake_post(path, params=None, token=None, json_body=False):
            posts.append((path, dict(params or {}), token, json_body))
            return {"success": True}

        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=whatsapp_graph_get()), \
                patch("apps.programs.meta_connect._graph_post",
                      side_effect=fake_post):
            resp = self.callback(start)
            self.assertEqual(resp.status_code, 302)
            location = resp["Location"]
            self.assertTrue(location.startswith(
                "annalakshmi://meta-connect?"), location)
            params = urllib.parse.parse_qs(
                urllib.parse.urlparse(location).query)
            self.assertEqual(params["status"], ["assets_pending"])
            self.assertEqual(params["session_id"],
                             [start.data["session_id"]])
            self.assertNotIn("oauth-code-1", location)
            self.assertNotIn(WA_TOKEN, location)

            session_id = start.data["session_id"]
            resp = self.client.get(self.session_url(session_id))
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.data["status"], "assets_pending")
            self.assertEqual(resp.data["assets"]["whatsapp_accounts"], [{
                "waba_id": "waba-1", "name": "WABA waba-1",
                "phone_numbers": [{
                    "id": "phone-1",
                    "display_number": "+1 425 555 0100",
                    "verified_name": "Annalakshmi Seattle",
                    "status": "CONNECTED"}]}])
            self.assertNotIn(WA_TOKEN, resp.content.decode())

            resp = self.client.post(
                f"{self.session_url(session_id)}select/",
                {"waba_id": "waba-1", "phone_number_id": "phone-1"},
                format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
            self.assertEqual(resp.data["status"], "completed")
            self.assertTrue(resp.data["setup"]["webhook_subscribed"])
            self.assertTrue(resp.data["setup"]["phone_registered"])
            self.assertEqual(resp.data["setup"]["notes"], [])
            self.assertNotIn(WA_TOKEN, resp.content.decode())

        # Webhook subscribe + register (JSON, configured PIN) happened.
        self.assertEqual(posts[0][0], "waba-1/subscribed_apps")
        self.assertEqual(posts[0][2], WA_TOKEN)
        self.assertEqual(posts[1][0], "phone-1/register")
        self.assertEqual(posts[1][1], {"messaging_product": "whatsapp",
                                       "pin": "654321"})
        self.assertTrue(posts[1][3])  # json_body

        config.refresh_from_db()
        self.assertEqual(config.whatsapp_business_account_id, "waba-1")
        self.assertEqual(config.whatsapp_phone_number_id, "phone-1")
        self.assertEqual(config.whatsapp_display_number, "+1 425 555 0100")
        self.assertEqual(config.get_secret("whatsapp_access_token"), WA_TOKEN)
        self.assertNotIn(WA_TOKEN, config.whatsapp_access_token_enc)
        # Connecting flipped nothing on or off.
        self.assertTrue(config.whatsapp_enabled)
        self.assertEqual(config.posting_mode, "live")
        self.assertEqual(config.last_updated_by, self.supervisor)
        audit = ChannelConfigAuditLog.objects.get(program=self.program)
        self.assertIn("whatsapp_access_token", audit.changed_fields)
        session = MetaConnectSession.objects.get(pk=session_id)
        self.assertEqual(session.status, "completed")
        self.assertEqual(session.assets_enc, "")
        self.assertIsNotNone(session.completed_at)

    @override_settings(META_WHATSAPP_REGISTER_PIN="")
    def test_whatsapp_select_without_pin_notes_skip_not_fatal(self):
        start = self.start("whatsapp")
        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=whatsapp_graph_get()), \
                patch("apps.programs.meta_connect._graph_post",
                      return_value={"success": True}) as mock_post:
            self.callback(start)
            resp = self.client.post(
                f"{self.session_url(start.data['session_id'])}select/",
                {"waba_id": "waba-1", "phone_number_id": "phone-1"},
                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["setup"]["webhook_subscribed"])
        self.assertFalse(resp.data["setup"]["phone_registered"])
        self.assertTrue(any("registration" in note
                            for note in resp.data["setup"]["notes"]))
        # Only the webhook subscribe was attempted, no register call.
        self.assertEqual(mock_post.call_count, 1)
        config = ProgramChannelConfig.objects.get(program=self.program)
        self.assertEqual(config.whatsapp_phone_number_id, "phone-1")
        self.assertFalse(config.whatsapp_enabled)
        self.assertEqual(config.posting_mode, "dry_run")

    def test_whatsapp_multiple_assets_select_second(self):
        start = self.start("whatsapp")
        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=whatsapp_graph_get(
                       wabas=("waba-1", "waba-2"))), \
                patch("apps.programs.meta_connect._graph_post",
                      return_value={"success": True}):
            self.callback(start)
            resp = self.client.get(
                self.session_url(start.data["session_id"]))
            accounts = resp.data["assets"]["whatsapp_accounts"]
            self.assertEqual([a["waba_id"] for a in accounts],
                             ["waba-1", "waba-2"])
            resp = self.client.post(
                f"{self.session_url(start.data['session_id'])}select/",
                {"waba_id": "waba-2", "phone_number_id": "phone-2"},
                format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
        config = ProgramChannelConfig.objects.get(program=self.program)
        self.assertEqual(config.whatsapp_business_account_id, "waba-2")
        self.assertEqual(config.whatsapp_phone_number_id, "phone-2")
        self.assertEqual(config.whatsapp_display_number, "+1 512 555 0100")

    def test_whatsapp_invalid_selection_rejected_session_stays_open(self):
        start = self.start("whatsapp")
        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=whatsapp_graph_get()):
            self.callback(start)
            resp = self.client.post(
                f"{self.session_url(start.data['session_id'])}select/",
                {"waba_id": "waba-1", "phone_number_id": "phone-999"},
                format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "invalid_selection")
        session = MetaConnectSession.objects.get(pk=start.data["session_id"])
        self.assertEqual(session.status, "assets_pending")
        self.assertFalse(ProgramChannelConfig.objects.filter(
            program=self.program).exists())

    def test_complete_endpoint_js_sdk_path(self):
        start = self.start("whatsapp")
        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=whatsapp_graph_get()):
            resp = self.client.post(f"{self.base}/complete/", {
                "session_id": start.data["session_id"],
                "code": "sdk-code"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "assets_pending")
        self.assertEqual(
            resp.data["assets"]["whatsapp_accounts"][0]["waba_id"],
            "waba-1")
        self.assertNotIn(WA_TOKEN, resp.content.decode())

    # -- Facebook happy path --------------------------------------------

    def test_facebook_callback_select_with_instagram(self):
        start = self.start("facebook")
        self.assertEqual(start.data["sdk_config"]["config_id"],
                         "fb-config-1")
        self.assertEqual(start.data["sdk_config"]["extras"], {})
        query = urllib.parse.parse_qs(urllib.parse.urlparse(
            start.data["authorization_url"]).query)
        self.assertNotIn("extras", query)

        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=facebook_graph_get()):
            resp = self.callback(start)
            self.assertEqual(resp.status_code, 302)
            resp = self.client.get(
                self.session_url(start.data["session_id"]))
            self.assertEqual(resp.data["assets"]["pages"], [{
                "page_id": "page-1", "name": "Sewa Annalakshmi",
                "handle": "sewa.annalakshmi",
                "instagram": {"id": "ig-1",
                              "username": "sewa.annalakshmi"}}])
            for token in (FB_SHORT_TOKEN, FB_LONG_TOKEN, PAGE_TOKEN):
                self.assertNotIn(token, resp.content.decode())
            resp = self.client.post(
                f"{self.session_url(start.data['session_id'])}select/",
                {"page_id": "page-1", "connect_instagram": True},
                format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
            self.assertTrue(resp.data["setup"]["instagram_connected"])
            self.assertNotIn(PAGE_TOKEN, resp.content.decode())

        config = ProgramChannelConfig.objects.get(program=self.program)
        self.assertEqual(config.facebook_page_id, "page-1")
        self.assertEqual(config.facebook_handle, "sewa.annalakshmi")
        self.assertEqual(
            config.get_secret("facebook_page_access_token"), PAGE_TOKEN)
        self.assertNotIn(PAGE_TOKEN, config.facebook_page_access_token_enc)
        self.assertEqual(config.instagram_business_account_id, "ig-1")
        self.assertEqual(config.instagram_handle, "sewa.annalakshmi")
        self.assertEqual(
            config.get_secret("instagram_access_token"), PAGE_TOKEN)
        # Connecting never goes live.
        self.assertFalse(config.facebook_enabled)
        self.assertFalse(config.instagram_enabled)
        self.assertEqual(config.posting_mode, "dry_run")
        audit = ChannelConfigAuditLog.objects.get(program=self.program)
        self.assertIn("instagram_access_token", audit.changed_fields)

    def test_facebook_multiple_pages_select_without_instagram(self):
        pages = [
            {"id": "page-1", "name": "Page One", "username": "one",
             "access_token": PAGE_TOKEN,
             "instagram_business_account": {"id": "ig-1",
                                            "username": "one"}},
            {"id": "page-2", "name": "Page Two", "username": "two",
             "access_token": PAGE2_TOKEN},
        ]
        start = self.start("facebook")
        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=facebook_graph_get(pages=pages)):
            self.callback(start)
            resp = self.client.post(
                f"{self.session_url(start.data['session_id'])}select/",
                {"page_id": "page-2", "connect_instagram": False},
                format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
        config = ProgramChannelConfig.objects.get(program=self.program)
        self.assertEqual(config.facebook_page_id, "page-2")
        self.assertEqual(
            config.get_secret("facebook_page_access_token"), PAGE2_TOKEN)
        self.assertEqual(config.instagram_business_account_id, "")
        self.assertFalse(config.secret_configured("instagram_access_token"))

    # -- Isolation, state validation, expiry ----------------------------

    def test_wrong_program_supervisor_gets_404(self):
        start = self.start("whatsapp")
        auth(self.client, self.other_supervisor)
        for method, url, data in (
                ("get", f"{self.base}/status/", None),
                ("post", f"{self.base}/start/", {"channel": "whatsapp"}),
                ("get", self.session_url(start.data["session_id"]), None),
                ("post", f"{self.base}/disconnect/",
                 {"channel": "whatsapp"})):
            resp = getattr(self.client, method)(
                url, data, format="json") if data else getattr(
                    self.client, method)(url)
            self.assertEqual(resp.status_code, 404, (method, url))

    def test_session_visible_only_to_owner(self):
        start = self.start("whatsapp")
        peer = make_user("+14255550702", "Peer Supervisor")
        ProgramSupervisor.objects.create(program=self.program, user=peer)
        auth(self.client, peer)
        resp = self.client.get(self.session_url(start.data["session_id"]))
        self.assertEqual(resp.status_code, 404)

    def test_bad_state_rejected_generically(self):
        start = self.start("whatsapp")
        anon = SecureAPIClient()
        with patch("apps.programs.meta_connect._graph_get") as mock_get:
            resp = anon.get("/api/v1/meta/connect/callback/", {
                "code": "oauth-code-1", "state": "tampered-state"})
        self.assertEqual(resp.status_code, 302)
        params = urllib.parse.parse_qs(
            urllib.parse.urlparse(resp["Location"]).query)
        self.assertEqual(params["status"], ["error"])
        self.assertEqual(params["code"], ["invalid_state"])
        self.assertNotIn("session_id", params)
        self.assertNotIn("oauth-code-1", resp["Location"])
        mock_get.assert_not_called()
        session = MetaConnectSession.objects.get(pk=start.data["session_id"])
        self.assertEqual(session.status, "pending_auth")

    def test_expired_session_rejected_and_assets_wiped(self):
        start = self.start("whatsapp")
        session = MetaConnectSession.objects.get(pk=start.data["session_id"])
        session.expires_at = timezone.now() - timedelta(minutes=1)
        session.save(update_fields=["expires_at"])
        with patch("apps.programs.meta_connect._graph_get") as mock_get:
            resp = self.callback(start)
        params = urllib.parse.parse_qs(
            urllib.parse.urlparse(resp["Location"]).query)
        self.assertEqual(params["status"], ["error"])
        self.assertEqual(params["code"], ["session_expired"])
        mock_get.assert_not_called()
        session.refresh_from_db()
        self.assertEqual(session.status, "expired")
        self.assertEqual(session.assets_enc, "")

    def test_authorization_denied_marks_failed(self):
        start = self.start("facebook")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(
            start.data["authorization_url"]).query)
        anon = SecureAPIClient()
        resp = anon.get("/api/v1/meta/connect/callback/", {
            "error": "access_denied", "state": query["state"][0]})
        params = urllib.parse.parse_qs(
            urllib.parse.urlparse(resp["Location"]).query)
        self.assertEqual(params["code"], ["authorization_denied"])
        session = MetaConnectSession.objects.get(pk=start.data["session_id"])
        self.assertEqual(session.status, "failed")
        self.assertEqual(session.error_code, "authorization_denied")

    # -- Disconnect / status ---------------------------------------------

    def _connected_config(self):
        config = ProgramChannelConfig.objects.create(
            program=self.program, whatsapp_enabled=True,
            whatsapp_phone_number_id="phone-1",
            whatsapp_business_account_id="waba-1",
            whatsapp_display_number="+1 425 555 0100",
            facebook_enabled=True, facebook_page_id="page-1",
            facebook_handle="sewa.annalakshmi",
            instagram_enabled=True, instagram_business_account_id="ig-1",
            instagram_handle="sewa.annalakshmi", posting_mode="live")
        config.set_secret("whatsapp_access_token", WA_TOKEN)
        config.set_secret("facebook_page_access_token", PAGE_TOKEN)
        config.set_secret("instagram_access_token", PAGE_TOKEN)
        config.save()
        return config

    def test_disconnect_clears_secrets_and_disables(self):
        config = self._connected_config()
        with patch("apps.programs.meta_connect._graph_delete",
                   return_value={"success": True}) as mock_delete:
            resp = self.client.post(f"{self.base}/disconnect/", {
                "channel": "whatsapp", "revoke": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        mock_delete.assert_called_once_with(
            "me/permissions", token=WA_TOKEN)
        self.assertFalse(resp.data["whatsapp"]["connected"])
        self.assertFalse(resp.data["whatsapp"]["token_configured"])
        config.refresh_from_db()
        self.assertFalse(config.whatsapp_enabled)
        self.assertEqual(config.whatsapp_phone_number_id, "")
        self.assertEqual(config.whatsapp_business_account_id, "")
        self.assertEqual(config.whatsapp_display_number, "")
        self.assertEqual(config.whatsapp_access_token_enc, "")
        self.assertEqual(config.get_secret("whatsapp_access_token"), "")
        # Other channels and posting_mode untouched.
        self.assertTrue(config.facebook_enabled)
        self.assertEqual(config.facebook_page_id, "page-1")
        self.assertEqual(config.posting_mode, "live")
        audit = ChannelConfigAuditLog.objects.get(program=self.program)
        self.assertIn("whatsapp_access_token", audit.changed_fields)

        # Facebook disconnect leaves Instagram connected.
        resp = self.client.post(f"{self.base}/disconnect/",
                                {"channel": "facebook"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data["instagram"]["connected"])
        config.refresh_from_db()
        self.assertEqual(config.facebook_page_id, "")
        self.assertEqual(config.instagram_business_account_id, "ig-1")

    def test_status_masked_and_health_without_tokens(self):
        self._connected_config()
        resp = self.client.get(f"{self.base}/status/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["configured"],
                         {"whatsapp": True, "facebook": True})
        self.assertTrue(resp.data["whatsapp"]["connected"])
        self.assertEqual(resp.data["whatsapp"]["display_number"],
                         "+1 425 555 0100")
        self.assertTrue(
            resp.data["whatsapp"]["phone_number_id_masked"].endswith("ne-1")
            or resp.data["whatsapp"]["phone_number_id_masked"]
            .endswith("e-1"))
        self.assertNotEqual(
            resp.data["facebook"]["page_id_masked"], "page-1")
        self.assertIsNone(resp.data["whatsapp"]["health"])
        for token in (WA_TOKEN, PAGE_TOKEN):
            self.assertNotIn(token, resp.content.decode())

        def fake_debug(path, params=None, token=None):
            assert path == "debug_token"
            return {"data": {"is_valid": True, "expires_at": 0,
                             "scopes": ["whatsapp_business_messaging"]}}

        with patch("apps.programs.meta_connect._graph_get",
                   side_effect=fake_debug):
            resp = self.client.get(f"{self.base}/status/", {"health": "1"})
        health = resp.data["whatsapp"]["health"]
        self.assertTrue(health["valid"])
        self.assertIsNone(health["expires_at"])  # 0 = never expires
        self.assertEqual(health["scopes"], ["whatsapp_business_messaging"])
        self.assertNotIn(WA_TOKEN, resp.content.decode())

    def test_start_rate_limited(self):
        for _ in range(10):
            self.start("whatsapp")
        resp = self.client.post(f"{self.base}/start/",
                                {"channel": "whatsapp"}, format="json")
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["code"], "rate_limited")


@override_settings(META_APP_ID="", META_APP_SECRET="",
                   WHATSAPP_APP_SECRET="",
                   META_EMBEDDED_SIGNUP_CONFIG_ID="",
                   META_FACEBOOK_LOGIN_CONFIG_ID="")
class MetaConnectUnconfiguredTests(AnnalakshmiAPITestCase):
    def setUp(self):
        cache.clear()
        self.program = Program.objects.create(
            name="Annalakshmi Seattle", slug="annalakshmi-seattle")
        self.supervisor = make_user("+14255550710", "Supervisor")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.supervisor)
        auth(self.client, self.supervisor)
        self.base = f"/api/v1/programs/{self.program.slug}/meta-connect"

    def test_start_503_and_status_unconfigured(self):
        for channel in ("whatsapp", "facebook"):
            resp = self.client.post(f"{self.base}/start/",
                                    {"channel": channel}, format="json")
            self.assertEqual(resp.status_code, 503)
            self.assertEqual(resp.data["code"],
                             "meta_connect_not_configured")
        resp = self.client.get(f"{self.base}/status/")
        self.assertEqual(resp.data["configured"],
                         {"whatsapp": False, "facebook": False})
        self.assertFalse(MetaConnectSession.objects.exists())


class MetaConnectProductionConfigTests(AnnalakshmiAPITestCase):
    def _prod_cfg(self, **overrides):
        cfg = {
            "SECRET_KEY": "x" * 50, "DEBUG": False,
            "ALLOWED_HOSTS": ["api.sewa.example.net"],
            "PUBLIC_BASE_URL": "https://api.sewa.example.net",
            "PUBLIC_SIGNUP_URL": "https://join.sewa.example.net/signup",
            "DATABASE_CONFIGURED": True,
            "WHATSAPP_PROVIDER": "cloud",
            "WHATSAPP_ACCESS_TOKEN": "token",
            "WHATSAPP_PHONE_NUMBER_ID": "123",
            "WHATSAPP_OTP_TEMPLATE": "otp",
            "WHATSAPP_OFFER_TEMPLATE": "offer",
            "WHATSAPP_REMINDER_1MONTH_TEMPLATE": "r1",
            "WHATSAPP_REMINDER_1WEEK_TEMPLATE": "r2",
            "MEDIA_STORAGE_BACKEND": "s3",
            "AWS_STORAGE_BUCKET_NAME": "annalakshmi-prod",
            "AWS_ACCESS_KEY_ID": "key12345",
            "AWS_SECRET_ACCESS_KEY": "secret12345",
            "PROGRAM_SECRETS_ENCRYPTION_KEY": "encryption-key-123",
            "WHATSAPP_WEBHOOK_VERIFY_TOKEN": "verify-token-123",
            "WHATSAPP_APP_SECRET": "app-secret-123",
            "WHATSAPP_BUSINESS_ACCOUNT_ID": "123456789",
            "CORS_ALLOWED_ORIGINS": ["https://join.sewa.example.net"],
            "CSRF_TRUSTED_ORIGINS": ["https://api.sewa.example.net"],
            "SECURE_SSL_REDIRECT": True, "SECURE_HSTS_SECONDS": 31536000,
            "SESSION_COOKIE_SECURE": True, "CSRF_COOKIE_SECURE": True,
            "SOCIAL_POSTING_ENABLED": False,
            "SOCIAL_POSTING_MODE": "dry_run",
            "FACEBOOK_POSTING_ENABLED": False,
            "INSTAGRAM_POSTING_ENABLED": False,
        }
        cfg.update(overrides)
        return cfg

    def test_half_configured_meta_connect_blocks_production(self):
        from config.settings import production_config_errors

        errors = production_config_errors(self._prod_cfg(
            META_APP_ID="app-1", META_APP_SECRET="",
            WHATSAPP_APP_SECRET="",
            META_CONNECT_REDIRECT_URI="http://api.sewa.example.net/cb/"))
        joined = " ".join(errors)
        self.assertIn("META_APP_SECRET", joined)
        self.assertIn("META_CONNECT_REDIRECT_URI", joined)

    def test_fully_configured_meta_connect_passes(self):
        from config.settings import production_config_errors

        errors = production_config_errors(self._prod_cfg(
            META_APP_ID="app-1",
            META_EMBEDDED_SIGNUP_CONFIG_ID="wa-config",
            META_FACEBOOK_LOGIN_CONFIG_ID="fb-config",
            WHATSAPP_APP_SECRET="fallback-secret",
            META_CONNECT_REDIRECT_URI=(
                "https://api.sewa.example.net"
                "/api/v1/meta/connect/callback/")))
        self.assertEqual(errors, [])
