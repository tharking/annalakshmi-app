"""merge_duplicates tests. Fictional people/555 numbers only."""
import io

from django.core.management import call_command
from rest_framework.authtoken.models import Token

from apps.families.models import Family, FamilyMember
from apps.programs.models import ProgramMembership, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import CookingParty, JoinRequest, ServiceRecord

from .tests import AnnalakshmiAPITestCase, make_user

PHONE_A = "+14255550130"
PHONE_B = "+14255550131"
PHONE_C = "+14255550132"


class MergeDuplicatesTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter_a = Shelter.objects.create(
            program=self.program, name="Fictional Shelter A",
            slug="fictional-a", meals_needed=50)
        self.shelter_b = Shelter.objects.create(
            program=self.program, name="Fictional Shelter B",
            slug="fictional-b", meals_needed=30)

    def family(self, name, phone=""):
        family = Family.objects.create(name=name)
        FamilyMember.objects.create(
            family=family, name=name, phone=phone, is_primary=True)
        ProgramMembership.objects.create(program=self.program,
                                         family=family)
        return family

    def service(self, family, shelter, date="2026-12-06", meals=50):
        return ServiceRecord.objects.create(
            family=family, shelter=shelter, service_date=date,
            kind=ServiceRecord.Kind.IMPORTED, meals_served=meals,
            source="import_real_data")

    def run_merge(self, **kwargs):
        out = io.StringIO()
        call_command("merge_duplicates", stdout=out, **kwargs)
        return out.getvalue()

    def test_same_full_name_multi_phone_merged_and_flagged(self):
        one = self.family("Asha Rao", phone=PHONE_A)
        two = self.family("asha rao ji", phone=PHONE_B)
        name_only = self.family("~Asha Rao")
        self.service(one, self.shelter_a)
        self.service(two, self.shelter_a)  # duplicate date/shelter
        self.service(name_only, self.shelter_b, date="2026-11-29")
        out = self.run_merge(skip_parties=True)
        self.assertIn("same_name_groups=1", out)
        self.assertIn("families_merged=2", out)
        self.assertIn("multi_phone_groups=1", out)
        survivors = Family.objects.filter(name__icontains="Asha Rao")
        self.assertEqual(survivors.count(), 1)
        survivor = survivors.get()
        self.assertEqual(
            set(survivor.members.values_list("phone", flat=True))
            - {""}, {PHONE_A, PHONE_B})
        self.assertIn("Core review", survivor.notes)
        # History combined, duplicate same date/shelter dropped.
        self.assertEqual(survivor.service_records.count(), 2)
        # Idempotent.
        out = self.run_merge(skip_parties=True)
        self.assertIn("families_merged=0", out)
        self.assertEqual(survivor.members.count(), 2)

    def test_unsafe_names_never_merged(self):
        self.family("Asha", phone=PHONE_A)
        self.family("Asha", phone=PHONE_B)
        self.family("Unknown Volunteer", phone=PHONE_C)
        self.family("Unknown Volunteer")
        self.family(PHONE_A, phone="+14255550133")
        self.family(PHONE_A, phone="+14255550134")
        out = self.run_merge(skip_parties=True)
        self.assertIn("families_merged=0", out)
        self.assertEqual(Family.objects.filter(name="Asha").count(), 2)
        self.assertEqual(
            Family.objects.filter(name="Unknown Volunteer").count(), 2)

    def test_same_sunday_cooks_linked_as_party(self):
        host = self.family("Host Person", phone=PHONE_A)
        guest = self.family("Guest Person", phone=PHONE_B)
        other = self.family("Other Person", phone=PHONE_C)
        self.service(host, self.shelter_a)
        self.service(host, self.shelter_b)  # served two shelters
        self.service(guest, self.shelter_b)
        self.service(other, self.shelter_a, date="2026-11-29")
        out = self.run_merge(skip_merge=True)
        self.assertIn("parties_created=1", out)
        self.assertIn("party_guests_added=1", out)
        self.assertIn("party_records_linked=3", out)
        self.assertIn("party_shelters_linked=2", out)
        party = CookingParty.objects.get()
        self.assertEqual(party.status, CookingParty.Status.COMPLETED)
        self.assertIn(party.host_family_id, {host.pk, guest.pk})
        self.assertEqual(
            JoinRequest.objects.filter(
                party=party, status="accepted").count(), 1)
        # No history duplicated: still 4 records, 3 linked.
        self.assertEqual(ServiceRecord.objects.count(), 4)
        self.assertEqual(
            ServiceRecord.objects.filter(party=party).count(), 3)
        # Idempotent.
        out = self.run_merge(skip_merge=True)
        self.assertIn("parties_created=0", out)
        self.assertIn("party_guests_added=0", out)
        self.assertIn("party_records_linked=0", out)
        self.assertEqual(CookingParty.objects.count(), 1)

    def test_dry_run_and_endpoint_staff_only(self):
        self.family("Asha Rao", phone=PHONE_A)
        self.family("Asha Rao", phone=PHONE_B)
        out = self.run_merge(dry_run=True)
        self.assertIn("families_merged=1", out)
        self.assertEqual(Family.objects.filter(name="Asha Rao").count(), 2)

        url = "/api/v1/admin/merge-duplicates/"
        self.assertEqual(self.client.post(url, {"mode": "dry-run"})
                         .status_code, 401)
        user = make_user(PHONE_C)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=user).key}")
        self.assertEqual(self.client.post(url, {"mode": "dry-run"})
                         .status_code, 403)
        staff = make_user("+14255550133")
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=staff).key}")
        response = self.client.post(url, {"mode": "run"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["counts"]["families_merged"], 1)
        self.assertNotIn(PHONE_A, str(response.data))
        self.assertNotIn("Asha", str(response.data))
