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
            "/api/v1/families/me/members/", payload, format="json")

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

    def test_bad_date_of_birth_human_per_field_error(self):
        resp = self.add({"name": "Kid", "relationship": "child",
                         "date_of_birth": "not-a-date"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("YYYY-MM-DD", str(resp.data["date_of_birth"][0]))

    def test_future_date_of_birth_rejected_humanly(self):
        resp = self.add({"name": "Kid", "relationship": "child",
                         "date_of_birth": "2999-01-01"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("future", str(resp.data["date_of_birth"][0]))

    def test_child_under_18_social_usernames_never_stored(self):
        resp = self.add({"name": "Kid", "relationship": "child",
                         "is_minor_override": True,
                         "facebook_id": "kid.fb",
                         "instagram_id": "@kid.ig",
                         "whatsapp_id": "kid-wa"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["facebook_id"], "")
        self.assertEqual(resp.data["instagram_id"], "")
        self.assertEqual(resp.data["whatsapp_id"], "")

    def test_adult_usernames_stored(self):
        resp = self.add({"name": "Partner", "relationship": "spouse",
                         "facebook_id": "partner.fb",
                         "instagram_id": "partner.ig"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["facebook_id"], "partner.fb")
        self.assertEqual(resp.data["instagram_id"], "partner.ig")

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
