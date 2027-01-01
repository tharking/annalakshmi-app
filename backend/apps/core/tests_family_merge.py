"""Family merge rule (Kamal, Dec 20, 2026): adding a family-member
number that already exists (volunteer / user / another family)
merges into ONE family after explicit confirm_merge (never
silently); history and awards combine; re-adding is idempotent. Fictional 555 numbers only."""
from datetime import timedelta
from importlib import import_module

from django.apps import apps
from django.utils import timezone

from apps.communications.models import NotificationLog
from apps.families.models import Consent, Family, FamilyMember, VolunteerHours
from apps.programs.models import Program, ProgramMembership
from apps.recognition.services import award_rankings
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class FamilyMergeTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = Program.objects.create(
            name="Program A", slug="program-a", brand_name="Annalakshmi A")
        self.shelter = Shelter.objects.create(
            program=self.program, name="A One", meals_needed=50)
        self.me = make_user("+14255554001", "Me")
        self.my_family, _ = make_family(
            "My Family", phone="+14255554001", user=self.me)
        join_program(self.my_family, self.program)
        ServiceRecord.objects.create(
            family=self.my_family, shelter=self.shelter,
            service_date=self.today - timedelta(days=21), meals_served=50)
        auth(self.client, self.me)

    def add_member(self, phone, name="Spouse", relationship="spouse",
                   confirm=True):
        body = {"name": name, "relationship": relationship,
                "phone": phone}
        if confirm:
            body["confirm_merge"] = True
        return self.client.post("/api/v1/families/me/members/", body,
            format="json")

    def test_add_existing_volunteer_merges_history(self):
        other, member = make_family("Other Family", phone="+14255554002")
        join_program(other, self.program)
        Consent.objects.create(member=member, kind="hide_phone", granted=True)
        ServiceRecord.objects.create(
            family=other, shelter=self.shelter,
            service_date=self.today - timedelta(days=14), meals_served=60)
        resp = self.add_member("+14255554002")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["merged"])
        self.assertFalse(Family.objects.filter(pk=other.pk).exists())
        member.refresh_from_db()
        self.assertEqual(member.family, self.my_family)
        self.assertEqual(member.relationship, "spouse")
        # History combined for the one family; awards count it.
        self.assertEqual(ServiceRecord.objects.filter(
            family=self.my_family).count(), 2)
        ranking = {r["family_id"]: r
                   for r in award_rankings(program=self.program)}
        self.assertEqual(
            ranking[str(self.my_family.id)]["services_last_12m"], 2)
        self.assertEqual(ranking[str(self.my_family.id)]["meals_served"], 110)
        # Privacy opt-out preserved, merge noted, person notified.
        self.assertTrue(member.consents.get(kind="hide_phone").granted)
        self.my_family.refresh_from_db()
        self.assertIn("Merged family 'Other Family'", self.my_family.notes)
        self.assertNotIn("+14255554001", self.my_family.notes)
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255554002").exists())
        # Idempotent re-add: no duplicate member/family.
        resp = self.add_member("+14255554002")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["already_member"])
        self.assertEqual(FamilyMember.objects.filter(
            phone="+14255554002").count(), 1)
        self.assertEqual(Family.objects.count(), 1)

    def test_add_existing_user_in_another_family_merges(self):
        spouse_user = make_user("+14255554003", "Spouse User")
        other, member = make_family(
            "Spouse Family", phone="+14255554003", user=spouse_user)
        join_program(other, self.program)
        ServiceRecord.objects.create(
            family=other, shelter=self.shelter,
            service_date=self.today - timedelta(days=7), meals_served=40)
        resp = self.add_member("+14255554003")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["merged"])
        member.refresh_from_db()
        self.assertEqual(member.family, self.my_family)
        self.assertEqual(member.user, spouse_user)
        self.assertEqual(ServiceRecord.objects.filter(
            family=self.my_family).count(), 2)
        # Membership deduped to one active row for the program.
        self.assertEqual(ProgramMembership.objects.filter(
            program=self.program, family=self.my_family,
            status="active").count(), 1)

    def test_add_existing_user_without_family_links(self):
        lone = make_user("+14255554004", "Lone User")
        resp = self.add_member("+14255554004", name="")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["linked_existing_user"])
        member = FamilyMember.objects.get(phone="+14255554004")
        self.assertEqual(member.family, self.my_family)
        self.assertEqual(member.user, lone)
        self.assertEqual(member.name, "Lone User")


    def test_member_fold_keeps_hours_and_payment_handles(self):
        # Same person twice: name-only spouse here, phone record with
        # hours in her own family. Folding must not cascade-delete
        # her volunteer hours, and blank payment/ZIP fields fill in.
        FamilyMember.objects.create(
            family=self.my_family, name="Priya Sharma",
            relationship="spouse")
        other, member = make_family(
            "Priya Family", phone="+14255554005")
        member.name = "Priya Sharma"
        member.save(update_fields=["name"])
        other.venmo_handle = "@priya"
        other.home_zip = "98004"
        other.save(update_fields=["venmo_handle", "home_zip"])
        join_program(other, self.program)
        VolunteerHours.objects.create(
            member=member, date=self.today - timedelta(days=7),
            hours=3, description="Signup: A One", status="approved")
        resp = self.add_member("+14255554005", name="Priya Sharma")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["merged"])
        priya = FamilyMember.objects.get(phone="+14255554005")
        self.assertEqual(priya.family, self.my_family)
        self.assertEqual(
            VolunteerHours.objects.filter(member=priya).count(), 1)
        self.my_family.refresh_from_db()
        self.assertEqual(self.my_family.venmo_handle, "@priya")
        self.assertEqual(self.my_family.home_zip, "98004")

    def test_saved_merge_notes_are_scrubbed(self):
        typed = "Merged family 'Typed' (x) into this family by hand."
        old = ("Merged family 'Old Family' "
               "(123e4567-e89b-12d3-a456-426614174000) into this "
               "family by +14255554001.")
        Family.objects.filter(pk=self.my_family.pk).update(
            notes=f"{typed}\n{old}")
        import_module(
            "apps.families.migrations.0018_family_merge_note_format"
        ).rewrite(apps, None)
        self.my_family.refresh_from_db()
        self.assertEqual(
            self.my_family.notes,
            f"{typed}\nMerged family 'Old Family' "
            "(123e4567-e89b-12d3-a456-426614174000) into this family.")
