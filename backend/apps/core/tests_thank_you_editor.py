"""Thank-you post editor (backend): edited caption stored on the
Signup, pic selection/order, consent rechecked on save and on
confirm-posted, 409 after completed, placeholder fix never
clobbers an edit, details_changed flag, queue + home photo
objects. Fictional data only."""
from datetime import timedelta

from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts.models import Photo, Shift, ShiftOffer

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class ThankYouEditorBase(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Editor Shelter", program=self.program,
            city="Bellevue", area="Bellevue", meals_needed=40,
            address="100 Shelter Way", contact_name="Sam Shelter",
            contact_phone="+14255550999")
        self.organizer = User.objects.create_user(
            phone="+14255550601", name="Olivia Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        CoordinatorAssignment.objects.create(
            user=self.organizer, shelter=self.shelter)
        self.host_user = User.objects.create_user(
            phone="+14255550602", name="Hana Host")
        self.host, _ = make_family(
            "Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.contributor_user = User.objects.create_user(
            phone="+14255550603", name="Cora Contributor")
        self.contributor, _ = make_family(
            "Contributor Family", phone=self.contributor_user.phone,
            user=self.contributor_user)
        join_program(self.contributor, self.program)
        self.driver_user = User.objects.create_user(
            phone="+14255550604", name="Dev Driver")
        self.driver, _ = make_family(
            "Driver Family", phone=self.driver_user.phone,
            user=self.driver_user)
        join_program(self.driver, self.program)

    def ready_shift(self, days=-7, host=None, **kw):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=days),
            meals_needed=40,
            status=kw.pop("status", Shift.Status.READY_FOR_POST),
            host_attendees="Hana and Cora", host_meal="Dal and rice",
            host_meals_count=42,
            host_submitted_at=timezone.now(), **kw)
        ShiftOffer.objects.create(
            shift=shift, family=host or self.host,
            status=ShiftOffer.Status.ACCEPTED,
            role=ShiftOffer.Role.COOK)
        ShiftOffer.objects.create(
            shift=shift, family=self.contributor,
            status=ShiftOffer.Status.ACCEPTED,
            role=ShiftOffer.Role.CONTRIBUTOR)
        ShiftOffer.objects.create(
            shift=shift, family=self.driver,
            status=ShiftOffer.Status.ACCEPTED,
            role=ShiftOffer.Role.DELIVERY)
        return shift

    def photo(self, shift, name, consent=True, selected=True, order=None):
        return Photo.objects.create(
            shift=shift, image_url=f"https://example.invalid/{name}.jpg",
            consent_confirmed=consent, uploaded_by=self.host_user,
            selected_for_post=selected, post_sort_order=order)

    def post_url(self, shift):
        return f"/api/v1/shifts/{shift.id}/post/"


class ThankYouEditorGetTests(ThankYouEditorBase):
    def test_get_auto_caption_thanks_host_contributors_delivery(self):
        shift = self.ready_shift()
        p1 = self.photo(shift, "one", order=0)
        p2 = self.photo(shift, "two", order=1)
        locked = self.photo(shift, "locked", consent=False,
                            selected=False)
        auth(self.client, self.organizer)
        resp = self.client.get(self.post_url(shift))
        self.assertEqual(resp.status_code, 200, resp.data)
        caption = resp.data["caption"]
        self.assertIn("Thank you, Host Family!", caption)
        self.assertIn(
            "Thank you to Contributor Family for contributing",
            caption)
        self.assertIn(
            "Thank you to Driver Family for delivering", caption)
        self.assertEqual(resp.data["auto_caption"], caption)
        self.assertFalse(resp.data["caption_is_edited"])
        self.assertIsNone(resp.data["caption_edited_by"])
        self.assertIsNone(resp.data["caption_edited_at"])
        self.assertFalse(resp.data["details_changed"])
        photos = {p["id"]: p for p in resp.data["photos"]}
        self.assertEqual(photos[str(p1.id)]["sort_order"], 0)
        self.assertEqual(photos[str(p2.id)]["sort_order"], 1)
        self.assertTrue(photos[str(p1.id)]["selected"])
        self.assertTrue(photos[str(p1.id)]["can_delete"])
        self.assertTrue(photos[str(p1.id)]["consent_confirmed"])
        self.assertIn("one.jpg", photos[str(p1.id)]["url"])
        # Non-consented pic is visible to the organizer but locked.
        self.assertFalse(photos[str(locked.id)]["selected"])
        self.assertIsNone(photos[str(locked.id)]["sort_order"])
        self.assertFalse(photos[str(locked.id)]["consent_confirmed"])
        # Legacy URL list: postable pics only, in post order.
        self.assertEqual(resp.data["photo_urls"], [
            "https://example.invalid/one.jpg",
            "https://example.invalid/two.jpg"])

    def test_get_and_patch_are_organizer_only(self):
        shift = self.ready_shift()
        self.photo(shift, "one", order=0)
        for user in (self.host_user, self.contributor_user,
                     self.driver_user):
            auth(self.client, user)
            self.assertEqual(
                self.client.get(self.post_url(shift)).status_code, 403)
            resp = self.client.patch(
                self.post_url(shift), {"caption": "Nope"},
                format="json")
            self.assertEqual(resp.status_code, 403)
        shift.refresh_from_db()
        self.assertEqual(shift.thank_you_caption, "")


class ThankYouEditorPatchTests(ThankYouEditorBase):
    def test_patch_caption_and_selection_order_persist(self):
        shift = self.ready_shift()
        p1 = self.photo(shift, "one", order=0)
        p2 = self.photo(shift, "two", order=1)
        p3 = self.photo(shift, "three", order=2)
        auth(self.client, self.organizer)
        resp = self.client.patch(self.post_url(shift), {
            "caption": "Edited thank-you message.",
            "selected_photo_ids": [str(p3.id), str(p1.id)],
        }, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["caption"],
                         "Edited thank-you message.")
        self.assertIn("Thank you, Host Family!",
                      resp.data["auto_caption"])
        self.assertTrue(resp.data["caption_is_edited"])
        self.assertEqual(resp.data["caption_edited_by"]["name"],
                         "Olivia Organizer")
        self.assertTrue(resp.data["caption_edited_at"])
        self.assertFalse(resp.data["details_changed"])
        self.assertEqual(resp.data["photo_urls"], [
            "https://example.invalid/three.jpg",
            "https://example.invalid/one.jpg"])
        photos = {p["id"]: p for p in resp.data["photos"]}
        self.assertEqual(photos[str(p3.id)]["sort_order"], 0)
        self.assertEqual(photos[str(p1.id)]["sort_order"], 1)
        self.assertFalse(photos[str(p2.id)]["selected"])
        # Deselect is post-local: the pic still exists on the Signup.
        self.assertTrue(Photo.objects.filter(pk=p2.id).exists())
        shift.refresh_from_db()
        self.assertEqual(shift.thank_you_caption,
                         "Edited thank-you message.")
        self.assertEqual(shift.thank_you_caption_edited_by,
                         self.organizer)
        self.assertIsNotNone(shift.thank_you_caption_edited_at)
        # Reload sees the same edited draft + selection.
        resp = self.client.get(self.post_url(shift))
        self.assertEqual(resp.data["caption"],
                         "Edited thank-you message.")
        self.assertEqual(resp.data["photo_urls"], [
            "https://example.invalid/three.jpg",
            "https://example.invalid/one.jpg"])
        # Queue + shift payload use the edited caption too.
        queue = self.client.get("/api/v1/shifts/queue/")
        item = [i for i in queue.data["items"]
                if i["id"] == str(shift.id)][0]
        self.assertEqual(item["caption"], "Edited thank-you message.")
        self.assertEqual(item["post_caption"],
                         "Edited thank-you message.")
        self.assertTrue(item["caption_is_edited"])
        self.assertEqual(item["photo_urls"], resp.data["photo_urls"])
        self.assertIsInstance(item["photos"][0], dict)
        self.assertEqual(item["photos"][0]["id"], str(p3.id))

    def test_patch_rejects_non_consented_foreign_and_duplicate(self):
        shift = self.ready_shift()
        other = self.ready_shift(days=-14)
        mine = self.photo(shift, "mine", order=0)
        locked = self.photo(shift, "locked", consent=False,
                            selected=False)
        foreign = self.photo(other, "foreign", order=0)
        auth(self.client, self.organizer)
        for ids in ([str(locked.id)], [str(foreign.id)],
                    [str(mine.id), str(mine.id)], ["not-a-photo"]):
            resp = self.client.patch(
                self.post_url(shift),
                {"selected_photo_ids": ids}, format="json")
            self.assertEqual(resp.status_code, 400, resp.data)
        # Nothing saved by the refused patches.
        mine.refresh_from_db()
        self.assertTrue(mine.selected_for_post)
        self.assertEqual(mine.post_sort_order, 0)

    def test_patch_zero_selected_and_reset_caption(self):
        shift = self.ready_shift()
        self.photo(shift, "one", order=0)
        auth(self.client, self.organizer)
        resp = self.client.patch(self.post_url(shift), {
            "caption": "No pics this time.",
            "selected_photo_ids": [],
        }, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["photo_urls"], [])
        self.assertFalse(resp.data["photos"][0]["selected"])
        resp = self.client.patch(
            self.post_url(shift), {"reset_caption": True},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["caption_is_edited"])
        self.assertIn("Thank you, Host Family!", resp.data["caption"])
        shift.refresh_from_db()
        self.assertEqual(shift.thank_you_caption, "")
        self.assertIsNone(shift.thank_you_caption_edited_by)
        self.assertIsNone(shift.thank_you_caption_edited_at)
        # caption=null is the same reset.
        self.client.patch(self.post_url(shift),
                          {"caption": "Again."}, format="json")
        resp = self.client.patch(self.post_url(shift),
                                 {"caption": None}, format="json")
        self.assertFalse(resp.data["caption_is_edited"])

    def test_patch_empty_caption_and_empty_body_refused(self):
        shift = self.ready_shift()
        auth(self.client, self.organizer)
        for body in ({"caption": "   "}, {}):
            resp = self.client.patch(
                self.post_url(shift), body, format="json")
            self.assertEqual(resp.status_code, 400, resp.data)

    def test_details_changed_after_host_details_move(self):
        shift = self.ready_shift()
        auth(self.client, self.organizer)
        self.client.patch(self.post_url(shift),
                          {"caption": "Edited."}, format="json")
        resp = self.client.get(self.post_url(shift))
        self.assertFalse(resp.data["details_changed"])
        # Host details change after the edit: flag, never clobber.
        Shift.objects.filter(pk=shift.pk).update(
            host_meal="Rajma and rice", host_meals_count=50)
        resp = self.client.get(self.post_url(shift))
        self.assertTrue(resp.data["details_changed"])
        self.assertEqual(resp.data["caption"], "Edited.")
        self.assertIn("Rajma and rice", resp.data["auto_caption"])
        queue = self.client.get("/api/v1/shifts/queue/")
        item = [i for i in queue.data["items"]
                if i["id"] == str(shift.id)][0]
        self.assertTrue(item["details_changed"])
        self.assertEqual(item["caption"], "Edited.")
        # Reset adopts the new auto caption and clears the flag.
        resp = self.client.patch(
            self.post_url(shift), {"reset_caption": True},
            format="json")
        self.assertFalse(resp.data["details_changed"])
        self.assertIn("Rajma and rice", resp.data["caption"])

    def test_placeholder_fix_never_clobbers_edited_caption(self):
        placeholder_user = User.objects.create_user(
            phone="+14255550605", name="Pat Placeholder")
        placeholder, _ = make_family(
            "My family", phone=placeholder_user.phone,
            user=placeholder_user)
        join_program(placeholder, self.program)
        shift = self.ready_shift(host=placeholder)
        auth(self.client, self.organizer)
        self.client.patch(self.post_url(shift),
                          {"caption": "Edited draft."}, format="json")
        # Typed name previews in auto_caption only.
        resp = self.client.get(
            self.post_url(shift) + "?family_name=Real+Family")
        self.assertEqual(resp.data["caption"], "Edited draft.")
        self.assertIn("Real Family", resp.data["auto_caption"])
        self.assertTrue(resp.data["details_changed"])
        self.assertTrue(resp.data["needs_family_name"])
        # Saving the name fix renames the family, keeps the edit.
        resp = self.client.patch(
            self.post_url(shift), {"family_name": "Real Family"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["caption"], "Edited draft.")
        self.assertFalse(resp.data["needs_family_name"])
        placeholder.refresh_from_db()
        self.assertEqual(placeholder.name, "Real Family")

    def test_linked_shift_patch_resolves_to_primary(self):
        shift = self.ready_shift()
        near_shelter = Shelter.objects.create(
            name="Near Shelter", program=self.program,
            city="Bellevue", area="Bellevue", meals_needed=35)
        linked = Shift.objects.create(
            shelter=near_shelter, date=shift.date, meals_needed=35,
            status=Shift.Status.READY_FOR_POST, primary_shift=shift)
        auth(self.client, self.organizer)
        resp = self.client.patch(
            self.post_url(linked), {"caption": "Grouped edit."},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        shift.refresh_from_db()
        self.assertEqual(shift.thank_you_caption, "Grouped edit.")


class ThankYouEditorCompletedTests(ThankYouEditorBase):
    def test_edited_caption_is_final_and_patch_409_after_completed(self):
        shift = self.ready_shift()
        self.photo(shift, "one", order=0)
        auth(self.client, self.organizer)
        self.client.patch(self.post_url(shift),
                          {"caption": "Final edited text."},
                          format="json")
        resp = self.client.post(self.post_url(shift), {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["post_caption"],
                         "Final edited text.")
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.COMPLETED)
        self.assertEqual(shift.thank_you_caption,
                         "Final edited text.")
        resp = self.client.get(self.post_url(shift))
        self.assertEqual(resp.data["caption"], "Final edited text.")
        self.assertFalse(resp.data["details_changed"])
        resp = self.client.patch(self.post_url(shift),
                                 {"caption": "Too late."},
                                 format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        resp = self.client.patch(
            self.post_url(shift), {"selected_photo_ids": []},
            format="json")
        self.assertEqual(resp.status_code, 409, resp.data)

    def test_auto_caption_frozen_as_final_when_never_edited(self):
        shift = self.ready_shift()
        auth(self.client, self.organizer)
        auto = self.client.get(self.post_url(shift)).data["caption"]
        resp = self.client.post(self.post_url(shift), {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        shift.refresh_from_db()
        self.assertEqual(shift.thank_you_caption, auto)
        self.assertIsNone(shift.thank_you_caption_edited_by)
        self.assertIsNone(shift.thank_you_caption_edited_at)
        # Later detail drift cannot rewrite the posted record.
        Shift.objects.filter(pk=shift.pk).update(host_meal="Changed")
        resp = self.client.get(self.post_url(shift))
        self.assertEqual(resp.data["caption"], auto)
        self.assertFalse(resp.data["caption_is_edited"])

    def test_confirm_rechecks_consent_of_selected_pics(self):
        shift = self.ready_shift()
        pic = self.photo(shift, "one", order=0)
        auth(self.client, self.organizer)
        # Consent withdrawn after selection: confirm refuses.
        Photo.objects.filter(pk=pic.pk).update(consent_confirmed=False)
        resp = self.client.get(self.post_url(shift))
        self.assertFalse(resp.data["photos"][0]["selected"])
        self.assertEqual(resp.data["photo_urls"], [])
        resp = self.client.post(self.post_url(shift), {},
                                format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.READY_FOR_POST)
        # Deselect in the editor, then confirm works.
        resp = self.client.patch(
            self.post_url(shift), {"selected_photo_ids": []},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.post(self.post_url(shift), {},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)


class ThankYouEditorWaitingTests(ThankYouEditorBase):
    """Waiting-for-pics: draft editable (detail + queue + home
    carry caption/auto/edited/photo objects), but confirm-posted
    stays refused until ready. Selection-only save never stamps
    the auto caption as an organizer edit."""

    def test_waiting_draft_editable_not_postable(self):
        shift = self.ready_shift(
            status=Shift.Status.WAITING_FOR_PICS)
        p1 = self.photo(shift, "one", order=0)
        locked = self.photo(shift, "locked", consent=False,
                            selected=False)
        auth(self.client, self.organizer)
        # Selection-only PATCH: no edited-by/at stamp.
        resp = self.client.patch(
            self.post_url(shift),
            {"selected_photo_ids": [str(p1.id)]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["caption_is_edited"])
        self.assertIsNone(resp.data["caption_edited_by"])
        self.assertIsNone(resp.data["caption_edited_at"])
        # Caption edit in waiting stage persists.
        resp = self.client.patch(
            self.post_url(shift),
            {"caption": "Waiting draft."}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["caption"], "Waiting draft.")
        self.assertTrue(resp.data["caption_is_edited"])
        self.assertEqual(
            resp.data["caption_edited_by"]["name"],
            "Olivia Organizer")
        self.assertEqual(resp.data["photo_urls"],
                         ["https://example.invalid/one.jpg"])
        photos = {p["id"]: p for p in resp.data["photos"]}
        self.assertFalse(photos[str(locked.id)]["selected"])
        # Queue + home waiting items carry the same contract.
        queue = self.client.get("/api/v1/shifts/queue/")
        item = [i for i in queue.data["items"]
                if i["id"] == str(shift.id)][0]
        self.assertEqual(item["caption"], "Waiting draft.")
        self.assertTrue(item["auto_caption"])
        self.assertEqual(item["photo_urls"],
                         ["https://example.invalid/one.jpg"])
        home = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        waiting = home.data["supervisor"]["waiting_for_pics_items"]
        hitem = [i for i in waiting
                 if i["shift_id"] == str(shift.id)][0]
        self.assertEqual(hitem["caption"], "Waiting draft.")
        self.assertTrue(hitem["auto_caption"])
        self.assertEqual(
            hitem["caption_edited_by"]["name"], "Olivia Organizer")
        self.assertEqual(hitem["photo_urls"],
                         ["https://example.invalid/one.jpg"])
        # Not postable yet.
        resp = self.client.post(self.post_url(shift), {},
                                format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.WAITING_FOR_PICS)


class ThankYouEditorQueueHomeTests(ThankYouEditorBase):
    def test_home_summary_ready_item_photo_objects(self):
        shift = self.ready_shift()
        self.photo(shift, "one", order=0)
        self.photo(shift, "locked", consent=False, selected=False)
        auth(self.client, self.organizer)
        self.client.patch(self.post_url(shift),
                          {"caption": "Home edited."}, format="json")
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
        item = resp.data["supervisor"]["ready_for_post_items"][0]
        self.assertEqual(item["caption"], "Home edited.")
        self.assertTrue(item["caption_is_edited"])
        self.assertEqual(item["photo_urls"],
                         ["https://example.invalid/one.jpg"])
        by_url = {p["url"]: p for p in item["photos"]}
        self.assertTrue(
            by_url["https://example.invalid/one.jpg"]["selected"])
        self.assertTrue(
            by_url["https://example.invalid/one.jpg"]["can_delete"])
        self.assertFalse(
            by_url["https://example.invalid/locked.jpg"]["selected"])


class ThankYouEditorMigrationTests(TransactionTestCase):
    """0024 backfill: consented pics selected in upload order,
    non-consented / no-Signup pics deselected."""

    def test_backfill_selection_and_order(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        program = get_default_program()
        shelter = Shelter.objects.create(
            name="Mig Editor Shelter", program=program)
        executor = MigrationExecutor(connection)
        executor.migrate([("shifts", "0023_shift_cancel_reason")])
        try:
            old_apps = executor.loader.project_state(
                [("shifts", "0023_shift_cancel_reason")]).apps
            OldShift = old_apps.get_model("shifts", "Shift")
            OldPhoto = old_apps.get_model("shifts", "Photo")
            shift = OldShift.objects.create(
                shelter_id=shelter.id,
                date=timezone.localdate() - timedelta(days=7),
                meals_needed=40, status="ready_for_post")
            base = timezone.now() - timedelta(days=1)
            ids = {}
            for idx, (name, consent, shift_id) in enumerate([
                    ("first", True, shift.id),
                    ("locked", False, shift.id),
                    ("second", True, shift.id),
                    ("orphan", True, None)]):
                photo = OldPhoto.objects.create(
                    shift_id=shift_id,
                    image_url=f"https://example.invalid/{name}.jpg",
                    consent_confirmed=consent)
                OldPhoto.objects.filter(pk=photo.pk).update(
                    created_at=base + timedelta(minutes=idx))
                ids[name] = photo.id
            executor.loader.build_graph()
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            executor.migrate([("shifts", "0024_thank_you_post_editor")])
        finally:
            executor.loader.build_graph()
            executor.migrate([("shifts", "0024_thank_you_post_editor")])
        first = Photo.objects.get(pk=ids["first"])
        second = Photo.objects.get(pk=ids["second"])
        locked = Photo.objects.get(pk=ids["locked"])
        orphan = Photo.objects.get(pk=ids["orphan"])
        self.assertTrue(first.selected_for_post)
        self.assertEqual(first.post_sort_order, 0)
        self.assertTrue(second.selected_for_post)
        self.assertEqual(second.post_sort_order, 1)
        self.assertFalse(locked.selected_for_post)
        self.assertIsNone(locked.post_sort_order)
        self.assertFalse(orphan.selected_for_post)
        self.assertIsNone(orphan.post_sort_order)
