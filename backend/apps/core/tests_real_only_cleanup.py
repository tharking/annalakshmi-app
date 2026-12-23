"""Real-only staging cleanup tests. Dummy fixtures use fictional
555 numbers; real fixtures use non-555 numbers and are never
messaged."""
import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.core.real_only_cleanup import (
    cleanup_real_only,
    is_fictional_phone,
)
from apps.families.models import Family, FamilyMember
from apps.programs.models import (
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import (
    STARTING_SHELTERS,
    CoordinatorAssignment,
    Shelter,
)
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer

REAL_PHONE = "+14258670101"
RADHA_PHONE = "+14258670102"
DUMMY_PHONE = "+14255550101"


class RealOnlyCleanupTests(TestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelters = {}
        for name in STARTING_SHELTERS:
            self.shelters[name] = Shelter.objects.create(
                program=self.program, name=name, city="Wrong",
                meals_needed=1)
        self.dummy_shelter = Shelter.objects.create(
            program=self.program, name="Maple Grove Shelter",
            city="Bellingham", meals_needed=40)
        # Real organizer + volunteer family.
        self.kamal = User.objects.create(
            phone=REAL_PHONE, name="Kamal Test",
            is_staff=True, is_superuser=True)
        self.radha = User.objects.create(
            phone=RADHA_PHONE, name="Radha Test")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.radha)
        CoordinatorAssignment.objects.create(
            user=self.kamal, shelter=self.shelters["Porchlight"])
        self.real_family = Family.objects.create(name=REAL_PHONE)
        FamilyMember.objects.create(
            family=self.real_family, user=self.kamal,
            name="Kamal Test", phone=REAL_PHONE, is_primary=True)
        # Stray fictional member inside the real family.
        FamilyMember.objects.create(
            family=self.real_family, name="Guest Fixture",
            phone=DUMMY_PHONE)
        ProgramMembership.objects.create(
            program=self.program, family=self.real_family)
        ServiceRecord.objects.create(
            family=self.real_family,
            shelter=self.shelters["Porchlight"],
            service_date=timezone.localdate() - timedelta(days=30),
            meals_served=120, source="import")
        # Dummy family/user/shelter data.
        self.dummy_user = User.objects.create(
            phone=DUMMY_PHONE, name="Fixture Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.dummy_user)
        self.dummy_family = Family.objects.create(
            name="Fixture family", is_demo=True)
        FamilyMember.objects.create(
            family=self.dummy_family, name="Fixture Person",
            phone="+14255550102", is_primary=True)
        ProgramMembership.objects.create(
            program=self.program, family=self.dummy_family)
        self.no_phone_family = Family.objects.create(name="No Phone")
        FamilyMember.objects.create(
            family=self.no_phone_family, name="No Phone")
        # Future real Sunday assigned to dummy -> reopened.
        next_sunday = timezone.localdate() + timedelta(
            days=(6 - timezone.localdate().weekday()) % 7 or 7)
        self.future_shift = Shift.objects.create(
            shelter=self.shelters["Porchlight"], date=next_sunday,
            status=Shift.Status.ASSIGNED, meals_needed=60)
        ShiftOffer.objects.create(
            shift=self.future_shift, family=self.dummy_family,
            status=ShiftOffer.Status.ACCEPTED)
        Shift.objects.create(
            shelter=self.dummy_shelter, date=next_sunday,
            status=Shift.Status.OPEN)

    def test_fictional_phone_detection(self):
        self.assertTrue(is_fictional_phone("+14255550199"))
        self.assertTrue(is_fictional_phone("+15550100001"))
        self.assertFalse(is_fictional_phone(REAL_PHONE))
        self.assertFalse(is_fictional_phone(""))

    def test_dry_run_writes_nothing(self):
        report = cleanup_real_only(dry_run=True)
        self.assertEqual(report["would_remove"]["dummy_shelters"], 1)
        self.assertEqual(report["would_remove"]["dummy_families"], 2)
        self.assertEqual(report["would_remove"]["dummy_users"], 1)
        self.assertTrue(Shelter.objects.filter(
            pk=self.dummy_shelter.pk).exists())
        self.assertTrue(Family.objects.filter(
            pk=self.dummy_family.pk).exists())

    def test_run_keeps_real_and_removes_dummy(self):
        with tempfile.TemporaryDirectory() as tmp, override_settings(
                MEDIA_ROOT=tmp):
            with patch.dict("os.environ", {"BACKUP_DIR": tmp}):
                report = cleanup_real_only(dry_run=False)
        self.assertEqual(report["after"]["shelters_total"], 5)
        self.assertEqual(
            set(report["after"]["shelter_names"]),
            set(STARTING_SHELTERS))
        self.assertFalse(Shelter.objects.filter(
            pk=self.dummy_shelter.pk).exists())
        self.assertFalse(Family.objects.filter(
            pk=self.dummy_family.pk).exists())
        self.assertFalse(Family.objects.filter(
            pk=self.no_phone_family.pk).exists())
        self.assertFalse(User.objects.filter(
            pk=self.dummy_user.pk).exists())
        # Real family kept, stray fictional member removed,
        # renamed from member, history kept.
        self.real_family.refresh_from_db()
        self.assertEqual(self.real_family.members.count(), 1)
        self.assertNotIn("425", self.real_family.name)
        self.assertEqual(
            ServiceRecord.objects.filter(
                family=self.real_family).count(), 1)
        # Organizers preserved.
        self.assertTrue(User.objects.filter(
            pk=self.kamal.pk, is_staff=True).exists())
        self.assertTrue(ProgramSupervisor.objects.filter(
            user=self.radha, is_active=True).exists())
        self.assertEqual(
            report["organizers_after"]["kamal"]["active"], 1)
        self.assertEqual(
            report["organizers_after"]["radha"]["supervisor"], 1)
        # Future Sunday reopened; real shelter details restored.
        self.future_shift.refresh_from_db()
        self.assertEqual(self.future_shift.status, Shift.Status.OPEN)
        porchlight = Shelter.objects.get(name="Porchlight")
        self.assertEqual(porchlight.city, "Bellevue")
        self.assertEqual(porchlight.meals_needed, 120)
        self.assertIn("sha256", report["backup"])
        # Idempotent second run.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
                "os.environ", {"BACKUP_DIR": tmp}):
            again = cleanup_real_only(dry_run=False)
        self.assertEqual(again["would_remove"]["dummy_families"], 0)
        self.assertEqual(again["after"]["shelters_total"], 5)
