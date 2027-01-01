"""Issue #73: shelter address required, optional volunteer notes.

Address + notes visible to signed-in volunteers pre-signup;
contact stays Signup team + organizers; empty notes fine.
Fictional data only.
"""
from apps.shelters.models import Shelter
from apps.shifts.services import assign_family

from .tests_ux_batch_dec23 import Dec23Base, auth


class ShelterDetailsTests(Dec23Base):
    def test_address_required_and_missing_flag(self):
        auth(self.client, self.organizer)
        resp = self.client.post("/api/v1/shelters/", {
            "name": "No Address Shelter",
            "program_slug": self.program.slug}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("address", resp.data)
        blank = Shelter.objects.create(
            name="Blank Address Shelter", program=self.program)
        resp = self.client.get(
            f"/api/v1/shelters/?program={self.program.slug}")
        row = [r for r in resp.data if r["id"] == str(blank.id)][0]
        self.assertTrue(row["address_missing"])
        # Unrelated patch is not blocked, flag stays; saving the
        # edit form with a blank address is blocked.
        resp = self.client.patch(
            f"/api/v1/shelters/{blank.id}/",
            {"city": "Bellevue"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["address_missing"])
        resp = self.client.patch(
            f"/api/v1/shelters/{blank.id}/",
            {"address": ""}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        resp = self.client.patch(
            f"/api/v1/shelters/{blank.id}/",
            {"address": "9 Shelter Way"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["address_missing"])

    def test_notes_signed_in_only_contact_team_only(self):
        self.shelter.notes = "Use side entrance. Foil trays please."
        self.shelter.save(update_fields=["notes"])
        shift = self.sunday()
        # Signed-in volunteer, pre-signup: address + notes, no contact.
        auth(self.client, self.guest_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["shelter"]["address"],
                         "100 Shelter Way")
        self.assertEqual(resp.data["shelter"]["notes"],
                         "Use side entrance. Foil trays please.")
        self.assertNotIn("contact_phone", resp.data["shelter"])
        self.assertIsNone(resp.data["delivery_details"])
        # Anonymous: notes hidden.
        self.client.credentials()
        resp = self.client.get(
            f"/api/v1/shelters/?program={self.program.slug}")
        row = [r for r in resp.data
               if r["id"] == str(self.shelter.id)][0]
        self.assertEqual(row["notes"], "")
        self.assertNotIn("contact_phone", row)

    def test_dropoff_notes_and_empty_notes(self):
        shift = self.sunday()
        assign_family(shift, self.host, "cook")
        assign_family(shift, self.driver, "delivery")
        auth(self.client, self.driver_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        drop = resp.data["delivery_details"]["dropoffs"][0]
        self.assertEqual(drop["notes"], "")
        self.assertEqual(drop["contact_phone"], "+14255550999")
        # Drop-off instructions are Ring 2, separate from
        # volunteer notes (Ring 1).
        self.shelter.dropoff_instructions = "Ring bell twice."
        self.shelter.save(update_fields=["dropoff_instructions"])
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        drop = resp.data["delivery_details"]["dropoffs"][0]
        self.assertEqual(drop["dropoff_instructions"],
                         "Ring bell twice.")
        self.assertEqual(drop["notes"], "Ring bell twice.")
