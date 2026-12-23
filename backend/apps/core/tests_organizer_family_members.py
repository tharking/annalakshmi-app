"""Organizer volunteer detail: family members view/add/edit/remove
and WhatsApp consent status edit. Fictional 555 numbers only."""
from apps.communications.models import WhatsAppOptIn
from apps.families.models import FamilyMember
from apps.programs.models import Program, ProgramSupervisor

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class OrganizerFamilyMemberTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Members Program", slug="members-program",
            brand_name="Annalakshmi")
        self.organizer = make_user("+14255550801", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.family_user = make_user("+14255550802", "Priya Sharma")
        self.family, self.primary = make_family(
            "Sharma family", phone="+14255550802",
            user=self.family_user)
        self.primary.name = "Priya Sharma"
        self.primary.save(update_fields=["name", "updated_at"])
        join_program(self.family, self.program)
        auth(self.client, self.organizer)
        self.base = (f"/api/v1/programs/{self.program.slug}/members/"
                     f"{self.family.id}/family-members/")

    def test_detail_lists_members_without_dob(self):
        FamilyMember.objects.create(
            family=self.family, name="Rohan Sharma",
            relationship="spouse", phone="+14255550803")
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.family.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        members = resp.data["members"]
        self.assertEqual(len(members), 2)
        self.assertEqual(members[0]["name"], "Priya Sharma")
        self.assertTrue(members[0]["is_primary"])
        self.assertTrue(members[0]["has_login"])
        self.assertNotIn("date_of_birth", members[0])

    def test_add_edit_primary_and_remove_member(self):
        resp = self.client.post(self.base, {
            "name": "Rohan Sharma", "relationship": "spouse",
            "phone": "425-555-0803"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["phone"], "+14255550803")
        self.assertFalse(resp.data["phone_verified"])
        member_id = resp.data["id"]

        resp = self.client.patch(f"{self.base}{member_id}/", {
            "name": "Rohan S Sharma", "relationship": "partner",
            "is_primary": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["is_primary"])
        self.primary.refresh_from_db()
        self.assertFalse(self.primary.is_primary)

        # New primary cannot be removed or unset directly.
        resp = self.client.delete(f"{self.base}{member_id}/")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "primary_required")
        resp = self.client.patch(f"{self.base}{member_id}/", {
            "is_primary": False}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)

        # Make Priya primary again, then Rohan can be removed.
        resp = self.client.patch(f"{self.base}{self.primary.id}/", {
            "is_primary": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.delete(f"{self.base}{member_id}/")
        self.assertEqual(resp.status_code, 204, resp.data)
        self.assertFalse(FamilyMember.objects.filter(
            pk=member_id).exists())

    def test_one_number_one_family_validation(self):
        other, _ = make_family("Patel family", phone="+14255550804")
        join_program(other, self.program)
        # Another family's number: refused, no silent merge.
        resp = self.client.post(self.base, {
            "name": "Copy Patel", "relationship": "other",
            "phone": "+14255550804"}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"],
                         "phone_taken_by_volunteer")
        self.assertEqual(self.family.members.count(), 1)
        # Same family's number.
        resp = self.client.post(self.base, {
            "name": "Copy Priya", "relationship": "other",
            "phone": "+14255550802"}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"],
                         "phone_already_in_family")
        # A login number with no family member record.
        make_user("+14255550805", "Login Only")
        resp = self.client.post(self.base, {
            "name": "Login Only", "relationship": "other",
            "phone": "+14255550805"}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "phone_taken_by_user")
        # Invalid phone / relationship / name.
        for body, code in [
                ({"name": "Short Phone", "phone": "123"},
                 "invalid_phone"),
                ({"name": "Odd Relation",
                  "relationship": "neighbour"},
                 "invalid_relationship"),
                ({"name": "Me"}, "name_required")]:
            resp = self.client.post(self.base, body, format="json")
            self.assertEqual(resp.status_code, 400, resp.data)
            self.assertEqual(resp.data["code"], code)

    def test_minor_no_phone_and_family_keeps_a_number(self):
        resp = self.client.post(self.base, {
            "name": "Asha Sharma", "relationship": "child",
            "is_minor_override": True,
            "phone": "+14255550806"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"],
                         "minor_phone_not_allowed")
        resp = self.client.post(self.base, {
            "name": "Asha Sharma", "relationship": "child",
            "is_minor_override": True}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertTrue(resp.data["is_minor"])
        self.assertEqual(resp.data["phone"], "")

        # Clearing the family's only number is refused.
        solo, solo_primary = make_family(
            "Solo family", phone="+14255550807")
        join_program(solo, self.program)
        resp = self.client.patch(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{solo.id}/family-members/{solo_primary.id}/",
            {"phone": ""}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "family_needs_a_number")

    def test_linked_login_phone_cannot_change_here(self):
        resp = self.client.patch(f"{self.base}{self.primary.id}/", {
            "phone": "+14255550808"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "use_phone_change")
        # Name/relationship edits still work for linked members.
        resp = self.client.patch(f"{self.base}{self.primary.id}/", {
            "name": "Priya S Sharma"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["name"], "Priya S Sharma")

    def test_only_organizer_manages_members(self):
        auth(self.client, self.family_user)
        resp = self.client.post(self.base, {
            "name": "Rohan Sharma", "relationship": "spouse"},
            format="json")
        self.assertEqual(resp.status_code, 404, resp.data)
        resp = self.client.patch(f"{self.base}{self.primary.id}/", {
            "name": "Changed"}, format="json")
        self.assertEqual(resp.status_code, 404, resp.data)
        resp = self.client.delete(f"{self.base}{self.primary.id}/")
        self.assertEqual(resp.status_code, 404, resp.data)

    def test_whatsapp_consent_status_edit_with_basis(self):
        url = (f"/api/v1/programs/{self.program.slug}/members/"
               f"{self.family.id}/whatsapp-opt-in/")
        resp = self.client.post(url, {
            "status": "attested",
            "basis": "Agreed at the Sunday cooking party"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            resp.data["whatsapp_opt_in"]["status"], "attested")
        record = WhatsAppOptIn.objects.get(
            program=self.program, family=self.family)
        self.assertEqual(record.recorded_by, self.organizer)
        # Basis is mandatory.
        resp = self.client.post(url, {"status": "confirmed"},
                                format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "basis_required")
