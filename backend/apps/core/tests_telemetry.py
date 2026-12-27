"""Telemetry Phase A tests: scrubbing, allowlist, opt-out, rate
limit, dashboard reconciliation on fictional data, retention."""
from datetime import timedelta

from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import OTPChallenge
from apps.communications.models import NotificationLog
from apps.families.models import Consent
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import Shift, ShiftOffer

from .models import ClientError, RequestStat, TelemetryEvent
from .telemetry import hashed_family_id
from .tests import AnnalakshmiAPITestCase, make_family, make_user

PHONE = "+1 425-555-0199"


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class TelemetryFixture(AnnalakshmiAPITestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("+14255550199", "Fictional Volunteer")
        self.family, self.member = make_family(
            "Fictional Family", phone="+14255550199", user=self.user)
        auth(self.client, self.user)


class ClientErrorIngestTests(TelemetryFixture):
    def test_forced_error_stored_scrubbed_with_build_and_ota(self):
        resp = self.client.post("/api/v1/telemetry/errors/", {
            "error_type": "TypeError",
            "message": f"boom for {PHONE} token=abc123",
            "stack": f"at Home ({PHONE})",
            "screen": "Home", "app_version": "0.1.0",
            "build_number": "6",
            "ota_update_id": "a61eaaba-4633-4cb8-9f09-af9052691533",
            "platform": "ios", "os_version": "26.0",
        }, format="json")
        self.assertEqual(resp.status_code, 202)
        row = ClientError.objects.get()
        self.assertEqual(row.build_number, "6")
        self.assertEqual(
            row.ota_update_id,
            "a61eaaba-4633-4cb8-9f09-af9052691533")
        self.assertNotIn("425", row.message)
        self.assertNotIn("425", row.stack)
        self.assertNotIn("abc123", row.message)
        self.assertEqual(row.hashed_family_id,
                         hashed_family_id(self.family))
        self.assertNotIn(str(self.family.id), row.hashed_family_id)

    def test_phone_shaped_screen_rejected(self):
        resp = self.client.post("/api/v1/telemetry/errors/", {
            "error_type": "TypeError", "screen": PHONE}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(ClientError.objects.count(), 0)

    def test_unauthenticated_rejected(self):
        self.client.credentials()
        resp = self.client.post("/api/v1/telemetry/errors/", {
            "error_type": "TypeError"}, format="json")
        self.assertIn(resp.status_code, (401, 403))


class TelemetryEventIngestTests(TelemetryFixture):
    def test_allowlist_and_property_scrubbing(self):
        resp = self.client.post("/api/v1/telemetry/events/", {
            "app_version": "0.1.0", "build_number": "6",
            "ota_update_id": "ota-xyz", "platform": "ios",
            "events": [
                {"event": "app_open"},
                {"event": "screen_view", "screen": "Home",
                 "properties": {"screen": "Home", "phone": PHONE,
                                "note": "free text"}},
                {"event": "not_allowlisted"},
                {"event": "api_error",
                 "properties": {"endpoint": PHONE, "status": "500"}},
            ]}, format="json")
        self.assertEqual(resp.status_code, 202)
        self.assertEqual(resp.data["accepted"], 2)
        self.assertEqual(resp.data["rejected"], 2)
        stored = TelemetryEvent.objects.get(event="screen_view")
        self.assertEqual(stored.properties, {"screen": "Home"})
        self.assertEqual(stored.build_number, "6")

    def test_opt_out_respected_server_side(self):
        Consent.objects.create(member=self.member,
                               kind=Consent.Kind.DIAGNOSTICS_OFF,
                               granted=True)
        resp = self.client.post("/api/v1/telemetry/events/", {
            "events": [{"event": "app_open"}]}, format="json")
        self.assertEqual(resp.status_code, 202)
        self.assertTrue(resp.data["opted_out"])
        resp = self.client.post("/api/v1/telemetry/errors/", {
            "error_type": "TypeError"}, format="json")
        self.assertTrue(resp.data["opted_out"])
        self.assertEqual(TelemetryEvent.objects.count(), 0)
        self.assertEqual(ClientError.objects.count(), 0)

    @override_settings(TELEMETRY_EVENT_RATE_LIMIT_PER_HOUR=1)
    def test_rate_limit(self):
        body = {"events": [{"event": "app_open"}]}
        self.assertEqual(self.client.post(
            "/api/v1/telemetry/events/", body, format="json").status_code,
            202)
        self.assertEqual(self.client.post(
            "/api/v1/telemetry/events/", body, format="json").status_code,
            429)


class DashboardTests(TelemetryFixture):
    def setUp(self):
        super().setUp()
        self.organizer = make_user("+14255550198", "Fictional Organizer")
        ProgramSupervisor.objects.create(
            program=get_default_program(), user=self.organizer)
        self.shelter = Shelter.objects.create(
            program=get_default_program(), name="Fictional Shelter",
            area="Bothell")
        today = timezone.localdate()
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=today, status=Shift.Status.ASSIGNED)
        other_family, _ = make_family("Other Fictional Family")
        now = timezone.now()
        accepted = ShiftOffer.objects.create(
            shift=self.shift, family=self.family, status="accepted",
            role="cook_delivery", source="organizer",
            responded_at=now)
        ShiftOffer.objects.filter(pk=accepted.pk).update(
            offered_at=now - timedelta(hours=2))
        ShiftOffer.objects.create(
            shift=self.shift, family=other_family, status="declined",
            role="contributor", source="auto",
            terminal_reason="skipped", responded_at=now)
        NotificationLog.objects.create(
            phone="+14255550199", template="invite", status="sent")
        NotificationLog.objects.create(
            phone="+14255550199", template="invite", status="failed")
        OTPChallenge.objects.create(
            phone="+14255550199", code_hash="x",
            expires_at=now + timedelta(minutes=5), consumed_at=now)
        OTPChallenge.objects.create(
            phone="+14255550199", code_hash="y",
            expires_at=now + timedelta(minutes=5))
        TelemetryEvent.objects.create(
            hashed_family_id=hashed_family_id(self.family),
            event="app_open", app_version="0.1.0", build_number="6")
        ClientError.objects.create(
            hashed_family_id=hashed_family_id(self.family),
            error_type="TypeError", screen="Home", build_number="6")
        RequestStat.objects.create(
            bucket_start=now.replace(minute=0, second=0, microsecond=0),
            route="api/v1/shifts/", method="GET", status=200, count=9,
            bucket_le_100=9)
        RequestStat.objects.create(
            bucket_start=now.replace(minute=0, second=0, microsecond=0),
            route="api/v1/shifts/", method="GET", status=500, count=1,
            bucket_le_500=1)

    def test_dashboard_reconciles_fictional_data(self):
        auth(self.client, self.organizer)
        resp = self.client.get("/api/v1/organizer/health-usage/?days=7")
        self.assertEqual(resp.status_code, 200)
        data = resp.data
        self.assertEqual(data["cards"]["js_error_count"], 1)
        self.assertEqual(data["cards"]["crash_free_pct"], 0.0)
        self.assertEqual(data["cards"]["api_5xx_rate"], 0.1)
        self.assertEqual(data["cards"]["invite_accept_rate"], 0.5)
        self.assertEqual(
            data["cards"]["median_time_to_accept_hours"], 2.0)
        self.assertEqual(data["cards"]["host_fill_rate"], 1.0)
        funnel = data["invite_funnel_by_source"]
        self.assertEqual(funnel["organizer"]["accepted"], 1)
        self.assertEqual(funnel["auto"]["skipped"], 1)
        self.assertEqual(data["signup_fill_by_shelter"][0]["signups"], 1)
        self.assertEqual(
            data["health"]["whatsapp_by_template"]["invite"],
            {"sent": 1, "failed": 1, "blocked": 0, "queued": 0, "dev": 0})
        self.assertEqual(data["health"]["otp"]["success_rate"], 0.5)
        self.assertEqual(data["top_js_errors"][0]["error_type"], "TypeError")
        # Aggregates only: no phone anywhere in the payload.
        self.assertNotIn("4255550199", str(data))

    def test_dashboard_shelter_filter_and_volunteer_forbidden(self):
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/organizer/health-usage/?days=30"
            f"&shelter_id={self.shelter.id}")
        self.assertEqual(resp.data["range_days"], 30)
        self.assertEqual(resp.data["signup_count"], 1)
        auth(self.client, self.user)  # plain volunteer
        resp = self.client.get("/api/v1/organizer/health-usage/")
        self.assertEqual(resp.status_code, 403)
        self.client.credentials()
        resp = self.client.get("/api/v1/organizer/health-usage/")
        self.assertIn(resp.status_code, (401, 403))


class RetentionAndMiddlewareTests(TelemetryFixture):
    def test_cleanup_deletes_only_old_rows(self):
        old = timezone.now() - timedelta(days=91)
        err = ClientError.objects.create(error_type="OldError")
        ClientError.objects.filter(pk=err.pk).update(created_at=old)
        ClientError.objects.create(error_type="NewError")
        event = TelemetryEvent.objects.create(event="app_open")
        TelemetryEvent.objects.filter(pk=event.pk).update(created_at=old)
        call_command("cleanup_telemetry")
        self.assertEqual(
            list(ClientError.objects.values_list("error_type", flat=True)),
            ["NewError"])
        self.assertEqual(TelemetryEvent.objects.count(), 0)

    def test_request_stats_middleware_aggregates_route_pattern(self):
        self.client.get("/api/v1/auth/me/")
        stat = RequestStat.objects.get(route__contains="auth/me")
        self.assertEqual(stat.count, 1)
        self.assertEqual(stat.status, 200)
        self.assertNotIn("425", stat.route)
