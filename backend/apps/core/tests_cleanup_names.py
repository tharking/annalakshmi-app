"""cleanup_names tests. Fictional people/555 numbers only."""
import io
import tempfile
from pathlib import Path

from django.core.management import call_command
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.families.models import Family, FamilyMember
from apps.programs.models import ProgramMembership, get_default_program
from apps.shifts.models import ServiceRecord

from .tests import AnnalakshmiAPITestCase, make_user

PHONE_A = "+14255550120"
PHONE_B = "+14255550121"
PHONE_C = "+14255550122"


class CleanupNamesTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()

    def family(self, name, member_name=None, phone=""):
        family = Family.objects.create(name=name)
        FamilyMember.objects.create(
            family=family, name=member_name or name, phone=phone,
            is_primary=True)
        ProgramMembership.objects.create(program=self.program,
                                         family=family)
        return family

    def run_cleanup(self, **kwargs):
        out = io.StringIO()
        call_command("cleanup_names", stdout=out, **kwargs)
        return out.getvalue()

    def test_splits_comma_names_into_members_history_stays(self):
        family = self.family("Asha Rao, vikram, Meena Rao / Kabir",
                             phone=PHONE_A)
        ServiceRecord.objects.create(
            family=family, service_date="2026-12-06",
            kind=ServiceRecord.Kind.IMPORTED, meals_served=50)
        self.run_cleanup()
        family.refresh_from_db()
        self.assertEqual(family.name, "Asha Rao")
        names = set(family.members.values_list("name", flat=True))
        self.assertEqual(names, {"Asha Rao", "Vikram", "Meena Rao",
                                 "Kabir"})
        self.assertEqual(family.service_records.count(), 1)
        # Idempotent: second run adds nobody.
        out = self.run_cleanup()
        self.assertIn("members_added=0", out)
        self.assertEqual(family.members.count(), 4)

    def test_phone_name_resolved_and_remaining_flagged(self):
        resolved = self.family(PHONE_A, phone=PHONE_A)
        unresolved = self.family(PHONE_B, phone=PHONE_B)
        User.objects.create(phone=PHONE_A, name=PHONE_A)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "resolved.csv"
            path.write_text(
                f"phone,resolved_name\n{PHONE_A},Fictional Person\n")
            out = self.run_cleanup(resolved_names=str(path))
        resolved.refresh_from_db()
        unresolved.refresh_from_db()
        self.assertEqual(resolved.name, "Fictional Person")
        self.assertEqual(resolved.members.first().name, "Fictional Person")
        self.assertEqual(User.objects.get(phone=PHONE_A).name,
                         "Fictional Person")
        self.assertEqual(unresolved.name, PHONE_B)
        self.assertIn("Name needed", unresolved.notes)
        self.assertIn("phone_name_families_before=2", out)
        self.assertIn("phone_name_families_after=1", out)

    def test_tilde_stripped_and_variant_merged_safely(self):
        with_phone = self.family("~Divya Fictional", phone=PHONE_A)
        name_only = self.family("Divya Fictional ji")
        ServiceRecord.objects.create(
            family=name_only, service_date="2026-11-29",
            kind=ServiceRecord.Kind.IMPORTED, meals_served=30)
        # Namesakes with two phones: left for a human.
        self.family("Same Name", phone=PHONE_B)
        self.family("Same Name", phone=PHONE_C)
        out = self.run_cleanup()
        with_phone.refresh_from_db()
        self.assertEqual(with_phone.name, "Divya Fictional")
        self.assertFalse(Family.objects.filter(pk=name_only.pk).exists())
        self.assertEqual(with_phone.service_records.count(), 1)
        self.assertIn("variant_families_merged=1", out)
        self.assertIn("variant_groups_left_for_human=1", out)
        self.assertEqual(
            Family.objects.filter(name="Same Name").count(), 2)

    def test_dry_run_writes_nothing_and_endpoint_staff_only(self):
        family = self.family("Asha Rao, Vikram Rao", phone=PHONE_A)
        out = self.run_cleanup(dry_run=True)
        self.assertIn("multi_person_families=1", out)
        family.refresh_from_db()
        self.assertEqual(family.name, "Asha Rao, Vikram Rao")
        self.assertEqual(family.members.count(), 1)

        url = "/api/v1/admin/cleanup-names/"
        self.assertEqual(self.client.post(url, {"mode": "dry-run"})
                         .status_code, 401)
        user = make_user(PHONE_B)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=user).key}")
        self.assertEqual(self.client.post(url, {"mode": "dry-run"})
                         .status_code, 403)
        staff = make_user(PHONE_C)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=staff).key}")
        response = self.client.post(url, {"mode": "run"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["counts"]["members_added"], 1)
        self.assertNotIn(PHONE_A, str(response.data))
