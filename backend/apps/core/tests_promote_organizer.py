"""Program settings access + blocked numbers (Kamal, Dec 24 2026).

Organizer access changes in exactly one place: Profile > Program
settings, by number. Blocked numbers cannot host/join/deliver or
be auto-scheduled, family-wide. Fictional numbers only.
"""
from datetime import timedelta

from django.utils import timezone

from apps.communications.inbound import handle_button_payload
from apps.communications.models import WhatsAppOptIn
from apps.families.models import FamilyMember
from apps.programs.models import (
    Program,
    ProgramAccessAuditLog,
    ProgramSupervisor,
)
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    Shift,
    ShiftOffer,
)
from apps.shifts.services import offer_next_open_sunday_to_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class AccessSettingsTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Access Program", slug="access-program",
            brand_name="Annalakshmi")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", city="Bellevue",
            meals_needed=120)
        self.organizer = make_user("+14255550901", "Organizer One")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        CoordinatorAssignment.objects.create(
            user=self.organizer, shelter=self.shelter)
        self.family_user = make_user("+14255550902", "Priya Sharma")
        self.family, self.primary = make_family(
            "Sharma family", phone="+14255550902",
            user=self.family_user)
        join_program(self.family, self.program)
        self.url = (f"/api/v1/programs/{self.program.slug}"
                    "/access-settings/")
        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=14))

    def act(self, action, phone, name=None):
        body = {"action": action, "phone": phone}
        if name:
            body["name"] = name
        return self.client.post(self.url, body, format="json")

    def test_add_and_remove_organizer_by_number_with_audit(self):
        auth(self.client, self.organizer)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            [o["phone"] for o in resp.data["organizers"]],
            ["+14255550901"])
        self.assertTrue(resp.data["organizers"][0]["is_self"])
        resp = self.act("add_organizer", "+1 425 555 0902",
                        "Priya Sharma")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(ProgramSupervisor.objects.filter(
            program=self.program, user=self.family_user,
            is_active=True).exists())
        self.assertTrue(CoordinatorAssignment.objects.filter(
            user=self.family_user, shelter=self.shelter,
            is_active=True).exists())
        resp = self.act("remove_organizer", "+14255550902")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(ProgramSupervisor.objects.filter(
            program=self.program, user=self.family_user,
            is_active=True).exists())
        self.assertFalse(CoordinatorAssignment.objects.filter(
            user=self.family_user, is_active=True).exists())
        actions = list(ProgramAccessAuditLog.objects.order_by(
            "created_at").values_list("action", "phone"))
        self.assertEqual(actions, [
            ("organizer_added", "+14255550902"),
            ("organizer_removed", "+14255550902")])

    def test_volunteer_and_coordinator_only_cannot_see_settings(self):
        auth(self.client, self.family_user)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        coordinator = make_user("+14255550903", "Coordinator Only")
        CoordinatorAssignment.objects.create(
            user=coordinator, shelter=self.shelter)
        auth(self.client, coordinator)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(
            self.act("add_organizer", "+14255550903").status_code, 404)

    def test_self_and_last_organizer_removal_refused(self):
        auth(self.client, self.organizer)
        resp = self.act("remove_organizer", "+14255550901")
        self.assertEqual(resp.status_code, 400, resp.data)
        second = make_user("+14255550904", "Second Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=second)
        auth(self.client, second)
        resp = self.act("remove_organizer", "+14255550901")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.act("remove_organizer", "+14255550904")
        self.assertEqual(resp.status_code, 400, resp.data)

    def test_old_promote_path_is_gone(self):
        auth(self.client, self.organizer)
        url = (f"/api/v1/programs/{self.program.slug}/members/"
               f"{self.family.id}/family-members/"
               f"{self.primary.id}/organizer/")
        resp = self.client.post(url, {"action": "promote"},
                                format="json")
        self.assertEqual(resp.status_code, 410, resp.data)
        self.assertEqual(resp.data["code"], "access_settings_only")
        self.assertFalse(ProgramSupervisor.objects.filter(
            user=self.family_user, is_active=True).exists())

    def test_block_unblock_audit_and_conflicts(self):
        auth(self.client, self.organizer)
        self.assertEqual(
            self.act("block", "+14255550901").status_code, 400)
        resp = self.act("block", "+14255550902")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            [b["phone"] for b in resp.data["blocked_numbers"]],
            ["+14255550902"])
        self.assertEqual(
            self.act("add_organizer", "+14255550902").status_code, 400)
        resp = self.act("unblock", "+14255550902")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["blocked_numbers"], [])
        actions = list(ProgramAccessAuditLog.objects.order_by(
            "created_at").values_list("action", flat=True))
        self.assertEqual(actions, ["number_blocked", "number_unblocked"])

    def block_family(self):
        auth(self.client, self.organizer)
        resp = self.act("block", "+14255550902")
        self.assertEqual(resp.status_code, 200, resp.data)

    def test_blocked_cannot_ask_join_or_be_assigned(self):
        self.block_family()
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/apply/",
            {"role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")
        host, _ = make_family("Host family", phone="+14255550905")
        join_program(host, self.program)
        party = CookingParty.objects.create(
            host_family=host, program=self.program, shift=self.shift,
            title="Cooking party", date=self.shift.date)
        resp = self.client.post(
            f"/api/v1/parties/{party.id}/join-requests/", {},
            format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/assign/",
            {"family_id": str(self.family.id), "role": "cook"},
            format="json")
        self.assertIn(resp.status_code, (400, 403, 409), resp.data)
        self.assertIn("blocked", str(resp.data).lower())

    def test_blocked_family_cannot_bypass_with_second_number(self):
        spouse = make_user("+14255550906", "Arjun Sharma")
        FamilyMember.objects.create(
            family=self.family, name="Arjun Sharma",
            relationship="spouse", phone="+14255550906", user=spouse)
        self.block_family()
        auth(self.client, spouse)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/apply/",
            {"role": "delivery"}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")

    def test_blocked_offer_accept_and_whatsapp_button(self):
        offer = ShiftOffer.objects.create(
            shift=self.shift, family=self.family,
            status=ShiftOffer.Status.OFFERED, role="cook")
        self.block_family()
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/offers/{offer.id}/accept/", {}, format="json")
        self.assertIn(resp.status_code, (400, 403), resp.data)
        self.assertIn("blocked", str(resp.data).lower())
        result = handle_button_payload(
            "+14255550902",
            f"annalakshmi:v1:offer:accept:{offer.id}")
        self.assertEqual(result["action"], "number_blocked")
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.OFFERED)

    def test_blocked_auto_scheduling_offer_skipped(self):
        WhatsAppOptIn.objects.create(
            program=self.program, family=self.family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=True)
        self.block_family()
        self.program.refresh_from_db()
        result = offer_next_open_sunday_to_family(
            self.program, self.family, self.shelter)
        self.assertEqual(result.get("reason"), "number_blocked")
        self.assertFalse(ShiftOffer.objects.filter(
            family=self.family).exists())

    def test_blocked_family_instant_join_refused(self):
        host_user = make_user("+14255550905", "Host Parent")
        host, _ = make_family("Host family", phone="+14255550905",
                              user=host_user)
        join_program(host, self.program)
        party = CookingParty.objects.create(
            host_family=host, program=self.program, shift=self.shift,
            title="Cooking party", date=self.shift.date)
        self.block_family()
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/parties/{party.id}/join-requests/", {},
            format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertIn("blocked", str(resp.data).lower())
        self.assertFalse(JoinRequest.objects.filter(
            party=party, family=self.family).exists())
        # Host accept/decline endpoints are gone.
        auth(self.client, host_user)
        resp = self.client.post(
            f"/api/v1/join-requests/{party.id}/accept/", {},
            format="json")
        self.assertEqual(resp.status_code, 410, resp.data)

    def test_blocked_can_still_sign_in_and_see_history(self):
        self.block_family()
        auth(self.client, self.family_user)
        resp = self.client.get("/api/v1/auth/me/")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
