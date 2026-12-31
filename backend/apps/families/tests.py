"""Add-member fixes from the Dec 20 UX audit (P0-2).

The old form suggested "Spouse, Daughter, Son", then rejected
"Spouse" as an invalid choice and demanded a phone it had labelled
optional. These tests pin: relationship words people actually type
(case-insensitive, daughter/son etc.), phone truly optional
(omitted/blank/null, several phoneless members in one family), and
human per-field errors instead of raw choice text.
"""
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import User

from .models import Family, FamilyMember
from .serializers import FamilyMemberSerializer


class SecureAPIClient(APIClient):
    """HTTPS by default, like production (see apps.core.tests)."""

    def generic(self, method, path, data="",
                content_type="application/octet-stream", secure=True, **extra):
        return super().generic(method, path, data, content_type, secure, **extra)


class AddMemberTests(APITestCase):
    client_class = SecureAPIClient

    def setUp(self):
        self.user = User.objects.create_user(
            phone="+14255550100", name="Primary")
        self.family = Family.objects.create(name="Test family")
        FamilyMember.objects.create(
            family=self.family, user=self.user, name="Primary",
            relationship="self", phone=self.user.phone,
            phone_verified=True, is_primary=True)
        token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def add(self, payload):
        return self.client.post(
            "/api/v1/families/me/members/",
            {"is_minor_override": False, **payload}, format="json")

    def test_unanswered_age_is_not_an_adult(self):
        for extra in ({}, {"is_minor_override": None},
                      {"is_minor_override": "false"},
                      {"is_minor_override": 0}):
            resp = self.client.post("/api/v1/families/me/members/", {
                "name": "Partner", "relationship": "spouse", **extra},
                format="json")
            self.assertEqual(resp.status_code, 400)
            self.assertIn("is_minor_override", resp.data)
        self.assertEqual(self.family.members.count(), 1)

    def test_legacy_null_age_with_phone_is_adult(self):
        # Cached old clients sent null for adults, phone shown.
        resp = self.client.post("/api/v1/families/me/members/", {
            "name": "Partner", "relationship": "spouse",
            "phone": "425-555-0299", "is_minor_override": None},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertFalse(resp.data["is_minor_override"])

    def test_spouse_capitalised_without_phone(self):
        # The exact audit repro: placeholder example, no phone.
        resp = self.add({"name": "Partner", "relationship": "Spouse"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["relationship"], "spouse")
        self.assertEqual(resp.data["phone"], "")

    def test_relationship_words_people_type(self):
        cases = [("daughter", "child"), ("Son", "child"),
                 ("CHILD", "child"), ("Mother", "parent"),
                 ("dad", "parent"), ("Partner", "spouse"),
                 ("wife", "spouse"), ("Brother", "sibling"),
                 ("Other", "other"), ("  spouse  ", "spouse")]
        for typed, stored in cases:
            with self.subTest(typed=typed):
                resp = self.add({"name": f"Member {typed}",
                                 "relationship": typed})
                self.assertEqual(resp.status_code, 201, resp.data)
                self.assertEqual(resp.data["relationship"], stored)

    def test_phone_blank_null_and_omitted_all_optional(self):
        for payload in ({"name": "Blank", "relationship": "child",
                         "phone": ""},
                        {"name": "Spaces", "relationship": "child",
                         "phone": "   "},
                        {"name": "Null", "relationship": "child",
                         "phone": None},
                        {"name": "Omitted", "relationship": "child"}):
            with self.subTest(name=payload["name"]):
                resp = self.add(payload)
                self.assertEqual(resp.status_code, 201, resp.data)
                self.assertEqual(resp.data["phone"], "")
        # Several phoneless members in one family: no uniqueness clash.
        self.assertEqual(
            self.family.members.filter(phone="").count(), 4)

    def test_blank_relationship_is_other_not_self(self):
        resp = self.add({"name": "Cousin", "relationship": ""})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["relationship"], "other")

    def test_unknown_relationship_human_per_field_error(self):
        resp = self.add({"name": "Neighbour", "relationship": "neighbour"})
        self.assertEqual(resp.status_code, 400)
        message = str(resp.data["relationship"][0])
        self.assertIn("Spouse, Child, Parent, or Other", message)
        self.assertNotIn("valid choice", message)

    def test_missing_name_human_per_field_error(self):
        resp = self.add({"relationship": "spouse"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("name", str(resp.data["name"][0]).lower())

    def test_date_of_birth_ignored_and_not_exposed(self):
        # DOB removed Dec 25, 2026: old clients sending it store
        # nothing and never see it back.
        resp = self.add({"name": "Kid", "relationship": "child",
                         "is_minor_override": True,
                         "date_of_birth": "2016-01-01"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertNotIn("date_of_birth", resp.data)
        from apps.families.models import FamilyMember
        self.assertIsNone(
            FamilyMember.objects.get(pk=resp.data["id"]).date_of_birth)

    def test_child_under_18_social_usernames_never_stored(self):
        resp = self.add({"name": "Kid", "relationship": "child",
                         "is_minor_override": True,
                         "facebook_id": "kid.fb",
                         "instagram_id": "@kid.ig",
                         "whatsapp_id": "kid-wa"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertNotIn("facebook_id", resp.data)
        self.assertNotIn("instagram_id", resp.data)
        self.assertEqual(resp.data["whatsapp_id"], "")

    def test_adult_fb_ig_not_collected(self):
        resp = self.add({"name": "Partner", "relationship": "spouse",
                         "facebook_id": "partner.fb",
                         "instagram_id": "partner.ig"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertNotIn("facebook_id", resp.data)
        self.assertNotIn("instagram_id", resp.data)

    def test_patch_can_clear_phone_to_blank(self):
        member = FamilyMember.objects.create(
            family=self.family, name="Partner", relationship="spouse",
            phone="+14255550199")
        resp = self.client.patch(
            f"/api/v1/families/me/members/{member.id}/",
            {"phone": ""}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["phone"], "")

    def test_patch_relationship_case_insensitive(self):
        member = FamilyMember.objects.create(
            family=self.family, name="Partner", relationship="other")
        resp = self.client.patch(
            f"/api/v1/families/me/members/{member.id}/",
            {"relationship": "Spouse"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["relationship"], "spouse")

    def test_serializer_alone_accepts_audit_example(self):
        serializer = FamilyMemberSerializer(
            data={"name": "Partner", "relationship": "Spouse"})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["relationship"],
                         "spouse")


class PrivacyFlipMigrationTests(APITestCase):
    def test_backfill_minor_from_dob_and_reset_consents(self):
        import importlib.util
        from datetime import date
        from pathlib import Path

        from django.apps import apps as django_apps

        from .models import Consent

        family = Family.objects.create(name="Migration Family")
        kid = FamilyMember.objects.create(
            family=family, name="Kid", relationship="child",
            date_of_birth=date(date.today().year - 10, 1, 1))
        adult = FamilyMember.objects.create(
            family=family, name="Adult", relationship="self",
            phone="+14255550111", is_primary=True,
            date_of_birth=date(1990, 1, 1))
        Consent.objects.create(member=adult, kind="hide_phone",
                               granted=True)
        spec = importlib.util.spec_from_file_location(
            "migration_0006",
            Path(__file__).parent / "migrations"
            / "0006_privacy_optouts_remove_dob.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.forwards(django_apps, None)
        kid.refresh_from_db()
        adult.refresh_from_db()
        self.assertTrue(kid.is_minor_override)
        self.assertTrue(kid.is_minor)
        self.assertFalse(adult.is_minor)
        # Stored choices reset: defaults (both opt-outs OFF) for all.
        self.assertEqual(Consent.objects.count(), 0)


class OwnOnlyPrivacyTests(APITestCase):
    """#25: privacy choices are personal. Self ok, other adult
    403, minor forced private."""
    client_class = SecureAPIClient

    def setUp(self):
        self.user = User.objects.create_user(
            phone="+14255550100", name="Primary")
        self.family = Family.objects.create(name="Test family")
        self.me = FamilyMember.objects.create(
            family=self.family, user=self.user, name="Primary",
            relationship="self", phone=self.user.phone,
            phone_verified=True, is_primary=True)
        self.partner = FamilyMember.objects.create(
            family=self.family, name="Partner",
            relationship="spouse", phone="+14255550101")
        self.child = FamilyMember.objects.create(
            family=self.family, name="Child",
            relationship="child", is_minor_override=True)
        token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def post(self, member, payload):
        return self.client.post(
            f"/api/v1/families/me/members/{member.id}/consents/",
            payload, format="json")

    def test_self_can_change_own_choices(self):
        resp = self.post(self.me, {"hide_phone": True,
                                   "no_tagging": False})
        self.assertEqual(resp.status_code, 200, resp.data)
        granted = {c["kind"] for c in resp.data if c["granted"]}
        self.assertEqual(granted, {"hide_phone"})

    def test_cannot_change_partner_choices(self):
        resp = self.post(self.partner, {"hide_phone": True})
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "privacy_own_only")
        self.assertFalse(self.partner.consents.filter(
            kind="hide_phone", granted=True).exists())

    def test_minor_forced_private(self):
        # Even a direct save attempt keeps minors opted out.
        from .views import FamilyMemberListCreateView
        FamilyMemberListCreateView._save_consents(
            self.child, {"hide_phone": False, "no_tagging": False})
        granted = set(self.child.consents.filter(
            granted=True).values_list("kind", flat=True))
        self.assertEqual(granted, {"hide_phone", "no_tagging"})
