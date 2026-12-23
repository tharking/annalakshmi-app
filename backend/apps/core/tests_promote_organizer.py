"""Promote/demote organizer from volunteer detail. Organizer only:
volunteers and coordinator-only users get 404. Fictional numbers."""
from apps.families.models import FamilyMember
from apps.programs.models import Program, ProgramSupervisor
from apps.shelters.models import CoordinatorAssignment, Shelter

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class PromoteDemoteOrganizerTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Promote Program", slug="promote-program",
            brand_name="Annalakshmi")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", city="Bellevue",
            meals_needed=120)
        self.organizer = make_user("+14255550901", "Organizer One")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.family_user = make_user("+14255550902", "Priya Sharma")
        self.family, self.primary = make_family(
            "Sharma family", phone="+14255550902",
            user=self.family_user)
        join_program(self.family, self.program)
        self.url = (f"/api/v1/programs/{self.program.slug}/members/"
                    f"{self.family.id}/family-members/"
                    f"{self.primary.id}/organizer/")

    def test_organizer_promotes_and_demotes(self):
        auth(self.client, self.organizer)
        resp = self.client.post(self.url, {"action": "promote"},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["is_organizer"])
        self.assertTrue(ProgramSupervisor.objects.filter(
            program=self.program, user=self.family_user,
            is_active=True).exists())
        self.assertTrue(CoordinatorAssignment.objects.filter(
            user=self.family_user, shelter=self.shelter,
            is_active=True).exists())
        resp = self.client.post(self.url, {"action": "demote"},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["is_organizer"])
        self.assertFalse(ProgramSupervisor.objects.filter(
            program=self.program, user=self.family_user,
            is_active=True).exists())
        self.assertFalse(CoordinatorAssignment.objects.filter(
            user=self.family_user, is_active=True).exists())

    def test_volunteer_cannot_promote_self(self):
        auth(self.client, self.family_user)
        resp = self.client.post(self.url, {"action": "promote"},
                                format="json")
        self.assertEqual(resp.status_code, 404, resp.data)
        self.assertFalse(ProgramSupervisor.objects.filter(
            user=self.family_user, is_active=True).exists())

    def test_coordinator_only_cannot_promote(self):
        coordinator = make_user("+14255550903", "Coordinator Only")
        CoordinatorAssignment.objects.create(
            user=coordinator, shelter=self.shelter)
        auth(self.client, coordinator)
        resp = self.client.post(self.url, {"action": "promote"},
                                format="json")
        self.assertEqual(resp.status_code, 404, resp.data)

    def test_self_demote_and_last_organizer_refused(self):
        # Organizer is a member of their own family here.
        own_family, own_member = make_family(
            "Organizer family", phone="+14255550901",
            user=self.organizer)
        join_program(own_family, self.program)
        auth(self.client, self.organizer)
        url = (f"/api/v1/programs/{self.program.slug}/members/"
               f"{own_family.id}/family-members/{own_member.id}/"
               "organizer/")
        resp = self.client.post(url, {"action": "demote"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "self_demote")

    def test_minor_or_no_number_cannot_promote(self):
        child = FamilyMember.objects.create(
            family=self.family, name="Kid Sharma",
            relationship="child", is_minor_override=True)
        auth(self.client, self.organizer)
        url = (f"/api/v1/programs/{self.program.slug}/members/"
               f"{self.family.id}/family-members/{child.id}/organizer/")
        resp = self.client.post(url, {"action": "promote"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "number_required")
