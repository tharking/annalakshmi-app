"""Invite engine Phase 3: menu_mode, supply claims, payment handles.

Fictional data only. Privacy: payment handles reach the Signup
team + organizers only, never non-team volunteers, public/share
payloads, post captions, or WhatsApp text.
"""
import json
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.families.serializers import FamilySerializer, PublicFamilySerializer
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import MenuItem, Shift, SupplyClaim
from apps.shifts.services import assign_family, sunday_post_caption

from .tests import AnnalakshmiAPITestCase, join_program, make_family
from .tests_host_menu import auth

HANDLES = ("host-zelle-fictional@example.invalid",
           "@host-venmo-fictional", "host-paypal-fictional")


class Phase3Base(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Phase Three Shelter", program=self.program,
            meals_needed=40)
        self.host_user = User.objects.create_user(
            phone="+14255550601", name="Host")
        self.host, _ = make_family(
            "Host Family", phone=self.host_user.phone,
            user=self.host_user)
        self.host.zelle_handle, self.host.venmo_handle, \
            self.host.paypal_handle = HANDLES
        self.host.payment_display_name = "Host Family"
        self.host.save()
        join_program(self.host, self.program)
        self.contrib_user = User.objects.create_user(
            phone="+14255550602", name="Contributor")
        self.contrib, _ = make_family(
            "Contributor Family", phone=self.contrib_user.phone,
            user=self.contrib_user)
        join_program(self.contrib, self.program)
        self.outsider_user = User.objects.create_user(
            phone="+14255550603", name="Outsider")
        self.outsider, _ = make_family(
            "Outsider Family", phone=self.outsider_user.phone,
            user=self.outsider_user)
        join_program(self.outsider, self.program)
        from apps.programs.models import ProgramSupervisor
        self.organizer = User.objects.create_user(
            phone="+14255550604", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=7),
            meals_needed=40)
        assign_family(self.shift, self.host, "cook", notify=False)
        assign_family(self.shift, self.contrib, "contributor",
                      notify=False)
        self.dal = MenuItem.objects.create(
            name="Fictional Dal", serves=20,
            ingredients="Lentils 2 kg\nOnions 1 kg",
            supplies="Large pot 1")

    def detail(self, user):
        auth(self.client, user)
        resp = self.client.get(f"/api/v1/shifts/{self.shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def set_mode(self, mode, user=None):
        auth(self.client, user or self.host_user)
        return self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_mode": mode}, format="json")


class MenuModeTests(Phase3Base):
    def test_no_auto_default_until_host_picks_in_app(self):
        for name in ("Rajma Masala", "Jeera Rice",
                     "Mixed Vegetable Sabzi"):
            MenuItem.objects.update_or_create(
                name=name, program=None, defaults={"serves": 50})
        data = self.detail(self.host_user)
        self.assertEqual(data["menu_mode"], "unset")
        self.assertEqual(data["menu_names"], [])
        self.assertEqual(data["supplies_checklist"], [])
        self.shift.refresh_from_db()
        self.assertFalse(self.shift.menu_items.exists())

        resp = self.set_mode("in_app")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_mode"], "in_app")
        self.assertEqual(set(resp.data["menu_names"]),
                         {"Rajma Masala", "Jeera Rice",
                          "Mixed Vegetable Sabzi"})
        self.assertTrue(resp.data["supplies_checklist"])

    def test_outside_app_hides_menu_and_supplies(self):
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [str(self.dal.id)]}, format="json")
        self.assertEqual(resp.data["menu_mode"], "in_app")
        self.assertEqual(resp.data["menu_names"], ["Fictional Dal"])

        resp = self.set_mode("outside_app")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_mode"], "outside_app")
        self.assertEqual(resp.data["menu_names"], [])
        self.assertEqual(resp.data["menu_items"], [])
        self.assertEqual(resp.data["supplies_checklist"], [])
        self.assertEqual(resp.data["supply_claims"], [])

        # Back to in_app restores the stored menu (no data loss).
        resp = self.set_mode("in_app")
        self.assertEqual(resp.data["menu_names"], ["Fictional Dal"])

    def test_only_host_or_organizer_sets_mode(self):
        resp = self.set_mode("outside_app", user=self.contrib_user)
        self.assertEqual(resp.status_code, 403)
        resp = self.set_mode("outside_app", user=self.outsider_user)
        self.assertEqual(resp.status_code, 403)
        resp = self.set_mode("bogus")
        self.assertEqual(resp.status_code, 400)
        resp = self.set_mode("outside_app", user=self.organizer)
        self.assertEqual(resp.status_code, 200, resp.data)


class SupplyClaimTests(Phase3Base):
    def setUp(self):
        super().setUp()
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [str(self.dal.id)]}, format="json")
        self.lines = resp.data["supplies_checklist"]
        self.lentils = next(
            line for line in self.lines
            if line["label"].startswith("Lentils"))

    def claim(self, user, quantity):
        auth(self.client, user)
        return self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/claims/",
            {"line_key": self.lentils["key"], "quantity": quantity},
            format="json")

    def test_partial_claims_first_come_release_brought(self):
        resp = self.claim(self.contrib_user, "2 kg")
        self.assertEqual(resp.status_code, 201, resp.data)
        resp = self.claim(self.host_user, "2 kg")
        self.assertEqual(resp.status_code, 201, resp.data)
        claims = resp.data["supply_claims"]
        self.assertEqual([c["family_name"] for c in claims],
                         ["Contributor Family", "Host Family"])
        self.assertEqual([c["quantity"] for c in claims],
                         ["2 kg", "2 kg"])
        line = next(line for line in resp.data["supplies_checklist"]
                    if line["key"] == self.lentils["key"])
        self.assertEqual(len(line["claims"]), 2)

        # Re-claim updates quantity, no duplicate row.
        resp = self.claim(self.contrib_user, "3 kg")
        self.assertEqual(len(resp.data["supply_claims"]), 2)
        self.assertEqual(resp.data["supply_claims"][0]["quantity"],
                         "3 kg")

        contrib_claim = SupplyClaim.objects.get(family=self.contrib)
        auth(self.client, self.contrib_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/claims/"
            f"{contrib_claim.id}/", {"action": "brought"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["supply_claims"][0]["status"],
                         "brought")

        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/claims/"
            f"{contrib_claim.id}/", {"action": "release"},
            format="json")
        self.assertEqual(
            [c["family_name"] for c in resp.data["supply_claims"]],
            ["Host Family"])
        # Released claim frees the family to claim again.
        resp = self.claim(self.contrib_user, "1 kg")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(len(resp.data["supply_claims"]), 2)

    def test_non_team_cannot_claim_and_gets_cta(self):
        resp = self.claim(self.outsider_user, "1 kg")
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(
            resp.data["contribute_cta"]["can_contribute_supplies"])
        self.assertTrue(
            resp.data["contribute_cta"]["can_pay_for_supplies"])
        blob = json.dumps(resp.data, default=str)
        for handle in HANDLES:
            self.assertNotIn(handle, blob)

    def test_claims_blocked_when_not_in_app(self):
        self.set_mode("outside_app")
        resp = self.claim(self.contrib_user, "1 kg")
        self.assertEqual(resp.status_code, 409)


class PaymentHandlePrivacyTests(Phase3Base):
    def setUp(self):
        super().setUp()
        auth(self.client, self.host_user)
        self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [str(self.dal.id)]}, format="json")

    def test_team_and_organizer_see_handles(self):
        for user in (self.host_user, self.contrib_user,
                     self.organizer):
            data = self.detail(user)
            self.assertEqual(data["payment_handles"]["zelle"],
                             HANDLES[0])
            self.assertEqual(data["payment_handles"]["venmo"],
                             HANDLES[1])
            self.assertEqual(data["payment_handles"]["paypal"],
                             HANDLES[2])
            self.assertIsNone(data["contribute_cta"])

    def test_non_team_sees_cta_never_handles(self):
        data = self.detail(self.outsider_user)
        self.assertIsNone(data["payment_handles"])
        self.assertTrue(data["contribute_cta"]["can_pay_for_supplies"])
        blob = json.dumps(data, default=str)
        for handle in HANDLES:
            self.assertNotIn(handle, blob)

    def test_handles_never_in_share_caption_or_public_family(self):
        caption = sunday_post_caption(self.shift)
        public = json.dumps(PublicFamilySerializer(self.host).data)
        party_id = self.detail(self.outsider_user)["party_id"]
        auth(self.client, self.outsider_user)
        party = self.client.get(f"/api/v1/parties/{party_id}/")
        self.assertEqual(party.status_code, 200, party.data)
        blob = caption + public + json.dumps(party.data, default=str)
        for handle in HANDLES:
            self.assertNotIn(handle, blob)

    def test_family_serializer_gates_handles(self):
        class Req:
            pass
        req = Req()
        req.user = self.outsider_user
        data = FamilySerializer(
            self.host, context={"request": req}).data
        self.assertNotIn("zelle_handle", data)
        req.user = self.host_user
        data = FamilySerializer(
            self.host, context={"request": req}).data
        self.assertEqual(data["zelle_handle"], HANDLES[0])

    def test_host_sets_own_handles_via_profile(self):
        auth(self.client, self.contrib_user)
        resp = self.client.patch(
            "/api/v1/families/me/",
            {"venmo_handle": "@contrib-venmo-fictional"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["venmo_handle"],
                         "@contrib-venmo-fictional")
