"""Dec 21 simplifications: lifecycle, family unit, one number one
family, orphan cleanup, no FB/IG collection. Fictional data only."""
from datetime import timedelta

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.families.models import Family, FamilyMember
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import Photo, Shift
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class LifecycleTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Test Shelter", program=self.program, meals_needed=30)
        self.host_user = User.objects.create_user(
            phone="+14255550201", name="Host")
        self.host, _ = make_family(
            "Host Family", phone=self.host_user.phone, user=self.host_user)
        join_program(self.host, self.program)
        self.organizer = User.objects.create_user(
            phone="+14255550202", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)

    def test_full_lifecycle(self):
        past = timezone.localdate() - timedelta(days=1)
        shift = Shift.objects.create(shelter=self.shelter, date=past)
        self.assertEqual(shift.lifecycle_stage, "unassigned")
        assign_family(shift, self.host, "cook_delivery", notify=False)
        shift.refresh_from_db()
        # Past confirmed Sunday derives Waiting for pics.
        self.assertEqual(shift.lifecycle_stage, "waiting_for_pics")
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/host-submit/",
            {"attendees": "Host, Partner", "meal": "Dal and rice",
             "meals_count": 32}, format="json")
        self.assertEqual(resp.status_code, 400)  # pics first
        Photo.objects.create(
            shift=shift, image_url="https://example.com/p.jpg",
            consent_confirmed=True, uploaded_by=self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/host-submit/",
            {"attendees": "Host, Partner", "meal": "Dal and rice",
             "meals_count": 32}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"], "ready_for_post")
        self.assertIn("Dal and rice", resp.data["post_caption"])
        # Host cannot confirm posted; organizer can.
        resp = self.client.post(f"/api/v1/shifts/{shift.id}/post/",
                                {}, format="json")
        self.assertEqual(resp.status_code, 403)
        auth(self.client, self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/post/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("32 people", resp.data["caption"])
        resp = self.client.post(f"/api/v1/shifts/{shift.id}/post/",
                                {}, format="json")
        self.assertEqual(resp.data["lifecycle_stage"], "completed")

    def test_future_confirmed_and_imported_completed(self):
        future = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=7))
        assign_family(future, self.host, "cook_delivery", notify=False)
        future.refresh_from_db()
        self.assertEqual(future.lifecycle_stage, "confirmed")
        imported = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() - timedelta(days=30),
            status=Shift.Status.COMPLETED)
        self.assertEqual(imported.lifecycle_stage, "completed")


class FamilyUnitTests(AnnalakshmiAPITestCase):
    @override_settings(DEBUG=True)
    def test_new_number_starts_one_person_family(self):
        resp = self.client.post("/api/v1/auth/otp/request/",
                                {"phone": "425-555-0210"}, format="json")
        resp = self.client.post(
            "/api/v1/auth/otp/verify/",
            {"phone": "+14255550210", "code": resp.data["dev_code"]},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["family_id"])
        family = Family.objects.get(pk=resp.data["family_id"])
        self.assertEqual(family.members.count(), 1)
        self.assertEqual(family.members.first().phone, "+14255550210")

    @override_settings(DEBUG=True)
    def test_any_family_number_logs_into_same_family(self):
        family, _ = make_family("Unit Family", phone="+14255550211")
        FamilyMember.objects.create(
            family=family, name="Partner", relationship="spouse",
            phone="+14255550212")
        resp = self.client.post("/api/v1/auth/otp/request/",
                                {"phone": "+14255550212"}, format="json")
        resp = self.client.post(
            "/api/v1/auth/otp/verify/",
            {"phone": "+14255550212", "code": resp.data["dev_code"]},
            format="json")
        self.assertEqual(resp.data["family_id"], str(family.id))
        member = family.members.get(phone="+14255550212")
        self.assertTrue(member.phone_verified)

    def test_one_number_one_family_db_constraint(self):
        make_family("First", phone="+14255550213")
        other = Family.objects.create(name="Second")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                FamilyMember.objects.create(
                    family=other, name="Dup", phone="425-555-0213")

    def test_adding_existing_number_merges_idempotent(self):
        user = User.objects.create_user(phone="+14255550214", name="A")
        mine, _ = make_family("Mine", phone=user.phone, user=user)
        theirs, _ = make_family("Theirs", phone="+14255550215")
        auth(self.client, user)
        # Unconfirmed merge is refused first (never silent).
        resp = self.client.post(
            "/api/v1/families/me/members/",
            {"is_minor_override": False, "name": "Partner", "relationship": "spouse",
             "phone": "+14255550215"}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "needs_merge_confirm")
        for _ in range(2):
            resp = self.client.post(
                "/api/v1/families/me/members/",
                {"is_minor_override": False, "name": "Partner", "relationship": "spouse",
                 "phone": "+14255550215", "confirm_merge": True},
                format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(Family.objects.filter(pk=theirs.pk).exists())
        self.assertEqual(
            FamilyMember.objects.filter(phone="+14255550215").count(), 1)
        self.assertEqual(mine.members.filter(phone="+14255550215").count(), 1)

    def test_no_fb_ig_in_member_api(self):
        user = User.objects.create_user(phone="+14255550216", name="A")
        make_family("Mine", phone=user.phone, user=user)
        auth(self.client, user)
        resp = self.client.post(
            "/api/v1/families/me/members/",
            {"is_minor_override": False, "name": "Partner", "relationship": "spouse",
             "facebook_id": "x", "instagram_id": "y"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertNotIn("facebook_id", resp.data)
        self.assertNotIn("instagram_id", resp.data)

    def test_orphan_cleanup_dry_run_and_run(self):
        orphan = Family.objects.create(name="Name Only")
        FamilyMember.objects.create(family=orphan, name="Name Only")
        kept, _ = make_family("Kept", phone="+14255550217")
        FamilyMember.objects.create(
            family=kept, name="Child No Phone", relationship="child")
        import io
        out = io.StringIO()
        call_command("cleanup_orphan_families", dry_run=True, stdout=out)
        self.assertIn("orphan_families=1", out.getvalue())
        self.assertTrue(Family.objects.filter(pk=orphan.pk).exists())
        call_command("cleanup_orphan_families", stdout=io.StringIO())
        self.assertFalse(Family.objects.filter(pk=orphan.pk).exists())
        self.assertTrue(Family.objects.filter(pk=kept.pk).exists())
        self.assertEqual(kept.members.count(), 2)
