"""Host menu selection: library/custom, invite sync. Fictional only."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import MenuItem, Shift
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class HostMenuTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Menu Shelter", program=self.program, meals_needed=30)
        self.host_user = User.objects.create_user(
            phone="+14255550301", name="Host")
        self.host, _ = make_family(
            "Menu Host", phone=self.host_user.phone, user=self.host_user)
        join_program(self.host, self.program)
        self.other_user = User.objects.create_user(
            phone="+14255550302", name="Other")
        self.other, _ = make_family(
            "Other Family", phone=self.other_user.phone, user=self.other_user)
        join_program(self.other, self.program)
        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=7))
        assign_family(self.shift, self.host, "cook_delivery", notify=False)
        self.dal = MenuItem.objects.create(name="Test Dal")
        self.rice = MenuItem.objects.create(name="Test Rice")

    def test_host_selects_library_menu_syncs_invite(self):
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [str(self.dal.id), str(self.rice.id)]},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_names"], ["Test Dal", "Test Rice"])
        self.assertEqual(
            [m["name"] for m in resp.data["menu_items_detail"]],
            ["Test Dal", "Test Rice"])
        party_id = resp.data["party_id"]
        self.assertTrue(party_id)
        resp = self.client.get(f"/api/v1/parties/{party_id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            [m["name"] for m in resp.data["invite_card"]["menu"]],
            ["Test Dal", "Test Rice"])

    def test_custom_restaurant_menu_and_permissions(self):
        auth(self.client, self.other_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [], "custom_menu": "Pizza and salad"},
            format="json")
        self.assertEqual(resp.status_code, 403)
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [], "custom_menu": "Pizza and salad",
             "custom_serves": 20},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_names"], ["Pizza and salad"])
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": []}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_volunteer_and_organizer_add_menu_item(self):
        from apps.programs.models import Program, ProgramSupervisor

        # Volunteer/host adds, scoped to program, immediately selectable.
        auth(self.client, self.host_user)
        resp = self.client.post("/api/v1/menus/", {
            "name": "  Paneer   Butter Masala ", "category": "main",
            "description": "Mild", "shift_id": str(self.shift.id),
            "serves": 25, "prep_time_minutes": 90,
            "ingredients": "Paneer 2 kg\nTomatoes 3 kg",
            "supplies": "2 large foil trays",
            "prep_steps": "1. Blend tomatoes.\n2. Simmer."},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["name"], "Paneer Butter Masala")
        self.assertEqual(resp.data["ingredients"], "Paneer 2 kg\nTomatoes 3 kg")
        self.assertEqual(resp.data["prep_time_minutes"], 90)
        self.assertEqual(str(resp.data["program"]), str(self.program.id))
        item_id = resp.data["id"]
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [item_id]}, format="json")
        self.assertEqual(resp.data["menu_names"], ["Paneer Butter Masala"])
        party_id = resp.data["party_id"]
        resp = self.client.get(f"/api/v1/parties/{party_id}/")
        invite_item = resp.data["invite_card"]["menu"][0]
        self.assertEqual(invite_item["batches_needed"], 2)
        self.assertIn("Paneer 2 kg", invite_item["ingredients"])
        self.assertIn("Blend tomatoes", invite_item["prep_steps"])
        # Duplicate (case-insensitive) -> 409 with existing item.
        resp = self.client.post("/api/v1/menus/", {
            "name": "paneer butter masala", "category": "side",
            "shift_id": str(self.shift.id)}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(str(resp.data["item"]["id"]), str(item_id))
        # Shared seeded duplicate also clear.
        resp = self.client.post("/api/v1/menus/", {
            "name": "Dal Tadka", "category": "main",
            "shift_id": str(self.shift.id)}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        # Validation.
        resp = self.client.post("/api/v1/menus/", {
            "name": "X", "category": "main",
            "shift_id": str(self.shift.id)}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/v1/menus/", {
            "name": "Good Name", "category": "bogus",
            "shift_id": str(self.shift.id)}, format="json")
        self.assertEqual(resp.status_code, 400)
        # Organizer adds restaurant item.
        organizer = User.objects.create_user(
            phone="+14255550303", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        auth(self.client, organizer)
        resp = self.client.post("/api/v1/menus/", {
            "name": "Samosa Platter", "category": "restaurant",
            "serves": 20,
            "program_id": str(self.program.id)}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        # Non-member cannot add to this program; item not leaked to
        # another program's list.
        outsider = User.objects.create_user(
            phone="+14255550304", name="Outsider")
        auth(self.client, outsider)
        resp = self.client.post("/api/v1/menus/", {
            "name": "Outsider Dish", "category": "custom",
            "program_id": str(self.program.id)}, format="json")
        self.assertEqual(resp.status_code, 403)
        other_program = Program.objects.create(name="Other Program")
        resp = self.client.get(
            f"/api/v1/menus/?program={other_program.slug}")
        self.assertEqual(resp.status_code, 403)

    def test_menu_library_seeded(self):
        auth(self.client, self.host_user)
        resp = self.client.get("/api/v1/menus/")
        names = [m["name"] for m in resp.data]
        self.assertIn("Vegetable Biryani", names)
        self.assertIn("Pizza (restaurant order)", names)


class EndToEndFlowTests(AnnalakshmiAPITestCase):
    def test_signup_to_completed(self):
        from django.test import override_settings

        from apps.programs.models import ProgramSupervisor
        from apps.shifts.models import Photo
        program = get_default_program()
        shelter = Shelter.objects.create(
            name="E2E Shelter", program=program, meals_needed=30)
        organizer = User.objects.create_user(
            phone="+14255550401", name="Organizer")
        ProgramSupervisor.objects.create(program=program, user=organizer)
        shift = Shift.objects.create(
            shelter=shelter, date=timezone.localdate() + timedelta(days=7))
        # 1 signup as volunteer (OTP, staging/dev code in DEBUG)
        with override_settings(DEBUG=True):
            resp = self.client.post(
                "/api/v1/auth/otp/request/",
                {"phone": "+14255550402",
                 "program_slug": program.slug,
                 "shelter_slug": shelter.slug}, format="json")
            self.assertIn("dev_code", resp.data, resp.data)
            resp = self.client.post(
                "/api/v1/auth/otp/verify/",
                {"phone": "+14255550402", "code": resp.data["dev_code"],
                 "program_slug": program.slug,
                 "shelter_slug": shelter.slug}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["family_id"])
        host_user = User.objects.get(phone="+14255550402")
        # 2 sign up for Sunday (ask), 3 organizer confirms
        auth(self.client, host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/applications/",
            {"role": "cook_delivery"}, format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        app_id = resp.data["id"]
        auth(self.client, organizer)
        resp = self.client.post(
            f"/api/v1/applications/{app_id}/approve/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.data["lifecycle_stage"], "confirmed")
        self.assertTrue(resp.data["party_id"])
        party_id = resp.data["party_id"]
        # 4 set menu, 5 invite card shows menu
        auth(self.client, host_user)
        dal = MenuItem.objects.get(name="Dal Tadka")
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/menu/",
            {"menu_item_ids": [str(dal.id)]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.get(f"/api/v1/parties/{party_id}/")
        self.assertEqual(
            [m["name"] for m in resp.data["invite_card"]["menu"]],
            ["Dal Tadka"])
        # Sunday passes; placeholder family name must be fixed first.
        Shift.objects.filter(pk=shift.pk).update(
            date=timezone.localdate() - timedelta(days=1))
        from apps.families.models import Family
        Family.objects.filter(members__user=host_user).update(
            name="E2E Host Family")
        # 6 upload pics (record), host submit -> ready for post
        Photo.objects.create(
            shift=shift, image_url="https://example.com/e2e.jpg",
            consent_confirmed=True, uploaded_by=host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/host-submit/",
            {"attendees": "Host Family", "meal": "Dal Tadka and rice",
             "meals_count": 30}, format="json")
        self.assertEqual(resp.data["lifecycle_stage"], "ready_for_post")
        self.assertIn("Dal Tadka", resp.data["post_caption"])
        # 7 organizer post -> completed
        auth(self.client, organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/post/", {}, format="json")
        self.assertEqual(resp.data["lifecycle_stage"], "completed")
