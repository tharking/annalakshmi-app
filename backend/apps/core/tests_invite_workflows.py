"""Invite workflow regressions: expiry, alternate role/date,
contributor unassign, shared-link expiry. Fictional data."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter
from apps.shifts import services
from apps.shifts.models import Shift, ShiftOffer

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class InviteWorkflowTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Workflow Shelter", program=self.program, meals_needed=30)
        self.user = User.objects.create_user(
            phone="+14255550701", name="Workflow")
        self.family, _ = make_family(
            "Workflow Family", phone=self.user.phone, user=self.user)
        join_program(self.family, self.program)
        self.today = timezone.localdate()
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=14),
            meals_needed=30)
        token, _ = Token.objects.get_or_create(user=self.user)
        self.host_user = User.objects.create_user(
            phone="+14255550709", name="Workflow Host")
        self.host, _ = make_family(
            "Workflow Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_expired_invite_cannot_accept(self):
        offer = services.create_invite(
            self.shift, self.family, role="delivery")
        offer.expires_at = timezone.now() - timedelta(minutes=1)
        offer.save(update_fields=["expires_at"])
        with self.assertRaises(services.AcceptOfferError) as ctx:
            services.accept_offer(offer)
        self.assertEqual(ctx.exception.code, "offer_expired")

    def test_alternate_keeps_delivery_role_and_other_date(self):
        offer = services.create_invite(
            self.shift, self.family, role="delivery")
        services.decline_offer(offer, reason="skip")
        alt = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=21),
            meals_needed=30)
        services.assign_family(alt, self.host, "cook",
                               notify=False, group_nearby=False)
        other = Shelter.objects.create(
            name="Other Shelter", program=self.program, meals_needed=30)
        same_day = Shift.objects.create(
            shelter=other, date=self.shift.date, meals_needed=30)
        alternates = services.alternate_shifts(offer)
        self.assertIn(alt, alternates)
        self.assertNotIn(same_day, alternates)
        resp = self.client.post(
            f"/api/v1/offers/{offer.id}/choose-alternate/",
            {"shift_id": str(alt.id)}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        accepted = ShiftOffer.objects.get(
            shift=alt, family=self.family, status="accepted")
        self.assertEqual(accepted.role, "delivery")

    def test_contributor_unassign_one_family(self):
        services.assign_family(self.shift, self.host, "cook",
                               notify=False, group_nearby=False)
        services.confirm_self_signup(self.shift, self.family, "contributor")
        affected = services.unassign_slot(
            self.shift, "contributor", family_id=self.family.id,
            notify=False)
        self.assertEqual(len(affected), 1)
        self.assertFalse(ShiftOffer.objects.filter(
            shift=self.shift, family=self.family,
            status="accepted").exists())


    def test_alternates_show_next_three(self):
        offer = services.create_invite(self.shift, self.family, role="delivery")
        for weeks in (3, 4, 5, 6):
            alt = Shift.objects.create(
                shelter=self.shelter,
                date=self.today + timedelta(days=7 * weeks), meals_needed=30)
            services.assign_family(alt, self.host, "cook",
                                   notify=False, group_nearby=False)
        first = self.client.get(f"/api/v1/offers/{offer.id}/alternates/")
        self.assertEqual(len(first.data["alternates"]), 3)
        self.assertTrue(first.data["has_more"])
        second = self.client.get(
            f"/api/v1/offers/{offer.id}/alternates/?offset=3")
        self.assertEqual(len(second.data["alternates"]), 1)
        self.assertFalse(second.data["has_more"])

    def test_host_supplies_list_and_contributor_claim(self):
        services.assign_family(self.shift, self.family, "cook",
                               notify=False, group_nearby=False)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/",
            {"lines": ["Rice 10 kg", "Paneer 5 kg"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["supply_list"],
                         ["Rice 10 kg", "Paneer 5 kg"])
        claim = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/claims/",
            {"line_key": "custom:Rice 10 kg", "quantity": "half"},
            format="json")
        self.assertEqual(claim.status_code, 201, claim.data)
        lines = {line["key"]: line for line in claim.data["supplies_checklist"]}
        self.assertEqual(lines["custom:Rice 10 kg"]["claims"][0]["quantity"],
                         "half")
