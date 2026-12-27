"""Phase 5: shelter picks multi, closest by coarse ZIP, matching.
Fictional families only."""
from apps.accounts.models import User
from apps.communications.models import WhatsAppOptIn
from apps.shelters.closest import closest_shelter, serve_shelter_ids
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shifts.models import Shift
from apps.shifts.services import invite_ineligibility_reason

from .tests import AnnalakshmiAPITestCase, join_program, make_family
from .tests_shelter_grouping import next_sunday


class InviteEnginePhase5Tests(AnnalakshmiAPITestCase):
    def auth(self, user):
        from rest_framework.authtoken.models import Token
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def setUp(self):
        from apps.programs.models import get_default_program
        self.program = get_default_program()
        self.date = next_sunday()
        self.north = Shelter.objects.create(
            name="North Fictional", program=self.program,
            latitude=47.719, longitude=-122.165, meals_needed=26)
        self.south = Shelter.objects.create(
            name="South Fictional", program=self.program,
            latitude=47.324, longitude=-122.227, meals_needed=100)
        self.north_shift = Shift.objects.create(
            shelter=self.north, date=self.date, meals_needed=26)
        self.south_shift = Shift.objects.create(
            shelter=self.south, date=self.date, meals_needed=100)

    def make(self, name, phone, zip_code="", picks=()):
        user = User.objects.create_user(phone=phone, name=name)
        family, _ = make_family(name, phone=phone, user=user)
        family.home_zip = zip_code
        family.save(update_fields=["home_zip"])
        join_program(family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed", source="inbound_yes",
            auto_scheduling_enabled=True)
        for shelter in picks:
            ShelterVolunteer.objects.create(
                shelter=shelter, family=family, eligible=True,
                is_active=True, source=ShelterVolunteer.Source.SELF)
        return user, family

    def test_picks_restrict_auto_and_organizer(self):
        _u, fam = self.make("Pick Family", "+14255550601",
                            picks=[self.north])
        self.assertEqual(
            invite_ineligibility_reason(self.north_shift, fam, auto=True), "")
        self.assertEqual(
            invite_ineligibility_reason(self.south_shift, fam, auto=True),
            "shelter_mismatch")
        self.assertEqual(
            invite_ineligibility_reason(self.south_shift, fam, auto=False),
            "shelter_mismatch")

    def test_no_picks_closest_by_zip(self):
        _u, fam = self.make("Zip Family", "+14255550602",
                            zip_code="98012")
        self.assertEqual(closest_shelter(self.program, fam), self.north)
        self.assertEqual(serve_shelter_ids(self.program, fam),
                         {self.north.id})
        self.assertEqual(
            invite_ineligibility_reason(self.south_shift, fam, auto=True),
            "shelter_mismatch")

    def test_no_picks_no_zip_unrestricted(self):
        _u, fam = self.make("Open Family", "+14255550603")
        self.assertIsNone(serve_shelter_ids(self.program, fam))
        self.assertEqual(
            invite_ineligibility_reason(self.south_shift, fam, auto=True), "")

    def test_zip_private_and_validated(self):
        user, fam = self.make("Private Family", "+14255550604",
                              zip_code="98012")
        self.auth(user)
        resp = self.client.get("/api/v1/families/me/")
        self.assertEqual(resp.data["home_zip"], "98012")
        resp = self.client.patch("/api/v1/families/me/",
                                 {"home_zip": "123"}, format="json")
        self.assertEqual(resp.status_code, 400)
        _u2, other = self.make("Other Family", "+14255550605")
        self.auth(_u2)
        resp = self.client.get(f"/api/v1/families/{fam.id}/")
        if resp.status_code == 200:
            self.assertNotIn("home_zip", resp.data)
