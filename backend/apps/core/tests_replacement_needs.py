"""O11a: an open substitute (replacement) request must appear in
Sundays Needs action for the organizer and for families, shelter
filter included, with Confirm substitute after a claim.

The mobile list folds replacements onto the Sunday card, so the
API must say: which primary card (linked shelters never list),
whether the viewer asked / claimed, whether they organize that
shelter (an organizer who does not volunteer cannot claim, but
must still see it), and exactly who may confirm a claim.
Fictional data only.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts.models import ReplacementRequest, Shift, ShiftOffer
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class ReplacementNeedsActionTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Needs Shelter", program=self.program, meals_needed=30)
        self.linked_shelter = Shelter.objects.create(
            name="Needs Linked Shelter", program=self.program,
            meals_needed=20)
        # Organizer with no family/volunteer profile at all.
        self.organizer = User.objects.create_user(
            phone="+14255550601", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.coord = User.objects.create_user(
            phone="+14255550602", name="Linked Coordinator")
        CoordinatorAssignment.objects.create(
            user=self.coord, shelter=self.linked_shelter)
        self.host_user = User.objects.create_user(
            phone="+14255550603", name="Host")
        self.host, _ = make_family(
            "Needs Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.other_user = User.objects.create_user(
            phone="+14255550604", name="Other")
        self.other, _ = make_family(
            "Needs Other Family", phone=self.other_user.phone,
            user=self.other_user)
        join_program(self.other, self.program)
        self.today = timezone.localdate()
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=14),
            meals_needed=30)
        assign_family(self.shift, self.host, "cook_delivery",
                      notify=False, group_nearby=False)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def _request_replacement(self, shift=None):
        shift = shift or self.shift
        offer = ShiftOffer.objects.get(
            shift=shift, family=self.host, status="accepted")
        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/offers/{offer.id}/request-replacement/",
            {"note": "Travel"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data["replacement"]

    def _replacement_row(self, user, status="open"):
        self.auth(user)
        rows = self.client.get(
            f"/api/v1/replacements/?program={self.program.slug}"
            f"&status={status}").data
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def _needs_ids(self, user, shelter=None):
        self.auth(user)
        url = "/api/v1/shifts/?view=needs_action"
        if shelter is not None:
            url += f"&shelter={shelter.id}"
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, resp.data)
        return [str(r["id"]) for r in resp.data]

    def test_open_request_visible_to_organizer_and_families(self):
        created = self._request_replacement()
        self.assertTrue(created["is_mine"])
        self.assertTrue(created["can_confirm"])
        self.assertFalse(created["can_coordinate_shelter"])
        self.assertEqual(created["primary_shift_id"], str(self.shift.id))

        # Organizer (not a volunteer): sees it, organizes the
        # shelter, and is a valid confirmer once claimed.
        row = self._replacement_row(self.organizer)
        self.assertFalse(row["is_mine"])
        self.assertFalse(row["is_claimed_by_me"])
        self.assertTrue(row["can_coordinate_shelter"])
        self.assertTrue(row["can_confirm"])

        # Requesting family and another volunteer family.
        row = self._replacement_row(self.host_user)
        self.assertTrue(row["is_mine"])
        self.assertTrue(row["can_confirm"])
        row = self._replacement_row(self.other_user)
        self.assertFalse(row["is_mine"])
        self.assertFalse(row["can_coordinate_shelter"])
        self.assertFalse(row["can_confirm"])

        # Needs action, shelter filter included, for organizer
        # and for both families.
        for user in (self.organizer, self.host_user, self.other_user):
            self.assertIn(str(self.shift.id), self._needs_ids(user))
            self.assertIn(str(self.shift.id),
                          self._needs_ids(user, shelter=self.shelter))

    def test_open_request_beyond_list_window_still_needs_action(self):
        far = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=140),
            meals_needed=30)
        assign_family(far, self.host, "cook_delivery",
                      notify=False, group_nearby=False)
        self._request_replacement(shift=far)
        # Outside the default 14-week Sundays window...
        self.auth(self.organizer)
        listed = [str(r["id"]) for r in self.client.get(
            "/api/v1/shifts/").data]
        self.assertNotIn(str(far.id), listed)
        # ...but Needs action (and its shelter filter) keeps it,
        # ranked ahead of plain confirmed Sundays.
        self.assertIn(str(far.id), self._needs_ids(self.organizer))
        self.assertIn(str(far.id),
                      self._needs_ids(self.organizer,
                                      shelter=self.shelter))
        self.assertIn(str(far.id), self._needs_ids(self.host_user))

    def test_linked_shelter_request_folds_onto_primary_card(self):
        linked = Shift.objects.create(
            shelter=self.linked_shelter, date=self.shift.date,
            meals_needed=20, primary_shift=self.shift)
        ShiftOffer.objects.create(
            shift=linked, family=self.host, status="accepted",
            role="cook_delivery")
        created = self._request_replacement(shift=linked)
        self.assertEqual(str(created["shift"]), str(linked.id))
        self.assertEqual(created["primary_shift_id"], str(self.shift.id))

        # The linked shelter's coordinator organizes that shelter.
        row = self._replacement_row(self.coord)
        self.assertTrue(row["can_coordinate_shelter"])
        self.assertTrue(row["can_confirm"])
        self.assertEqual(str(row["shelter"]["id"]),
                         str(self.linked_shelter.id))

        # Filtering Needs action to the linked shelter finds the
        # primary card (the linked shift never lists on its own).
        for user in (self.organizer, self.coord, self.host_user):
            ids = self._needs_ids(user, shelter=self.linked_shelter)
            self.assertIn(str(self.shift.id), ids)
            self.assertNotIn(str(linked.id), ids)

    def test_confirm_substitute_after_claim(self):
        created = self._request_replacement()
        req_id = created["id"]
        self.auth(self.other_user)
        resp = self.client.post(
            f"/api/v1/replacements/{req_id}/claim/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "claimed")
        # Claimant: waiting on confirm, cannot confirm their own claim.
        self.assertTrue(resp.data["is_claimed_by_me"])
        self.assertFalse(resp.data["can_confirm"])
        row = self._replacement_row(self.other_user, status="claimed")
        self.assertTrue(row["is_claimed_by_me"])
        # Requesting family and organizer: Confirm substitute.
        for user in (self.host_user, self.organizer):
            row = self._replacement_row(user, status="claimed")
            self.assertTrue(row["can_confirm"], row)
            self.assertIn(str(self.shift.id),
                          self._needs_ids(user, shelter=self.shelter))
        # Organizer confirms; assignment moves to the claimant.
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/replacements/{req_id}/confirm/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "confirmed")
        self.assertTrue(ShiftOffer.objects.filter(
            shift=self.shift, family=self.other,
            status="accepted").exists())
        self.assertFalse(ReplacementRequest.objects.filter(
            pk=req_id, status__in=["open", "claimed"]).exists())
