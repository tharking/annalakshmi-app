"""Hide test families (#245): flag at birth, backfill, organizer flip,
viewer toggle, scrubbed Signups. Fictional numbers only; real-looking
numbers below are invented for tests and never messaged."""
from apps.families.models import Family, FamilyMember, TestFamilyFlagAudit
from apps.programs.models import Program, ProgramMembership, ProgramSupervisor

from .tests import AnnalakshmiAPITestCase, make_family, make_user

REAL = "+14255550200"       # invented, outside 555-01XX
REAL2 = "+14255550201"
FICTIONAL = "+14255550100"  # 555-01XX fictional range
FICTIONAL2 = "+14255550101"
LISTED = "+15555555555"     # organizer-listed test number, NOT fictional


def refresh(family):
    family.refresh_from_db()
    return family


class TestFamilyFlagTests(AnnalakshmiAPITestCase):
    def test_fictional_phone_member_flags_family_at_creation(self):
        fam, _ = make_family("Fictional family", phone=FICTIONAL)
        self.assertTrue(refresh(fam).is_demo)
        audit = TestFamilyFlagAudit.objects.get(family=fam)
        self.assertTrue(audit.is_demo)
        self.assertEqual(audit.source, "auto_fictional")

    def test_real_phone_family_not_flagged(self):
        fam, _ = make_family("Real family", phone=REAL)
        self.assertFalse(refresh(fam).is_demo)

    def test_listed_test_number_not_flagged(self):
        # +1 555-555-5555 is on the organizer test list but is not a
        # fictional number; a real family can hold it. No widening.
        fam, _ = make_family("Listed family", phone=LISTED)
        self.assertFalse(refresh(fam).is_demo)

    def test_name_pattern_with_real_phone_not_flagged(self):
        fam, _ = make_family("Fam123 family", phone=REAL)
        self.assertFalse(refresh(fam).is_demo)

    def test_mixed_phones_not_flagged(self):
        fam, _ = make_family("Mixed family", phone=REAL)
        FamilyMember.objects.create(
            family=fam, name="Second", relationship="spouse",
            phone=FICTIONAL)
        self.assertFalse(refresh(fam).is_demo)

    def test_real_phone_added_clears_flag(self):
        fam, _ = make_family("Becomes real", phone=FICTIONAL)
        self.assertTrue(refresh(fam).is_demo)
        FamilyMember.objects.create(
            family=fam, name="Real spouse", relationship="spouse",
            phone=REAL)
        self.assertFalse(refresh(fam).is_demo)
        audit = TestFamilyFlagAudit.objects.filter(family=fam).first()
        self.assertEqual(audit.source, "real_phone_added")
        self.assertFalse(audit.is_demo)

    def test_name_edit_does_not_reflag_after_organizer_unflag(self):
        fam, member = make_family("Unflagged", phone=FICTIONAL)
        fam.is_demo = False
        fam.save(update_fields=["is_demo"])
        member.name = "Renamed"
        member.save(update_fields=["name"])
        self.assertFalse(refresh(fam).is_demo)

    def test_backfill_flags_only_fictional_phone_families(self):
        # Simulate pre-#245 rows: create, then clear the auto flag.
        fictional, _ = make_family("Old test", phone=FICTIONAL)
        listed, _ = make_family("Old listed", phone=LISTED)
        named, _ = make_family("Fam999 family", phone=REAL)
        phoneless = Family.objects.create(name="Name only family")
        Family.objects.filter(pk=fictional.pk).update(is_demo=False)

        import importlib

        migration = importlib.import_module(
            "apps.families.migrations.0020_backfill_test_family_flag")
        from django.apps import apps as django_apps

        migration.backfill(django_apps, None)
        self.assertTrue(refresh(fictional).is_demo)
        self.assertFalse(refresh(listed).is_demo)
        self.assertFalse(refresh(named).is_demo)
        self.assertFalse(refresh(phoneless).is_demo)
        self.assertTrue(TestFamilyFlagAudit.objects.filter(
            family=fictional, source="backfill").exists())


class OrganizerFlipTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Flip Program", slug="flip-program",
            brand_name="Annalakshmi")
        self.organizer = make_user(REAL2, name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.family, _ = make_family("Listed test", phone=LISTED)
        ProgramMembership.objects.create(
            program=self.program, family=self.family)
        self.client.force_authenticate(self.organizer)

    def _patch(self, data):
        return self.client.patch(
            f"/api/v1/programs/{self.program.slug}"
            f"/members/{self.family.id}/", data, format="json")

    def test_organizer_flip_flags_and_audits(self):
        resp = self._patch({"is_demo": True})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["is_demo"])
        self.assertTrue(refresh(self.family).is_demo)
        audit = TestFamilyFlagAudit.objects.get(family=self.family)
        self.assertEqual(audit.actor, self.organizer)
        self.assertEqual(audit.source, "organizer_flip")
        self.assertTrue(audit.is_demo)

    def test_organizer_flip_back_off(self):
        self._patch({"is_demo": True})
        resp = self._patch({"is_demo": False})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(refresh(self.family).is_demo)
        self.assertEqual(
            TestFamilyFlagAudit.objects.filter(
                family=self.family).count(), 2)

    def test_flip_requires_boolean(self):
        resp = self._patch({"is_demo": "yes"})
        self.assertEqual(resp.status_code, 400)

    def test_volunteer_cannot_flip(self):
        volunteer = make_user(REAL, name="Volunteer")
        self.client.force_authenticate(volunteer)
        resp = self._patch({"is_demo": True})
        self.assertIn(resp.status_code, (403, 404))
        self.assertFalse(refresh(self.family).is_demo)
