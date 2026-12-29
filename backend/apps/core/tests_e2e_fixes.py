"""E2E v2 fixes: past Sundays, placeholder name, Ready queue/history.

Fictional data only.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import MenuItem, Photo, Shift
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class E2EFixesTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Fix Shelter", program=self.program, meals_needed=30)
        self.organizer = User.objects.create_user(
            phone="+14255550501", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.host_user = User.objects.create_user(
            phone="+14255550502", name="Host")
        self.host, _ = make_family(
            "Fix Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.today = timezone.localdate()
        self.past = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=1))
        self.future = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7))

    def test_past_sunday_not_askable_confirmable_or_menu(self):
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.past.id}/applications/",
            {"role": "cook_delivery"}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        # Grace week: organizer can still assign a past unfilled
        # Signup (late record beats auto-cancel at date+7).
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{self.past.id}/assign/",
            {"family_id": str(self.host.id), "role": "cook_delivery"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        # Hostless future Sunday: no choose-menu before a host exists.
        dal = MenuItem.objects.create(name="Fix Dal")
        resp = self.client.post(
            f"/api/v1/shifts/{self.future.id}/menu/",
            {"menu_item_ids": [str(dal.id)]}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertIn("host family first", resp.data["detail"])
        # Past Sunday with host: menu choice closed too.
        assign_family(self.future, self.host, "cook_delivery",
                      notify=False)
        Shift.objects.filter(pk=self.future.pk).update(
            date=self.today - timedelta(days=2))
        resp = self.client.post(
            f"/api/v1/shifts/{self.future.id}/menu/",
            {"menu_item_ids": [str(dal.id)]}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)

    def test_needs_action_excludes_past_unassigned_future_first(self):
        ready = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=21))
        assign_family(ready, self.host, "cook_delivery", notify=False)
        Shift.objects.filter(pk=ready.pk).update(
            date=self.today - timedelta(days=3))
        Shift.objects.filter(pk=ready.pk).update(
            status=Shift.Status.READY_FOR_POST, host_meal="Dal",
            host_meals_count=30, host_attendees="Fix Host")
        auth(self.client, self.organizer)
        resp = self.client.get("/api/v1/shifts/?view=needs_action")
        ids = [str(r["id"]) for r in resp.data]
        self.assertNotIn(str(self.past.id), ids)  # past unassigned
        self.assertEqual(ids[0], str(ready.id))  # ready first
        self.assertIn(str(self.future.id), ids)
        # Default list: past unfilled in grace is organizer-only.
        resp = self.client.get("/api/v1/shifts/")
        self.assertIn(str(self.past.id),
                      [str(r["id"]) for r in resp.data])
        auth(self.client, self.host_user)
        resp = self.client.get("/api/v1/shifts/")
        self.assertNotIn(str(self.past.id),
                         [str(r["id"]) for r in resp.data])

    def test_placeholder_family_blocked_and_history_counts_ready(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=14))
        assign_family(shift, self.host, "cook_delivery", notify=False)
        Shift.objects.filter(pk=shift.pk).update(
            date=self.today - timedelta(days=4))
        self.host.name = "My family"
        self.host.save(update_fields=["name"])
        Photo.objects.create(
            shift=shift, image_url="https://example.com/fix.jpg",
            consent_confirmed=True, uploaded_by=self.host_user)
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/host-submit/",
            {"attendees": "Host", "meal": "Dal", "meals_count": 30},
            format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("real family name", resp.data["detail"])
        # Fix name -> submit works, caption never says My family.
        self.host.name = "Fix Host Family"
        self.host.save(update_fields=["name"])
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/host-submit/",
            {"attendees": "Host", "meal": "Dal", "meals_count": 30},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn("My family", resp.data["post_caption"])
        # Host history counts the Ready service (no ServiceRecord yet).
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        history = resp.data["volunteer"]["history"]
        self.assertEqual(history["total_services"], 1)
        self.assertEqual(history["meals_served"], 30)
        self.assertEqual(history["pending_post_services"], 1)
        # Organizer attention includes Ready, with caption/photos.
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        sup = resp.data["supervisor"]
        self.assertEqual(sup["pending"]["ready_for_post"], 1)
        self.assertGreaterEqual(sup["pending"]["pending_actions"], 1)
        item = sup["ready_for_post_items"][0]
        self.assertEqual(item["shift_id"], str(shift.id))
        self.assertIn("Fix Host Family", item["caption"])
        self.assertEqual(item["photo_count"], 1)


class PlaceholderFamilyFixTests(AnnalakshmiAPITestCase):
    def test_organizer_family_name_unblocks_post(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.programs.models import ProgramSupervisor, get_default_program
        from apps.shelters.models import Shelter
        from apps.shifts.models import Photo, Shift
        from apps.shifts.services import assign_family
        program = get_default_program()
        shelter = Shelter.objects.create(name="Fix Shelter", program=program)
        org = User.objects.create_user(phone="+14255550901", name="Org")
        ProgramSupervisor.objects.create(program=program, user=org)
        host, _ = make_family("My family", phone="+14255550902")
        join_program(host, program)
        shift = Shift.objects.create(
            shelter=shelter, date=timezone.localdate() - timedelta(days=1))
        assign_family(shift, host, "cook_delivery", notify=False)
        Photo.objects.create(shift=shift, consent_confirmed=True,
                             image_url="https://example.com/x.jpg")
        auth(self.client, org)
        # Waiting queue flags placeholder so UI shows rename field.
        resp = self.client.get(
            f"/api/v1/programs/{program.slug}/home-summary/")
        waiting = resp.data["supervisor"]["waiting_for_pics_items"]
        self.assertTrue(waiting[0]["needs_family_name"])
        shift.refresh_from_db()
        # Consented pic already in: details are what is missing (#77).
        self.assertEqual(shift.lifecycle_label, "Details needed")
        resp = self.client.post(f"/api/v1/shifts/{shift.id}/host-submit/", {
            "attendees": "A", "meal": "Dal", "meals_count": 10,
            "family_name": "Sharma family"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"], "ready_for_post")
        resp = self.client.post(f"/api/v1/shifts/{shift.id}/post/", {},
                                format="json")
        self.assertEqual(resp.data["lifecycle_stage"], "completed")
