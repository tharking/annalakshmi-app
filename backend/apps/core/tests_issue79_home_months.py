"""Issue #79: Home next/history/help + Signups matching months."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.core.tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    ServiceRecord,
    Shift,
    ShiftApplication,
    ShiftOffer,
)


def month(day):
    return day.strftime("%Y-%m")


class Issue79MonthsTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            program=self.program, name="Harbor Shelter", city="Bellevue")
        self.other_shelter = Shelter.objects.create(
            program=self.program, name="Garden Shelter", city="Kirkland")
        self.user = make_user("+14255550801", "Mine One")
        self.family, _ = make_family(
            "Mine Family", phone="+14255550801", user=self.user)
        join_program(self.family, self.program)
        self.other, _ = make_family("Other Family", phone="+14255550802")
        join_program(self.other, self.program)
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

        def shift(days, shelter=None, status="open"):
            return Shift.objects.create(
                shelter=shelter or self.shelter,
                date=self.today + timedelta(days=days), status=status)

        self.past_mine = shift(-70, status="completed")
        ShiftOffer.objects.create(
            shift=self.past_mine, family=self.family, role="cook",
            status="completed")
        self.past_other = shift(-100, status="completed")
        ShiftOffer.objects.create(
            shift=self.past_other, family=self.other, role="cook",
            status="completed")
        self.past_open = shift(-160)
        self.future_open = shift(40)
        ShiftApplication.objects.create(
            shift=self.future_open, family=self.family, role="cook")
        self.contributor_only = shift(-40, status="completed")
        ShiftOffer.objects.create(
            shift=self.contributor_only, family=self.other, role="cook",
            status="completed")
        ShiftOffer.objects.create(
            shift=self.contributor_only, family=self.family,
            role="contributor", status="completed")
        self.future_hosted = shift(100)
        ShiftOffer.objects.create(
            shift=self.future_hosted, family=self.other, role="cook",
            status="accepted")
        CookingParty.objects.create(
            host_family=self.other, program=self.program,
            shift=self.future_hosted, title="Hosted party",
            date=self.future_hosted.date)
        self.future_mine_delivery = shift(160, status="assigned")
        ShiftOffer.objects.create(
            shift=self.future_mine_delivery, family=self.other,
            role="cook", status="accepted")
        ShiftOffer.objects.create(
            shift=self.future_mine_delivery, family=self.family,
            role="delivery", status="accepted")
        self.party_only = CookingParty.objects.create(
            host_family=self.other, program=self.program,
            title="Open party", date=self.today + timedelta(days=220))
        self.party_joined = CookingParty.objects.create(
            host_family=self.other, program=self.program,
            title="Joined party", date=self.today + timedelta(days=250))
        JoinRequest.objects.create(
            party=self.party_joined, family=self.family,
            status="accepted")
        # Grouped future Signup: linked shelter filter finds primary.
        self.grouped = shift(280)
        self.linked = Shift.objects.create(
            shelter=self.other_shelter, date=self.grouped.date,
            primary_shift=self.grouped)

    def months(self, query=""):
        resp = self.client.get(
            f"/api/v1/shifts/months/?program={self.program.slug}{query}")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data["months"]

    def test_no_filter_months_exclude_past_open(self):
        months = self.months()
        self.assertIn(month(self.past_mine.date), months)
        self.assertNotIn(month(self.party_only.date), months)
        self.assertNotIn(month(self.past_open.date), months)

    def test_mine_months(self):
        months = self.months("&mine=mine")
        self.assertIn(month(self.past_mine.date), months)
        # A legacy pending application is not Mine any more.
        self.assertNotIn(month(self.future_open.date), months)
        self.assertIn(month(self.future_mine_delivery.date), months)
        self.assertNotIn(month(self.party_joined.date), months)
        # Contributor-only Signup is Mine too.
        self.assertIn(month(self.contributor_only.date), months)
        self.assertNotIn(month(self.past_other.date), months)
        self.assertNotIn(month(self.party_only.date), months)

    def test_needs_and_match_modes(self):
        self.assertEqual(
            self.months("&needs=needs_host"),
            sorted({month(self.future_open.date),
                    month(self.grouped.date)}))
        delivery = self.months("&needs=needs_delivery")
        self.assertIn(month(self.future_hosted.date), delivery)
        self.assertNotIn(month(self.future_mine_delivery.date), delivery)
        both = self.months("&needs=needs_delivery&mine=mine&match=all")
        self.assertEqual(both, [])
        either = self.months("&needs=needs_host&mine=mine&match=any")
        self.assertIn(month(self.past_mine.date), either)
        self.assertIn(month(self.grouped.date), either)

    def test_shelter_and_has_host(self):
        self.assertEqual(
            self.months(f"&shelter={self.other_shelter.id}"),
            [month(self.grouped.date)])
        for query in ("&has_host=true", "&cook_together=true"):
            together = self.months(query)
            self.assertIn(month(self.future_hosted.date), together)
            self.assertNotIn(month(self.party_only.date), together)
            self.assertNotIn(month(self.future_open.date), together)

    def test_when_past_upcoming_months(self):
        upcoming = self.months("&when=upcoming")
        self.assertIn(month(self.future_open.date), upcoming)
        self.assertNotIn(month(self.party_only.date), upcoming)
        self.assertNotIn(month(self.past_mine.date), upcoming)
        past = self.months("&when=past")
        self.assertIn(month(self.past_mine.date), past)
        self.assertIn(month(self.contributor_only.date), past)
        self.assertNotIn(month(self.future_open.date), past)
        self.assertNotIn(month(self.party_only.date), past)
        # Assign-families preset: upcoming + needs host/delivery.
        assign = self.months(
            "&when=upcoming&needs=needs_host,needs_delivery")
        self.assertIn(month(self.future_open.date), assign)
        self.assertIn(month(self.future_hosted.date), assign)
        self.assertNotIn(month(self.past_mine.date), assign)
        self.assertNotIn(month(self.future_mine_delivery.date), assign)

    def test_invalid_filter_400(self):
        resp = self.client.get("/api/v1/shifts/months/?needs=bogus")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.get("/api/v1/shifts/months/?when=bogus")
        self.assertEqual(resp.status_code, 400)


class Issue79HomeTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            program=self.program, name="Harbor Shelter", city="Bellevue")
        self.user = make_user("+14255550811", "Home One")
        self.family, _ = make_family(
            "Home Family", phone="+14255550811", user=self.user)
        join_program(self.family, self.program)
        self.other, _ = make_family("Host Family", phone="+14255550812")
        join_program(self.other, self.program)
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def volunteer(self):
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data["volunteer"]

    def test_help_only_without_next_or_action_and_never_menu(self):
        # Hosted, delivery filled, no menu: menu alone is not help.
        hosted = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            status="assigned")
        ShiftOffer.objects.create(
            shift=hosted, family=self.other, role="cook_delivery",
            status="accepted")
        CookingParty.objects.create(
            host_family=self.other, program=self.program, shift=hosted,
            title="Hosted", date=hosted.date)
        open_shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=14))
        vol = self.volunteer()
        self.assertEqual(
            [x["shift_id"] for x in vol["help_signups"]],
            [str(open_shift.id)])
        self.assertEqual(vol["joinable_signups"], [])
        self.assertIsNone(vol["history"]["last_signup_date"])

        # A next Signup suppresses needing-help entirely.
        mine = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=21),
            status="assigned")
        ShiftOffer.objects.create(
            shift=mine, family=self.family, role="cook", status="accepted")
        vol = self.volunteer()
        self.assertEqual(vol["help_signups"], [])

    def test_last_signup_date_is_card_not_imported_service(self):
        ServiceRecord.objects.create(
            family=self.family, shelter=self.shelter,
            service_date=self.today - timedelta(days=10), meals_served=50)
        past = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=40),
            status="completed")
        ShiftOffer.objects.create(
            shift=past, family=self.family, role="delivery",
            status="completed")
        vol = self.volunteer()
        self.assertEqual(
            vol["history"]["last_signup_date"], past.date.isoformat())
        self.assertGreater(
            vol["history"]["last_served"], past.date.isoformat())
