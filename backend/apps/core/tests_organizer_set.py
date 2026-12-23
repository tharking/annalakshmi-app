"""Organizer set tests: five named organizers, everyone else
volunteer only. Fictional 555 numbers; nobody is messaged."""
from django.test import TestCase

from apps.accounts.models import User
from apps.core.organizer_set import set_organizers
from apps.families.models import Family
from apps.programs.models import (
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import CoordinatorAssignment, Shelter

NAMES = ["Preeti Example", "Meenakshi Example", "Hemant Example",
         "Amit Example", "Kamal Example"]


class OrganizerSetTests(TestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", city="Bellevue",
            meals_needed=120)
        self.users = {}
        for i, name in enumerate(NAMES + ["Radha Example", "Other Example"]):
            user = User.objects.create(
                phone=f"+142555501{i:02d}", name=name)
            self.users[name] = user
            ProgramSupervisor.objects.create(
                program=self.program, user=user)
            CoordinatorAssignment.objects.create(
                user=user, shelter=self.shelter)
        self.family = Family.objects.create(name="Other Example family")
        ProgramMembership.objects.create(
            program=self.program, family=self.family)

    def test_run_keeps_five_and_volunteers_untouched(self):
        report = set_organizers(dry_run=False)
        self.assertEqual(report["matched_names"], NAMES)
        self.assertEqual(report["before"]["active_supervisors"], 7)
        self.assertEqual(report["after"]["active_supervisors"], 5)
        self.assertEqual(report["after"]["active_coordinator_users"], 5)
        self.assertEqual(report["after"]["active_families"],
                         report["before"]["active_families"])
        self.assertEqual(report["after"]["active_memberships"], 1)
        # Grants deactivated, not deleted.
        self.assertEqual(ProgramSupervisor.objects.count(), 7)
        self.assertEqual(CoordinatorAssignment.objects.count(), 7)

    def test_dry_run_changes_nothing(self):
        report = set_organizers(dry_run=True)
        self.assertEqual(report["would_deactivate_supervisors"], 2)
        self.assertEqual(
            ProgramSupervisor.objects.filter(is_active=True).count(), 7)

    def test_ambiguous_match_aborts(self):
        extra = User.objects.create(
            phone="+14255550199", name="Amit Second")
        ProgramSupervisor.objects.create(
            program=self.program, user=extra)
        with self.assertRaises(ValueError):
            set_organizers(dry_run=False)
        self.assertEqual(
            ProgramSupervisor.objects.filter(is_active=True).count(), 8)
