"""Next Signup flags + substitute summary (Kamal, Jan 1 2027).

Server-computed action_items and replacement summary, Ring 2/3
scoping, cancel clears the Home chip flag, organizer assign
closes a live substitute request. Fictional data only.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.core.tests import AnnalakshmiAPITestCase, join_program, make_family
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter

from .models import ReplacementRequest, Shift, ShiftOffer
from .serializers import ShiftSerializer
from .services import (
    assign_family, replacement_summary, request_replacement,
    signup_action_items,
)


class ActionItemsTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Flags Shelter", program=self.program, meals_needed=30)
        self.today = timezone.localdate()
        self.host_user = User.objects.create_user(
            phone="+14255550801", name="Flags Host")
        self.host, _ = make_family(
            "Flags Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.other_user = User.objects.create_user(
            phone="+14255550802", name="Flags Other")
        self.other, _ = make_family(
            "Flags Other Family", phone=self.other_user.phone,
            user=self.other_user)
        join_program(self.other, self.program)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=30,
            supply_list=["Foil trays", "Napkins"])
        assign_family(self.shift, self.host, "cook",
                      notify=False, group_nearby=False)

    def kinds(self, items):
        return [i["kind"] for i in items]

    def test_host_flags_delivery_menu_supplies(self):
        self.shift.menu_items.clear()
        items = signup_action_items(
            self.shift, viewer_family=self.host, today=self.today)
        self.assertIn("open_role", self.kinds(items))
        self.assertIn("menu", self.kinds(items))
        supplies = [i for i in items if i["kind"] == "supplies"]
        self.assertRegex(
            supplies[0]["label"],
            r"^Supplies: \d+ of \d+ still unclaimed$")
        # Browsing volunteer: no team flags.
        self.assertEqual(signup_action_items(
            self.shift, viewer_family=self.other, today=self.today), [])

    def test_substitute_summary_scoping_and_offer_flag(self):
        offer = ShiftOffer.objects.get(
            shift=self.shift, family=self.host, status="accepted")
        req = request_replacement(
            offer, candidate_families=[self.other])
        mine = replacement_summary(
            self.shift, viewer_family=self.host)
        self.assertTrue(mine["is_mine"])
        self.assertEqual(mine["asked_count"], 1)
        # Ring 1 browsing family sees nothing.
        self.assertIsNone(replacement_summary(
            self.shift, viewer_family=self.other))
        items = signup_action_items(
            self.shift, viewer_family=self.host, today=self.today)
        self.assertEqual(items[0]["kind"], "substitute_looking")
        # Claim by a non-candidate path: set claimed directly.
        third, _ = make_family("Flags Third Family",
                               phone="+14255550803")
        join_program(third, self.program)
        req.claimed_by_family = third
        req.status = ReplacementRequest.Status.CLAIMED
        req.save()
        items = signup_action_items(
            self.shift, viewer_family=self.host, today=self.today)
        self.assertEqual(items[0]["kind"], "substitute_offer")
        self.assertIn("Flags Third Family", items[0]["label"])

    def test_cancel_clears_home_chip_flag(self):
        offer = ShiftOffer.objects.get(
            shift=self.shift, family=self.host, status="accepted")
        req = request_replacement(offer)
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/replacements/{req.id}/cancel/", {},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        offer.refresh_from_db()
        self.assertIsNone(offer.replacement_requested_at)

    def test_organizer_assign_closes_request(self):
        offer = ShiftOffer.objects.get(
            shift=self.shift, family=self.host, status="accepted")
        req = request_replacement(offer)
        assign_family(self.shift, self.other, "cook",
                      notify=False, group_nearby=False)
        req.refresh_from_db()
        self.assertEqual(req.status,
                         ReplacementRequest.Status.CONFIRMED)
        self.assertEqual(req.claimed_by_family_id, self.other.id)

    def test_serializer_and_home_payload_carry_flags(self):
        data = ShiftSerializer(
            self.shift, context={"user": self.host_user}).data
        self.assertIn("action_items", data)
        self.assertIn("replacement", data)
        self.assertTrue(data["action_items"])
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
        nxt = resp.data["volunteer"]["next_shift"]
        self.assertTrue(nxt["action_items"])
        self.assertIn("replacement", nxt)

    def test_post_flag_organizer_only(self):
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.READY_FOR_POST,
            date=self.today - timedelta(days=1))
        self.shift.refresh_from_db()
        self.assertNotIn("post", self.kinds(signup_action_items(
            self.shift, viewer_family=self.host, today=self.today)))
        self.assertIn("post", self.kinds(signup_action_items(
            self.shift, viewer_family=None, is_organizer=True,
            today=self.today)))
