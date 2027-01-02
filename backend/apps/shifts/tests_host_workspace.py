"""Host workspace PR2-5 (Kamal, Jan 1 2027). Fictional data only."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.core.tests import AnnalakshmiAPITestCase, join_program, make_family
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter

from .models import Shift, ShiftOffer
from .serializers import ShiftSerializer
from .services import assign_family, slot_open


class HostPlanTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Plan Shelter", program=self.program, meals_needed=30)
        self.today = timezone.localdate()
        self.host_user = User.objects.create_user(
            phone="+14255550901", name="Plan Host")
        self.host, _ = make_family(
            "Plan Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.host.zelle_handle = "family-default-zelle"
        self.host.save()
        self.other_user = User.objects.create_user(
            phone="+14255550902", name="Plan Other")
        self.other, _ = make_family(
            "Plan Other Family", phone=self.other_user.phone,
            user=self.other_user)
        join_program(self.other, self.program)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=30, supply_list=["Foil trays"])
        assign_family(self.shift, self.host, "cook",
                      notify=False, group_nearby=False)
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_host_plan_ring_scoping_and_signup_payment(self):
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/", {
                "cooking_location_type": "other",
                "cooking_location_text": "Community hall kitchen",
                "pickup_time": "10:30",
                "pickup_place": "Hall side door",
                "pickup_note": "Ring the bell",
                "payment_scope": "signup_only",
                "signup_paypal_handle": "signup-only-paypal",
                "contributor_cap": 1,
            }, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        plan = resp.data["host_plan"]
        self.assertEqual(plan["pickup_place"], "Hall side door")
        self.assertEqual(plan["shelters"][0]["meals_needed"], 30)
        self.assertEqual(
            resp.data["payment_handles"]["paypal"],
            "signup-only-paypal")
        self.assertEqual(
            resp.data["payment_handles"]["scope"], "signup_only")
        # Ring 1 browsing: toggles/cap only, no pickup/payment.
        self.shift.refresh_from_db()
        browsing = ShiftSerializer(
            self.shift, context={"user": self.other_user}).data
        self.assertEqual(browsing["host_plan"]["pickup_place"], "")
        self.assertIsNone(browsing["host_plan"]["pickup_time"])
        self.assertIsNone(browsing["payment_handles"])
        self.assertEqual(browsing["host_plan"]["contributor_cap"], 1)

    def test_cap_and_toggles_enforced_on_instant_join(self):
        self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributor_cap": 1}, format="json")
        assign_family(self.shift, self.other, "contributor",
                      notify=False, group_nearby=False)
        self.shift.refresh_from_db()
        self.assertFalse(slot_open(self.shift, "contributor"))
        third_user = User.objects.create_user(
            phone="+14255550903", name="Plan Third")
        third, _ = make_family(
            "Plan Third Family", phone=third_user.phone,
            user=third_user)
        join_program(third, self.program)
        token, _ = Token.objects.get_or_create(user=third_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/apply/",
            {"role": "contributor"}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("full", resp.data["detail"])
        # Cap below current contributors is refused.
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributor_cap": 0}, format="json")
        self.assertEqual(resp.status_code, 400)
        # Closing delivery blocks delivery join, not host+delivery.
        self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"delivery_help_needed": False}, format="json")
        self.shift.refresh_from_db()
        self.assertFalse(self.shift.delivery_open)
        self.assertFalse(slot_open(self.shift, "delivery"))

    def test_only_host_or_organizer_edits_and_handed_over(self):
        token, _ = Token.objects.get_or_create(user=self.other_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributors_open": False}, format="json")
        self.assertEqual(resp.status_code, 403)
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/handed-over/", {},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["host_plan"]["handed_over"])
        self.assertTrue(ShiftOffer.objects.filter(
            shift=self.shift, family=self.host,
            status="accepted").exists())
