"""Backend test suite: OTP, privacy, scheduling, awards, imports, contract."""
from datetime import date, timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import OTPChallenge, User
from apps.accounts.services import OTPError, request_otp, verify_otp
from apps.families.models import Family, FamilyMember
from apps.imports.services import approve_import, create_import
from apps.recognition.services import award_rankings
from apps.shelters.models import Shelter
from apps.shifts.models import CookingParty, ServiceRecord, Shift, ShiftOffer
from apps.shifts.services import (
    accept_offer,
    decline_offer,
    fix_non_sunday_shifts,
    generate_shifts,
    next_sundays,
    rank_families,
)


class SecureAPIClient(APIClient):
    """Test client that speaks HTTPS by default, like production.

    With DJANGO_DEBUG=false (as in CI) settings enable SECURE_SSL_REDIRECT,
    so plain-HTTP test requests all 301 to HTTPS and never reach the views.
    Defaulting to secure requests keeps the suite green under both debug
    and production-like settings without weakening the redirect itself;
    pass secure=False explicitly to test the redirect.
    """

    def generic(self, method, path, data="",
                content_type="application/octet-stream", secure=True, **extra):
        return super().generic(method, path, data, content_type, secure, **extra)


class AnnalakshmiAPITestCase(APITestCase):
    client_class = SecureAPIClient


def make_user(phone, name="Test", staff=False):
    return User.objects.create_user(phone=phone, name=name, is_staff=staff)


def join_program(family, program=None):
    """Explicit volunteer membership (volunteer != login/family)."""
    from apps.programs.models import ProgramMembership, get_default_program

    return ProgramMembership.objects.create(
        program=program or get_default_program(), family=family)


def make_family(name, phone=None, user=None, address="1 Private Ln"):
    fam = Family.objects.create(name=name, home_address=address)
    member = FamilyMember.objects.create(
        family=fam, user=user, name=f"{name} Parent", relationship="self",
        phone=phone or "", is_primary=True, phone_verified=bool(user))
    return fam, member


class OTPTests(AnnalakshmiAPITestCase):
    @override_settings(DEBUG=True)
    def test_request_verify_creates_user_and_token(self):
        resp = self.client.post("/api/v1/auth/otp/request/", {"phone": "425-555-0100"},
                                format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("dev_code", resp.data)  # DEBUG explicitly on for this test
        resp2 = self.client.post("/api/v1/auth/otp/verify/",
                                 {"phone": "+14255550100", "code": resp.data["dev_code"]},
                                 format="json")
        self.assertEqual(resp2.status_code, 200)
        self.assertTrue(resp2.data["is_new_user"])
        self.assertTrue(resp2.data["token"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {resp2.data['token']}")
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.data["phone"], "+14255550100")

    def test_code_is_hashed_and_single_use(self):
        challenge, code = request_otp("+14255550101")
        self.assertNotEqual(challenge.code_hash, code)
        verify_otp("+14255550101", code)
        with self.assertRaises(OTPError):
            verify_otp("+14255550101", code)

    def test_wrong_code_attempt_limit(self):
        request_otp("+14255550102")
        for _ in range(5):
            with self.assertRaises(OTPError):
                verify_otp("+14255550102", "000000-wrong"[:6])
        with self.assertRaises(OTPError) as ctx:
            verify_otp("+14255550102", "123456")
        self.assertIn("Too many", ctx.exception.message)

    def test_expired_code_rejected(self):
        challenge, code = request_otp("+14255550103")
        OTPChallenge.objects.filter(pk=challenge.pk).update(
            expires_at=timezone.now() - timedelta(minutes=1))
        with self.assertRaises(OTPError):
            verify_otp("+14255550103", code)

    def test_resend_cooldown(self):
        request_otp("+14255550104")
        with self.assertRaises(OTPError) as ctx:
            request_otp("+14255550104")
        self.assertEqual(ctx.exception.status, 429)

    @override_settings(DEBUG=False)
    def test_no_dev_code_outside_debug(self):
        resp = self.client.post("/api/v1/auth/otp/request/", {"phone": "+14255550105"},
                                format="json")
        self.assertNotIn("dev_code", resp.data)

    @override_settings(DEBUG=False, APP_ENVIRONMENT="staging",
                       WHATSAPP_PROVIDER="console")
    def test_staging_code_shown_for_any_number(self):
        # Kamal Dec 20, 2026: while WhatsApp is not connected, staging
        # shows/prefills the code for every user, not just demo numbers.
        for phone in ("+15550100002", "+14255550199"):
            resp = self.client.post("/api/v1/auth/otp/request/",
                                    {"phone": phone}, format="json")
            self.assertEqual(resp.status_code, 200)
            self.assertIn("staging_demo_code", resp.data)
            self.assertNotIn("dev_code", resp.data)
            # The returned code actually signs that number in.
            resp2 = self.client.post(
                "/api/v1/auth/otp/verify/",
                {"phone": phone, "code": resp.data["staging_demo_code"]},
                format="json")
            self.assertEqual(resp2.status_code, 200)

    @override_settings(DEBUG=False, APP_ENVIRONMENT="staging",
                       WHATSAPP_PROVIDER="cloud",
                       WHATSAPP_ACCESS_TOKEN="test-token",
                       WHATSAPP_PHONE_NUMBER_ID="12345")
    def test_no_staging_code_when_cloud_provider(self):
        # Cloud provider configured: code goes only on WhatsApp,
        # never in the API response, and copy says so. Meta call is
        # mocked; nothing real is sent.
        import io
        import json as _json
        from unittest.mock import patch

        fake = io.BytesIO(_json.dumps(
            {"messages": [{"id": "wamid.test"}]}).encode())
        fake.__enter__ = lambda *_: fake
        fake.__exit__ = lambda *_: False
        with patch("urllib.request.urlopen", return_value=fake):
            resp = self.client.post("/api/v1/auth/otp/request/",
                                    {"phone": "+14255550298"},
                                    format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("staging_demo_code", resp.data)
        self.assertNotIn("dev_code", resp.data)
        self.assertEqual(resp.data["detail"], "Code sent on WhatsApp.")

    @override_settings(DEBUG=False, APP_ENVIRONMENT="production")
    def test_no_staging_code_in_production_for_any_number(self):
        for phone in ("+15550100002", "+14255550199"):
            resp = self.client.post("/api/v1/auth/otp/request/",
                                    {"phone": phone}, format="json")
            self.assertNotIn("staging_demo_code", resp.data)
            self.assertNotIn("dev_code", resp.data)

    @override_settings(DEBUG=False, APP_ENVIRONMENT="local")
    def test_no_staging_code_in_local_without_debug(self):
        resp = self.client.post("/api/v1/auth/otp/request/",
                                {"phone": "+14255550199"}, format="json")
        self.assertNotIn("staging_demo_code", resp.data)
        self.assertNotIn("dev_code", resp.data)


class FamilyPrivacyTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.user = make_user("+14255550200", "Asha")
        self.family, self.member = make_family(
            "Demo Test Family", phone="+14255550200", user=self.user)
        self.member.instagram_id = "@asha.example"
        self.member.save()
        self.child = FamilyMember.objects.create(
            family=self.family, name="Kid", relationship="child",
            is_minor_override=True)
        self.other = make_user("+14255550201", "Other")
        make_family("Other Family", phone="+14255550201", user=self.other)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_own_family_full_detail(self):
        self.auth(self.user)
        resp = self.client.get("/api/v1/families/me/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["home_address"], "1 Private Ln")
        names = {m["name"]: m for m in resp.data["members"]}
        self.assertNotIn("instagram_id", names["Demo Test Family Parent"])
        self.assertTrue(names["Kid"]["is_minor"])

    def test_other_volunteer_never_sees_private_fields(self):
        # Parties/offers expose families only via PublicFamilySerializer.
        CookingParty.objects.create(
            host_family=self.family, title="Cook", date=timezone.localdate() + timedelta(7),
            address="1 Private Ln")
        self.auth(self.other)
        resp = self.client.get("/api/v1/parties/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, [])  # cook-together folded
        blob = str(resp.data)
        for secret in ["@asha.example", "+14255550200", "1 Private Ln"]:
            self.assertNotIn(secret, blob)

    def test_cook_together_join_removed(self):
        party = CookingParty.objects.create(
            host_family=self.family, title="Cook",
            date=timezone.localdate() + timedelta(7),
            address="1 Private Ln")
        self.auth(self.other)
        resp = self.client.post(
            f"/api/v1/parties/{party.id}/join-requests/",
            {"guest_count": 2}, format="json")
        self.assertEqual(resp.status_code, 410)
        self.assertEqual(resp.data["code"], "cook_together_removed")

    def test_minor_cannot_be_invited_and_optouts_forced_on(self):
        self.auth(self.user)
        resp = self.client.post(
            f"/api/v1/families/me/members/{self.child.id}/invite/", {}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.patch(
            f"/api/v1/families/me/members/{self.child.id}/",
            {"consents": {"hide_phone": False, "no_tagging": False,
                          "birthday": True, "photo": True}},
            format="json")
        self.assertEqual(resp.status_code, 200)
        kinds = {c["kind"]: c["granted"] for c in resp.data["consents"]}
        # Minors always opted out; old kinds ignored.
        self.assertEqual(kinds, {"hide_phone": True, "no_tagging": True})

    def test_create_family_and_member_flow(self):
        solo = make_user("+14255550299", "Solo")
        self.auth(solo)
        # Legacy city/area/contact_email from old clients are
        # ignored, never stored or echoed back.
        resp = self.client.post("/api/v1/families/",
                                {"name": "New Family", "area": "Bothell",
                                 "city": "Bothell",
                                 "contact_email": "new@example.org"},
                                format="json")
        self.assertEqual(resp.status_code, 201)
        for removed in ("city", "area", "contact_email"):
            self.assertNotIn(removed, resp.data)
        self.assertEqual(len(resp.data["members"]), 1)  # primary auto-created
        resp = self.client.post("/api/v1/families/me/members/",
                                {"is_minor_override": False, "name": "Partner",
                                 "relationship": "spouse",
                                 "phone": "425-555-0298"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["phone"], "+14255550298")


class SchedulingTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.shelter = Shelter.objects.create(name="Porchlight", area="Seattle",
                                              city="Seattle")
        self.today = timezone.localdate()

    def test_next_sundays_are_sundays(self):
        for d in next_sundays(date(2026, 12, 19), 4):  # a Saturday
            self.assertEqual(d.weekday(), 6)

    def test_generate_shifts_idempotent(self):
        first = generate_shifts(self.shelter, weeks=4)
        second = generate_shifts(self.shelter, weeks=4)
        self.assertEqual(len(first), 4)
        self.assertEqual(len(second), 0)
        self.assertEqual(Shift.objects.filter(shelter=self.shelter).count(), 4)
        self.assertTrue(all(s.date.weekday() == 6 and s.date >= self.today
                            for s in first))

    def test_fix_non_sunday_shifts_moves_saturday_to_sunday(self):
        saturday = next_sundays(self.today, 1)[0] - timedelta(days=1)
        if saturday < self.today:  # today is Sunday; use next Saturday
            saturday += timedelta(days=7)
        stray = Shift.objects.create(shelter=self.shelter, date=saturday)
        past = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=3))
        result = fix_non_sunday_shifts([self.shelter], today=self.today)
        self.assertEqual(result["moved"], 1)
        stray.refresh_from_db()
        self.assertEqual(stray.date.weekday(), 6)
        self.assertEqual(stray.date, saturday + timedelta(days=1))
        past.refresh_from_db()  # history untouched
        self.assertEqual(past.date, self.today - timedelta(days=3))
        # Idempotent.
        self.assertEqual(
            fix_non_sunday_shifts([self.shelter], today=self.today),
            {"moved": 0, "deleted": 0, "skipped": 0})

    def test_fix_demo_shift_dates_refuses_production(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        with override_settings(APP_ENVIRONMENT="production"):
            with self.assertRaises(CommandError):
                call_command("fix_demo_shift_dates")

    def test_ranking_prefers_least_served(self):
        busy, _ = make_family("Busy Family")
        fresh, _ = make_family("Fresh Family")
        far, _ = make_family("Other Family")
        for fam in (busy, fresh, far):
            join_program(fam, self.shelter.program)
        for i in range(3):
            ServiceRecord.objects.create(
                family=busy, shelter=self.shelter,
                service_date=self.today - timedelta(days=30 * (i + 1)),
                kind=ServiceRecord.Kind.COOK_DELIVERY)
        ranked = rank_families(shelter=self.shelter)
        names = [r["family"].name for r in ranked]
        self.assertEqual(names[0], "Fresh Family")       # never served
        self.assertLess(names.index("Other Family"), names.index("Busy Family"))
        self.assertTrue(all(r["reasons"] for r in ranked))
        # No family-location signal in ranking any more.
        self.assertFalse(any("same area" in reason
                             for r in ranked for reason in r["reasons"]))

    def test_decline_no_cooldown_penalty(self):
        # Phase 2 deleted the decline cooldown / ranking penalty:
        # decline is terminal for that Signup only.
        fam, _ = make_family("Decliner")
        other, _ = make_family("Other")
        join_program(fam, self.shelter.program)
        join_program(other, self.shelter.program)
        shift = Shift.objects.create(shelter=self.shelter,
                                     date=self.today + timedelta(days=7))
        offer = ShiftOffer.objects.create(shift=shift, family=fam)
        decline_offer(offer, "away")
        ranked = {r["family"].name: r for r in rank_families(shelter=self.shelter)}
        self.assertEqual(ranked["Decliner"]["score"],
                         ranked["Other"]["score"])

    def test_decline_returns_three_alternates_via_api(self):
        user = make_user("+14255550300")
        fam, _ = make_family("Offer Family", phone="+14255550300", user=user)
        generate_shifts(self.shelter, weeks=6)
        first = Shift.objects.order_by("date").first()
        offer = ShiftOffer.objects.create(shift=first, family=fam)
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(f"/api/v1/offers/{offer.id}/decline/",
                                {"reason": "travel"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["alternates"]), 3)
        # Choose one alternate -> accepted + delivery run exists.
        alt_id = resp.data["alternates"][0]["id"]
        resp = self.client.post(f"/api/v1/offers/{offer.id}/choose-alternate/",
                                {"shift_id": alt_id}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["status"], "accepted")
        runs = self.client.get("/api/v1/delivery-runs/mine/")
        self.assertEqual(len(runs.data), 1)

    def test_accept_creates_delivery_and_completion_records_service(self):
        fam, _ = make_family("Cook Family")
        shift = Shift.objects.create(shelter=self.shelter,
                                     date=self.today + timedelta(days=7))
        offer = ShiftOffer.objects.create(shift=shift, family=fam)
        accept_offer(offer)
        self.assertTrue(hasattr(shift, "delivery_run"))
        from apps.shifts.services import complete_delivery
        # Delivery completes on/after the Signup date (#141).
        Shift.objects.filter(pk=shift.pk).update(date=self.today)
        shift.refresh_from_db()
        complete_delivery(shift.delivery_run, meals=55)
        record = ServiceRecord.objects.get(family=fam)
        self.assertEqual(record.meals_served, 55)
        self.assertEqual(Shift.objects.get(pk=shift.pk).status,
                         Shift.Status.WAITING_FOR_PICS)


class AwardTests(AnnalakshmiAPITestCase):
    def test_top5_platinum_next10_gold_rest_silver(self):
        shelter = Shelter.objects.create(name="Sophia's Way", area="Bellevue")
        today = timezone.localdate()
        for i in range(18):
            fam, _ = make_family(f"Award Family {i:02d}")
            # Family 00: 18 services ... family 17: 1 service (distinct counts).
            for j in range(18 - i):
                ServiceRecord.objects.create(
                    family=fam, shelter=shelter,
                    service_date=today - timedelta(days=j * 10 + 1),
                    kind=(ServiceRecord.Kind.COOKING_PARTY_JOIN if j == 0
                          else ServiceRecord.Kind.COOK_DELIVERY))
        # Old service outside the rolling window must not count.
        old_fam = Family.objects.get(name="Award Family 17")
        ServiceRecord.objects.create(
            family=old_fam, shelter=shelter, service_date=today - timedelta(days=400),
            kind=ServiceRecord.Kind.IMPORTED)
        rankings = award_rankings(shelter=shelter)
        tiers = [r["tier"] for r in rankings]
        self.assertEqual(tiers[:5], ["platinum"] * 5)
        self.assertEqual(tiers[5:15], ["gold"] * 10)
        self.assertEqual(tiers[15:], ["silver"] * 3)
        self.assertEqual(rankings[0]["family_name"], "Award Family 00")
        self.assertEqual(rankings[-1]["services_last_12m"], 1)

    def test_awards_endpoint_public(self):
        resp = self.client.get("/api/v1/awards/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("awards", resp.data)


class ImportTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.coordinator = make_user("+14255550400", "Coord", staff=True)
        self.shelter = Shelter.objects.create(name="Auburn Shelter", area="South King")
        self.family, _ = make_family("Import Family", phone="+14255550401")
        ServiceRecord.objects.create(
            family=self.family, shelter=self.shelter, service_date=date(2026, 1, 4),
            kind=ServiceRecord.Kind.COOK_DELIVERY)

    def test_match_duplicate_conflict_and_approve(self):
        rows = [
            {"date": "2026-02-01", "shelter": "Auburn Shelter",
             "family": "Import Family", "meals": "50"},                      # matched
            {"date": "2026-01-04", "shelter": "Auburn Shelter",
             "family": "Import Family"},                                     # duplicate
            {"date": "2026-02-01", "shelter": "Auburn Shelter",
             "family": "Import Family"},                                     # dup in batch
            {"date": "2026-03-01", "shelter": "Nowhere", "family": "Import Family"},
            {"date": "not-a-date", "shelter": "Auburn Shelter", "family": "Import Family"},
            {"date": "2026-03-08", "shelter": "Auburn Shelter",
             "family": "Ghost Family"},
        ]
        batch = create_import(self.coordinator, rows, filename="past.csv")
        self.assertEqual((batch.matched_rows, batch.duplicate_rows, batch.conflict_rows),
                         (1, 2, 3))
        approve_import(batch)
        self.assertEqual(batch.imported_rows, 1)
        self.assertTrue(ServiceRecord.objects.filter(
            family=self.family, service_date=date(2026, 2, 1),
            kind=ServiceRecord.Kind.IMPORTED).exists())

    def test_import_api_requires_coordinator(self):
        volunteer = make_user("+14255550402")
        token, _ = Token.objects.get_or_create(user=volunteer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post("/api/v1/imports/", {"rows": []}, format="json")
        self.assertEqual(resp.status_code, 403)


class ContractSmokeTests(AnnalakshmiAPITestCase):
    def test_shelters_public_and_add_requires_coordinator(self):
        Shelter.objects.create(name="Helen's Place", area="Eastside")
        resp = self.client.get("/api/v1/shelters/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data[0]["name"], "Helen's Place")
        self.assertNotIn("contact_phone", resp.data[0])
        volunteer = make_user("+14255550500")
        token, _ = Token.objects.get_or_create(user=volunteer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(self.client.post(
            "/api/v1/shelters/", {"name": "New Shelter"}, format="json").status_code, 403)
        coord = make_user("+14255550501", staff=True)
        token, _ = Token.objects.get_or_create(user=coord)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post("/api/v1/shelters/",
                                {"name": "New Shelter", "area": "Bothell",
                                 "address": "1 Main St, Bothell"}, format="json")
        self.assertEqual(resp.status_code, 201)

    def test_shift_generate_and_filters(self):
        coord = make_user("+14255550510", staff=True)
        shelter = Shelter.objects.create(name="Friends of Youth", area="Eastside")
        token, _ = Token.objects.get_or_create(user=coord)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post("/api/v1/shifts/generate/",
                                {"shelter_id": str(shelter.id), "weeks": 4}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["created_count"], 4)
        resp = self.client.get(f"/api/v1/shifts/?shelter={shelter.id}")
        self.assertEqual(len(resp.data), 4)
        self.assertTrue(all(date.fromisoformat(s["date"]).weekday() == 6
                            for s in resp.data))

    def test_waitlist_removed_menus_and_recognition(self):
        user = make_user("+14255550520")
        wait_family, _ = make_family("Wait Family", phone="+14255550520", user=user)
        join_program(wait_family)
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post("/api/v1/waitlist/", {"source": "social_link"},
                                format="json")
        self.assertEqual(resp.status_code, 410)
        self.assertEqual(resp.data["code"], "waitlist_removed")
        self.assertEqual(self.client.get("/api/v1/menus/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/recognition/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/offers/mine/").status_code, 200)

    def test_web_dashboard_requires_staff_and_renders(self):
        self.assertEqual(self.client.get("/").status_code, 302)
        staff = make_user("+14255550530", staff=True)
        self.client.force_login(staff)
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Annalakshmi")
        self.assertEqual(self.client.get("/shelters/").status_code, 200)
        self.assertEqual(self.client.get("/roster/").status_code, 200)
        self.assertEqual(self.client.get("/families/").status_code, 200)

    @override_settings(SECURE_SSL_REDIRECT=True)
    def test_http_redirects_to_https(self):
        # Production (DEBUG=false) forces HTTPS; plain HTTP must 301 there.
        resp = self.client.get("/api/v1/shelters/", secure=False)
        self.assertEqual(resp.status_code, 301)
        self.assertTrue(resp["Location"].startswith("https://"))


class ConfigAndSocialTests(AnnalakshmiAPITestCase):
    """Deployment/account configurability: validation + social safety."""

    def _prod_cfg(self, **overrides):
        cfg = {
            "SECRET_KEY": "x" * 50, "DEBUG": False,
            "ALLOWED_HOSTS": ["api.sewa.example.net"],
            "PUBLIC_BASE_URL": "https://api.sewa.example.net",
            "PUBLIC_SIGNUP_URL": "https://join.sewa.example.net/signup",
            "DATABASE_CONFIGURED": True,
            "WHATSAPP_PROVIDER": "cloud",
            "WHATSAPP_ACCESS_TOKEN": "token", "WHATSAPP_PHONE_NUMBER_ID": "123",
            "WHATSAPP_OTP_TEMPLATE": "otp", "WHATSAPP_OFFER_TEMPLATE": "offer",
            "WHATSAPP_REMINDER_1MONTH_TEMPLATE": "r1",
            "WHATSAPP_REMINDER_1WEEK_TEMPLATE": "r2",
            "MEDIA_STORAGE_BACKEND": "s3",
            "AWS_STORAGE_BUCKET_NAME": "annalakshmi-prod", "AWS_ACCESS_KEY_ID": "key12345",
            "AWS_SECRET_ACCESS_KEY": "secret12345",
            "PROGRAM_SECRETS_ENCRYPTION_KEY": "encryption-key-123",
            "WHATSAPP_WEBHOOK_VERIFY_TOKEN": "verify-token-123",
            "WHATSAPP_APP_SECRET": "app-secret-123",
            "WHATSAPP_BUSINESS_ACCOUNT_ID": "123456789",
            "CORS_ALLOWED_ORIGINS": ["https://join.sewa.example.net"],
            "CSRF_TRUSTED_ORIGINS": ["https://api.sewa.example.net"],
            "SECURE_SSL_REDIRECT": True, "SECURE_HSTS_SECONDS": 31536000,
            "SESSION_COOKIE_SECURE": True, "CSRF_COOKIE_SECURE": True,
            "SOCIAL_POSTING_ENABLED": False, "SOCIAL_POSTING_MODE": "dry_run",
            "FACEBOOK_POSTING_ENABLED": False, "INSTAGRAM_POSTING_ENABLED": False,
        }
        cfg.update(overrides)
        return cfg

    def test_insecure_production_settings_rejected(self):
        from config.settings import production_config_errors

        for key, value in [
                ("SECURE_HSTS_SECONDS", 0), ("SECURE_SSL_REDIRECT", False),
                ("SESSION_COOKIE_SECURE", False),
                ("CSRF_COOKIE_SECURE", False),
                ("CORS_ALLOWED_ORIGINS", ["http://app.example.net"]),
                ("CORS_ALLOWED_ORIGINS", []),
                ("CSRF_TRUSTED_ORIGINS", ["https://*.example.net"]),
                ("CSRF_TRUSTED_ORIGINS", [])]:
            with self.subTest(key=key, value=value):
                errors = production_config_errors(
                    self._prod_cfg(**{key: value}))
                self.assertTrue(any(key in error for error in errors), errors)

    def test_production_config_accepts_complete_config(self):
        from config.settings import production_config_errors

        self.assertEqual(production_config_errors(self._prod_cfg()), [])

    def test_production_config_rejects_placeholders_and_console(self):
        from config.settings import production_config_errors

        errors = production_config_errors(self._prod_cfg(
            SECRET_KEY="dev-only-insecure-change-me", DEBUG=True,
            PUBLIC_BASE_URL="https://example.org",
            PUBLIC_SIGNUP_URL="https://example.org/signup",
            ALLOWED_HOSTS=["localhost"], DATABASE_CONFIGURED=False,
            WHATSAPP_PROVIDER="console", WHATSAPP_ACCESS_TOKEN=""))
        joined = " ".join(errors)
        for needle in ("DJANGO_DEBUG", "DJANGO_SECRET_KEY", "PUBLIC_BASE_URL",
                       "DATABASE_URL", "WHATSAPP_PROVIDER", "WHATSAPP_ACCESS_TOKEN"):
            self.assertIn(needle, joined)

    def test_production_config_requires_social_credentials_when_live(self):
        from config.settings import production_config_errors

        errors = production_config_errors(self._prod_cfg(
            SOCIAL_POSTING_ENABLED=True, SOCIAL_POSTING_MODE="live",
            FACEBOOK_POSTING_ENABLED=True, FACEBOOK_PAGE_ID="",
            FACEBOOK_PAGE_ACCESS_TOKEN="",
            INSTAGRAM_POSTING_ENABLED=True, INSTAGRAM_BUSINESS_ACCOUNT_ID="",
            INSTAGRAM_ACCESS_TOKEN=""))
        self.assertTrue(any("FACEBOOK_PAGE_ID" in e for e in errors))
        self.assertTrue(any("INSTAGRAM_BUSINESS_ACCOUNT_ID" in e for e in errors))

    def _draft_post(self, family=None):
        from apps.recognition.models import RecognitionPost

        return RecognitionPost.objects.create(
            title="Thank you", body="Grateful to our families. Join us!",
            family=family, signup_url="https://join.sewa.example.net/signup")

    def test_social_disabled_by_default_keeps_draft(self):
        from apps.recognition.services import publish_recognition_post

        # Unapproved drafts never reach a provider (approval gate).
        post = self._draft_post()
        results = publish_recognition_post(post)
        self.assertEqual([r.status for r in results],
                         ["skipped_not_approved", "skipped_not_approved"])
        post.refresh_from_db()
        self.assertEqual(post.status, "draft")
        # Approved but channels disabled: still not published.
        post.status = "approved"
        post.save(update_fields=["status"])
        results = publish_recognition_post(post)
        self.assertEqual([r.status for r in results],
                         ["skipped_disabled", "skipped_disabled"])
        post.refresh_from_db()
        self.assertEqual(post.status, "approved")

    @override_settings(SOCIAL_POSTING_ENABLED=True, FACEBOOK_POSTING_ENABLED=True,
                       INSTAGRAM_POSTING_ENABLED=True, SOCIAL_POSTING_MODE="dry_run")
    def test_social_dry_run_never_calls_network(self):
        from unittest.mock import patch

        from apps.recognition.services import publish_recognition_post

        post = self._draft_post()
        post.status = "approved"
        post.save(update_fields=["status"])
        with patch("apps.communications.social.urllib.request.urlopen") as mock_open:
            results = publish_recognition_post(post)
        mock_open.assert_not_called()
        self.assertEqual([r.status for r in results], ["dry_run", "dry_run"])
        post.refresh_from_db()
        self.assertEqual(post.status, "approved")

    @override_settings(SOCIAL_POSTING_ENABLED=True, FACEBOOK_POSTING_ENABLED=True,
                       SOCIAL_POSTING_MODE="live", FACEBOOK_PAGE_ID="page123",
                       FACEBOOK_PAGE_ACCESS_TOKEN="secret-token")
    def test_facebook_live_post_mocked_marks_published(self):
        import io
        import json
        from unittest.mock import patch

        from apps.recognition.services import publish_recognition_post

        post = self._draft_post()
        post.status = "approved"
        post.save(update_fields=["status"])
        fake = io.BytesIO(json.dumps({"id": "page123_456"}).encode())
        fake.__enter__ = lambda s: s
        fake.__exit__ = lambda s, *a: False
        with patch("apps.communications.social.urllib.request.urlopen",
                   return_value=fake) as mock_open:
            results = publish_recognition_post(post, channels=("facebook",))
        self.assertEqual(results[0].status, "posted")
        self.assertEqual(results[0].external_id, "page123_456")
        request = mock_open.call_args[0][0]
        self.assertIn("page123/feed", request.full_url)
        post.refresh_from_db()
        self.assertEqual(post.status, "published")
        self.assertIsNotNone(post.published_at)

    @override_settings(SOCIAL_POSTING_ENABLED=True, INSTAGRAM_POSTING_ENABLED=True,
                       SOCIAL_POSTING_MODE="live",
                       INSTAGRAM_BUSINESS_ACCOUNT_ID="ig123",
                       INSTAGRAM_ACCESS_TOKEN="secret-token")
    def test_instagram_without_image_is_skipped_not_failed(self):
        from apps.recognition.services import publish_recognition_post

        post = self._draft_post()
        post.status = "approved"
        post.save(update_fields=["status"])
        results = publish_recognition_post(post, channels=("instagram",))
        self.assertEqual(results[0].status, "skipped_no_image")

    def test_tags_only_with_consent_and_adults_only(self):
        from apps.families.models import Consent
        from apps.recognition.services import consented_tags

        fam, member = make_family("Tag Family", phone="+14255550500")
        member.facebook_id = "fb.parent"
        member.facebook_id_verified = True  # confirmed by the person
        member.save()
        child = FamilyMember.objects.create(
            family=fam, name="Kid", relationship="child",
            facebook_id="fb.kid", is_minor_override=True)
        Consent.objects.create(member=child, kind="no_tagging", granted=True)
        post = self._draft_post(family=fam)
        # Tagging allowed by default; auto-tagging still never
        # happens (FB/IG IDs no longer collected), minor never tagged.
        self.assertEqual(consented_tags(post, "facebook"), [])
        Consent.objects.create(member=member, kind="no_tagging", granted=True)
        self.assertEqual(consented_tags(post, "facebook"), [])


class HealthzTests(AnnalakshmiAPITestCase):
    def test_healthz_ok_without_auth(self):
        resp = self.client.get("/healthz/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")
        self.assertEqual(resp.json()["database"], "ok")
        self.assertIn("whatsapp", resp.json())
        self.assertIn("configured", resp.json()["whatsapp"])

    def test_healthz_503_when_migrations_pending(self):
        # Regression: unmigrated Railway deploy passed SELECT 1 while
        # every DB-backed API 500'd. Pending migrations must fail.
        from unittest.mock import MagicMock, patch

        executor = MagicMock()
        executor.migration_plan.return_value = [("programs", "0001")]
        with patch("django.db.migrations.executor.MigrationExecutor",
                   return_value=executor):
            resp = self.client.get("/healthz/")
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["database"], "migrations_pending")

    @override_settings(SECURE_SSL_REDIRECT=True,
                       SECURE_REDIRECT_EXEMPT=[r"^healthz/$"])
    def test_healthz_not_redirected_to_https(self):
        # Railway healthchecks arrive over plain HTTP.
        resp = self.client.get("/healthz/", secure=False)
        self.assertEqual(resp.status_code, 200)

    @override_settings(
        APP_ENVIRONMENT="staging", WHATSAPP_PROVIDER="cloud",
        WHATSAPP_ACCESS_TOKEN="test-token",
        WHATSAPP_PHONE_NUMBER_ID="1111222233334444",
        WHATSAPP_BUSINESS_ACCOUNT_ID="5555666677778888",
        META_APP_ID="", META_APP_SECRET="", WHATSAPP_APP_SECRET="")
    def test_healthz_debug_management_reads(self):
        # App review needs a recognised whatsapp_business_management
        # call: staging diagnostics read WABA + list templates.
        import io
        import json
        from unittest.mock import patch

        seen = []

        def fake_urlopen(request, timeout=15):
            url = request.full_url
            seen.append(url)
            self.assertEqual(request.headers.get("Authorization"),
                             "Bearer test-token")
            self.assertNotIn("test-token", url)
            if "/message_templates" in url:
                payload = {"data": [{
                    "name": "annalakshmi_otp", "status": "APPROVED",
                    "category": "AUTHENTICATION", "language": "en_US"}]}
            else:
                payload = {"id": "5555666677778888", "name": "Annalakshmi"}
            return io.BytesIO(json.dumps(payload).encode())

        staff = make_user("+14255550199", staff=True)
        token = Token.objects.create(user=staff)
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            resp = self.client.get(
                "/healthz/?debug=whatsapp",
                HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(resp.status_code, 200)
        mgmt = resp.json()["whatsapp"]["management_api"]
        self.assertTrue(mgmt["waba_read"]["ok"])
        self.assertEqual(mgmt["waba_read"]["id_suffix"], "8888")
        self.assertTrue(mgmt["template_list"]["ok"])
        self.assertEqual(mgmt["template_list"]["count"], 1)
        self.assertEqual(
            mgmt["template_list"]["templates"][0]["name"],
            "annalakshmi_otp")
        self.assertEqual(len(seen), 2)
        self.assertNotIn("test-token", resp.content.decode())

    def test_production_validation_accepts_railway_wildcard_host(self):
        from config.settings import production_config_errors
        cfg = {
            "DEBUG": False, "SECRET_KEY": "x" * 64,
            "PUBLIC_BASE_URL": "https://annalakshmi.up.railway.app",
            "PUBLIC_SIGNUP_URL": "https://annalakshmi.up.railway.app/signup",
            "ALLOWED_HOSTS": [".up.railway.app"],
            "DATABASE_CONFIGURED": True,
            "WHATSAPP_PROVIDER": "program",
            "WHATSAPP_OTP_TEMPLATE": "annalakshmi_otp",
            "WHATSAPP_OFFER_TEMPLATE": "shift_offer",
            "WHATSAPP_REMINDER_1MONTH_TEMPLATE": "reminder_1month",
            "WHATSAPP_REMINDER_1WEEK_TEMPLATE": "reminder_1week",
            "MEDIA_STORAGE_BACKEND": "s3",
            "AWS_STORAGE_BUCKET_NAME": "annalakshmi-prod", "AWS_ACCESS_KEY_ID": "key12345",
            "AWS_SECRET_ACCESS_KEY": "secret12345",
            "PROGRAM_SECRETS_ENCRYPTION_KEY": "encryption-key-123",
            "WHATSAPP_WEBHOOK_VERIFY_TOKEN": "verify-token-123",
            "WHATSAPP_APP_SECRET": "app-secret-123",
            "WHATSAPP_BUSINESS_ACCOUNT_ID": "123456789",
            "CORS_ALLOWED_ORIGINS": ["https://join.sewa.example.net"],
            "CSRF_TRUSTED_ORIGINS": ["https://api.sewa.example.net"],
            "SECURE_SSL_REDIRECT": True, "SECURE_HSTS_SECONDS": 31536000,
            "SESSION_COOKIE_SECURE": True, "CSRF_COOKIE_SECURE": True,
        }
        self.assertEqual(production_config_errors(cfg), [])


class DisplayNameTests(TestCase):
    def test_phone_as_name_never_renders(self):
        from apps.core.utils import display_name
        self.assertEqual(display_name("+14255550123"), "Volunteer family")
        self.assertEqual(display_name("~Asha Kumar"), "Asha Kumar")
        self.assertEqual(display_name("Asha Kumar, Raj Kumar"),
                         "Asha Kumar & Raj Kumar")
        self.assertEqual(display_name(""), "Volunteer family")


@override_settings(SECURE_SSL_REDIRECT=False)
class PublicLegalPagesTests(TestCase):
    def test_privacy_and_terms_are_public(self):
        for url, text in [
            ("/privacy/", "Annalakshmi by Sewa Seattle"),
            ("/privacy-policy/", "seattle@sewausa.org"),
            ("/terms/", "Terms of Use"),
            ("/terms-of-use/", "STOP"),
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, text)

    def test_about_lists_team_and_organizers(self):
        response = self.client.get("/about/")
        self.assertEqual(response.status_code, 200)
        for text in [
            "Team behind the Annalakshmi app",
            "Nakul Choudhary",
            "rio.nakul@gmail.com",
            "Rehaan Khadarin",
            "Pradyun Vancha",
            "pradyvancha@icloud.com",
            "Parth Choudhary",
            "zorro.parth@gmail.com",
            "Mentors:",
            "Raman Choudhary",
            "raman.jhinjha01@gmail.com",
            "Kamal Choudhary",
            "kamal.choudhary@gmail.com",
            "Preeti Pustake ji",
            "preetipustake@outlook.com",
            "Meenakshi Singh ji",
            "Kavita ji",
            "Hemant Tanwar ji",
            "hemanttanwar@gmail.com",
            "Srinivasa Sadana Venkatram ji",
            "Srinisadana@gmail.com",
            "Food Bank organizers:",
            "Kanak Aggarwal",
            "irehan29@icloud.com",
            "Siddhant",
        ]:
            self.assertContains(response, text)
