"""Backend test suite: OTP, privacy, scheduling, awards, imports, contract."""
from datetime import date, timedelta

from django.test import override_settings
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


def make_family(name, area="Bellevue", phone=None, user=None, address="1 Private Ln"):
    fam = Family.objects.create(name=name, area=area, city=area, home_address=address)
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


class FamilyPrivacyTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.user = make_user("+14255550200", "Asha")
        self.family, self.member = make_family(
            "Demo Test Family", phone="+14255550200", user=self.user)
        self.member.date_of_birth = date(1990, 5, 4)
        self.member.instagram_id = "@asha.example"
        self.member.save()
        self.child = FamilyMember.objects.create(
            family=self.family, name="Kid", relationship="child",
            date_of_birth=date(timezone.localdate().year - 9, 1, 1))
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
        self.assertEqual(names["Demo Test Family Parent"]["instagram_id"], "@asha.example")
        self.assertTrue(names["Kid"]["is_minor"])

    def test_other_volunteer_never_sees_private_fields(self):
        # Parties/offers expose families only via PublicFamilySerializer.
        party = CookingParty.objects.create(
            host_family=self.family, title="Cook", date=timezone.localdate() + timedelta(7),
            address="1 Private Ln", city="Bellevue")
        self.auth(self.other)
        resp = self.client.get("/api/v1/parties/")
        self.assertEqual(resp.status_code, 200)
        row = [p for p in resp.data if p["id"] == str(party.id)][0]
        self.assertIsNone(row["address"])  # not accepted yet
        blob = str(resp.data)
        for secret in ["1990", "@asha.example", "+14255550200", "1 Private Ln"]:
            self.assertNotIn(secret, blob)

    def test_party_address_after_host_accepts_and_join_counts(self):
        party = CookingParty.objects.create(
            host_family=self.family, title="Cook", date=timezone.localdate() + timedelta(7),
            address="1 Private Ln", city="Bellevue")
        self.auth(self.other)
        resp = self.client.post(f"/api/v1/parties/{party.id}/join-requests/",
                                {"guest_count": 2}, format="json")
        self.assertEqual(resp.status_code, 201)
        join_id = resp.data["id"]
        # Host accepts.
        self.auth(self.user)
        resp = self.client.post(f"/api/v1/join-requests/{join_id}/accept/", {}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(ServiceRecord.objects.filter(
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN).exists())
        # Guest now sees the address.
        self.auth(self.other)
        row = self.client.get("/api/v1/parties/").data[0]
        self.assertEqual(row["address"], "1 Private Ln")

    def test_minor_cannot_be_invited_and_consents_stay_off(self):
        self.auth(self.user)
        resp = self.client.post(
            f"/api/v1/families/me/members/{self.child.id}/invite/", {}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.patch(
            f"/api/v1/families/me/members/{self.child.id}/",
            {"consents": {"birthday": True, "social_tagging": True}}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(all(not c["granted"] for c in resp.data["consents"]))

    def test_create_family_and_member_flow(self):
        solo = make_user("+14255550299", "Solo")
        self.auth(solo)
        resp = self.client.post("/api/v1/families/",
                                {"name": "New Family", "area": "Bothell"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(len(resp.data["members"]), 1)  # primary auto-created
        resp = self.client.post("/api/v1/families/me/members/",
                                {"name": "Partner", "relationship": "spouse",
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

    def test_ranking_prefers_least_served_and_same_area(self):
        busy, _ = make_family("Busy Family", area="Seattle")
        fresh, _ = make_family("Fresh Family", area="Seattle")
        far, _ = make_family("Far Family", area="Auburn")
        for i in range(3):
            ServiceRecord.objects.create(
                family=busy, shelter=self.shelter,
                service_date=self.today - timedelta(days=30 * (i + 1)),
                kind=ServiceRecord.Kind.COOK_DELIVERY)
        ranked = rank_families(shelter=self.shelter)
        names = [r["family"].name for r in ranked]
        self.assertEqual(names[0], "Fresh Family")       # never served, same area
        self.assertLess(names.index("Far Family"), names.index("Busy Family"))
        self.assertTrue(all(r["reasons"] for r in ranked))

    def test_decline_cooldown_penalizes(self):
        fam, _ = make_family("Decliner", area="Seattle")
        other, _ = make_family("Other", area="Seattle")
        shift = Shift.objects.create(shelter=self.shelter,
                                     date=self.today + timedelta(days=7))
        offer = ShiftOffer.objects.create(shift=shift, family=fam)
        decline_offer(offer, "away")
        ranked = {r["family"].name: r for r in rank_families(shelter=self.shelter)}
        self.assertLess(ranked["Decliner"]["score"], ranked["Other"]["score"])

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
        complete_delivery(shift.delivery_run, meals=55)
        record = ServiceRecord.objects.get(family=fam)
        self.assertEqual(record.meals_served, 55)
        self.assertEqual(Shift.objects.get(pk=shift.pk).status, Shift.Status.COMPLETED)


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
                                {"name": "New Shelter", "area": "Bothell"}, format="json")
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

    def test_waitlist_and_menus_and_recognition(self):
        user = make_user("+14255550520")
        make_family("Wait Family", phone="+14255550520", user=user)
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post("/api/v1/waitlist/", {"source": "social_link"},
                                format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["position"], 1)
        mine = self.client.get("/api/v1/waitlist/mine/")
        self.assertEqual(len(mine.data), 1)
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
