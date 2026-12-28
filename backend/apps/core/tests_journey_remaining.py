"""Remaining journey fails: O4 chase, O10 history import API,
O11 exceptions/merge/orphan, placeholder onboarding. Fictional only.
"""
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.accounts.services import request_otp, verify_otp_detailed
from apps.communications.models import NotificationLog
from apps.families.models import Family, FamilyMember
from apps.programs.models import Program, ProgramSupervisor, get_default_program
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts.models import (
    CookingParty,
    DeliveryRun,
    Photo,
    ServiceRecord,
    Shift,
    ShiftOffer,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class RemainingJourneyTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Journey Shelter", slug="journey-shelter",
            program=self.program, meals_needed=30)
        self.other_shelter = Shelter.objects.create(
            name="Other Shelter", slug="other-shelter",
            program=self.program, meals_needed=20)
        self.sup = make_user("+14255550701", "Supervisor")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.sup)
        self.coord = make_user("+14255550702", "Coordinator")
        CoordinatorAssignment.objects.create(
            user=self.coord, shelter=self.shelter)
        self.other_coord = make_user("+14255550703", "Other Coord")
        CoordinatorAssignment.objects.create(
            user=self.other_coord, shelter=self.other_shelter)
        self.host, _ = make_family(
            "Host Family", phone="+14255550704")
        join_program(self.host, self.program)
        auth(self.client, self.sup)

    def _shift(self, days, family=None, status="assigned",
               shelter=None, role="cook_delivery"):
        shift = Shift.objects.create(
            shelter=shelter or self.shelter,
            date=self.today + timedelta(days=days), status=status,
            meals_needed=30)
        if family is not None:
            ShiftOffer.objects.create(
                shift=shift, family=family, status="accepted", role=role)
        return shift

    # --- O4 waiting-for-pics chase -----------------------------------
    def test_checklist_and_nudge_console_notification(self):
        from apps.communications.models import WhatsAppOptIn
        from apps.communications.optin import ensure_opt_in

        ensure_opt_in(self.program, self.host,
                      status=WhatsAppOptIn.Status.CONFIRMED,
                      basis="test", source="test")
        shift = self._shift(-2, family=self.host)
        home = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        waiting = home.data["supervisor"]["waiting_for_pics_items"]
        item = [i for i in waiting if i["shift_id"] == str(shift.id)][0]
        self.assertEqual(
            set(item["missing"]),
            {"pics", "attendees", "meal", "meals"})
        self.assertNotIn("family_name", item["missing"])
        self.assertIsNone(item["last_nudged_at"])

        with override_settings(APP_ENVIRONMENT="staging"):
            resp = self.client.post(
                f"/api/v1/shifts/{shift.id}/nudge/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["notification"]["simulation"])
        # signup_pics_needed is config-gated (blank until Meta
        # approves): inbox delivered, WhatsApp blocked, never the
        # service_completed template.
        self.assertEqual(resp.data["notification"]["status"],
                         "blocked")
        self.assertEqual(resp.data["notification"]["template"],
                         "signup_pics_needed")
        log = NotificationLog.objects.get(
            reference_type="waiting_for_pics_nudge",
            reference_id=str(shift.id))
        self.assertIn("pictures", log.body)
        self.assertIn("who attended", log.body)
        # Cooldown: second nudge refused unless forced.
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/nudge/", {}, format="json")
        self.assertEqual(resp.status_code, 409)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/nudge/",
            {"force": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)

    def test_dynamic_pics_details_label_and_consented_count(self):
        # #77: label names what is missing; unconsented uploads do
        # not count toward the pics step.
        shift = self._shift(-2, family=self.host)
        self.assertEqual(shift.lifecycle_label, "Pics needed")
        self.assertEqual(shift.consented_photo_count, 0)
        Photo.objects.create(
            shift=shift, image_url="https://example.com/no.jpg",
            consent_confirmed=False)
        shift.refresh_from_db()
        self.assertEqual(shift.lifecycle_label, "Pics needed")
        self.assertEqual(shift.consented_photo_count, 0)
        Photo.objects.create(
            shift=shift, image_url="https://example.com/yes.jpg",
            consent_confirmed=True)
        shift.refresh_from_db()
        self.assertEqual(shift.lifecycle_label, "Details needed")
        self.assertEqual(shift.consented_photo_count, 1)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.data["photo_count"], 2)
        self.assertEqual(resp.data["consented_photo_count"], 1)
        self.assertEqual(resp.data["lifecycle_label"], "Details needed")
        home = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        waiting = home.data["supervisor"]["waiting_for_pics_items"]
        item = [i for i in waiting if i["shift_id"] == str(shift.id)][0]
        self.assertEqual(item["photo_count"], 2)
        self.assertEqual(item["consented_photo_count"], 1)
        pics_row = [c for c in item["checklist"]
                    if c["key"] == "pics"][0]
        self.assertTrue(pics_row["done"])
        self.assertIn("shared with consent", pics_row["detail"])
        self.assertNotIn("pics", item["missing"])

    def test_nudge_checklist_shrinks_and_placeholder_flagged(self):
        self.host.name = "My family"
        self.host.save()
        shift = self._shift(-1, family=self.host)
        Photo.objects.create(
            shift=shift, image_url="https://example.com/p.jpg",
            consent_confirmed=True)
        shift.host_attendees = "Host Parent"
        shift.host_meal = "Dal and rice"
        shift.host_meals_count = 30
        shift.save()
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/nudge/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["missing"], ["family_name"])

    def test_nudge_permissions_and_wrong_stage(self):
        shift = self._shift(-2, family=self.host)
        auth(self.client, self.other_coord)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/nudge/", {}, format="json")
        self.assertEqual(resp.status_code, 403)
        auth(self.client, self.coord)
        future = self._shift(7, family=self.host)
        resp = self.client.post(
            f"/api/v1/shifts/{future.id}/nudge/", {}, format="json")
        self.assertEqual(resp.status_code, 409)

    # --- O10 history import ------------------------------------------
    def test_history_import_csv_preview_confirm_awards(self):
        csv_text = (
            "date,shelter,family,phone,meals\n"
            f"{self.today - timedelta(days=30)},Journey Shelter,"
            "Host Family,+14255550704,30\n"
            f"{self.today - timedelta(days=30)},Journey Shelter,"
            "Host Family,+14255550704,30\n"
            f"{self.today - timedelta(days=23)},Nope Shelter,"
            "Host Family,,30\n")
        resp = self.client.post("/api/v1/imports/", {
            "csv": csv_text, "filename": "history.csv",
            "program_slug": self.program.slug}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["matched_rows"], 1)
        self.assertEqual(resp.data["duplicate_rows"], 1)
        self.assertEqual(resp.data["conflict_rows"], 1)
        # Preview writes no service record.
        self.assertFalse(ServiceRecord.objects.exists())
        batch_id = resp.data["id"]
        resp = self.client.post(
            f"/api/v1/imports/{batch_id}/approve/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["imported_rows"], 1)
        self.assertTrue(ServiceRecord.objects.filter(
            family=self.host, kind="imported").exists())
        # Awards reachable with the imported history counted.
        resp = self.client.get(
            f"/api/v1/awards/?program={self.program.slug}")
        rows = [r for r in resp.data["awards"]
                if r["family_name"] == "Host Family"]
        self.assertTrue(rows and rows[0]["services_last_12m"] >= 1)
        # Recent imports list for the organizer screen.
        resp = self.client.get(
            f"/api/v1/imports/?program_slug={self.program.slug}")
        self.assertEqual(resp.data[0]["filename"], "history.csv")
        self.assertNotIn("records", resp.data[0])

    def test_history_import_empty_and_volunteer_refused(self):
        resp = self.client.post("/api/v1/imports/", {
            "csv": "date,shelter,family\n",
            "program_slug": self.program.slug}, format="json")
        self.assertEqual(resp.status_code, 400)
        vol = make_user("+14255550705", "Vol")
        fam, _ = make_family("Vol Family", phone="+14255550705", user=vol)
        join_program(fam, self.program)
        auth(self.client, vol)
        resp = self.client.post("/api/v1/imports/", {
            "csv": "date,shelter,family\n2026-01-04,Journey Shelter,"
                   "Vol Family\n",
            "program_slug": self.program.slug}, format="json")
        self.assertEqual(resp.status_code, 403)

    # --- O11b exceptions ----------------------------------------------
    def test_host_cancel_reopens_sunday(self):
        shift = self._shift(7, family=self.host)
        party = CookingParty.objects.create(
            host_family=self.host, program=self.program, shift=shift,
            title="Cook", date=shift.date)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/exception/",
            {"kind": "host_cancel", "note": "Family emergency"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        shift.refresh_from_db()
        party.refresh_from_db()
        self.assertEqual(shift.lifecycle_stage, "unassigned")
        self.assertEqual(party.status, "cancelled")
        self.assertIn("host_cancel", shift.notes)
        self.assertFalse(shift.offers.filter(status="accepted").exists())

    def test_no_show_cancels_without_service_credit(self):
        shift = self._shift(-1, family=self.host)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/exception/",
            {"kind": "no_show"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        shift.refresh_from_db()
        self.assertEqual(shift.status, "cancelled")
        self.assertFalse(ServiceRecord.objects.filter(
            shift=shift).exists())
        # Future no-show and past host-cancel are refused with guidance.
        future = self._shift(7, family=self.host)
        resp = self.client.post(
            f"/api/v1/shifts/{future.id}/exception/",
            {"kind": "no_show"}, format="json")
        self.assertEqual(resp.status_code, 409)

    def test_no_show_refused_after_delivery_recorded(self):
        shift = self._shift(-1, family=self.host)
        DeliveryRun.objects.create(
            shift=shift, family=self.host, status="delivered")
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/exception/",
            {"kind": "no_show"}, format="json")
        self.assertEqual(resp.status_code, 409)

    def test_shelter_closure_sunday_and_whole_shelter(self):
        one = self._shift(7, family=self.host)
        resp = self.client.post(
            f"/api/v1/shifts/{one.id}/exception/",
            {"kind": "shelter_closure", "note": "Renovation"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["families_notified"], 1)
        one.refresh_from_db()
        self.assertEqual(one.status, "cancelled")

        two = self._shift(14, family=self.host)
        past = self._shift(-7, family=self.host, status="completed")
        resp = self.client.post(
            f"/api/v1/shelters/{self.shelter.id}/closure/",
            {"note": "Closed for renovation"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["cancelled_count"], 1)
        self.assertFalse(resp.data["is_active"])
        two.refresh_from_db()
        past.refresh_from_db()
        self.assertEqual(two.status, "cancelled")
        self.assertEqual(past.status, "completed")
        self.shelter.refresh_from_db()
        self.assertFalse(self.shelter.is_active)

    def test_exception_other_shelter_coordinator_refused(self):
        shift = self._shift(7, family=self.host)
        auth(self.client, self.other_coord)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/exception/",
            {"kind": "host_cancel"}, format="json")
        self.assertEqual(resp.status_code, 403)

    # --- O11c merge / orphan ------------------------------------------
    def test_family_merge_preview_then_confirm(self):
        dupe, _ = make_family("Host Family Dupe", phone="+14255550706")
        join_program(dupe, self.program)
        ServiceRecord.objects.create(
            family=dupe, shelter=self.shelter,
            service_date=self.today - timedelta(days=60),
            kind="imported", meals_served=30)
        url = f"/api/v1/programs/{self.program.slug}/families/merge/"
        body = {"surviving_family_id": str(self.host.id),
                "absorbed_family_id": str(dupe.id)}
        resp = self.client.post(url, body, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["mode"], "preview")
        self.assertTrue(Family.objects.filter(pk=dupe.pk).exists())
        resp = self.client.post(
            url, {**body, "confirm": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(Family.objects.filter(pk=dupe.pk).exists())
        self.assertTrue(ServiceRecord.objects.filter(
            family=self.host, kind="imported").exists())

    def test_merge_cross_program_refused(self):
        other_program = Program.objects.create(
            name="Other", slug="other-remaining")
        outsider, _ = make_family("Outsider", phone="+14255550707")
        join_program(outsider, other_program)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/families/merge/",
            {"surviving_family_id": str(self.host.id),
             "absorbed_family_id": str(outsider.id),
             "confirm": True}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(Family.objects.filter(pk=outsider.pk).exists())

    def test_orphan_cleanup_dry_run_then_run_program_scoped(self):
        orphan = Family.objects.create(name="Name Only Family")
        FamilyMember.objects.create(family=orphan, name="Name Only")
        join_program(orphan, self.program)
        # Same shape but also in another program: never deleted here.
        shared = Family.objects.create(name="Shared Name Only")
        FamilyMember.objects.create(family=shared, name="Shared")
        join_program(shared, self.program)
        other_program = Program.objects.create(
            name="Other2", slug="other-remaining-2")
        join_program(shared, other_program)
        url = (f"/api/v1/programs/{self.program.slug}"
               "/families/orphan-cleanup/")
        resp = self.client.post(
            url, {"mode": "dry-run"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["counts"]["orphan_families"], 1)
        self.assertTrue(Family.objects.filter(pk=orphan.pk).exists())
        resp = self.client.post(url, {"mode": "run"}, format="json")
        self.assertEqual(resp.data["counts"]["families_removed"], 1)
        self.assertFalse(Family.objects.filter(pk=orphan.pk).exists())
        self.assertTrue(Family.objects.filter(pk=shared.pk).exists())
        self.assertTrue(Family.objects.filter(pk=self.host.pk).exists())

    # --- Placeholder onboarding ---------------------------------------
    def test_new_signup_placeholder_prompted_then_renamed(self):
        _, code = request_otp("+14255550708")
        result = verify_otp_detailed("+14255550708", code)
        user = result["user"]
        auth(self.client, user)
        me = self.client.get("/api/v1/auth/me/").data
        self.assertIn("family_name", me["profile_setup_reasons"])
        self.assertIn("name", me["profile_setup_reasons"])
        fam = self.client.get("/api/v1/families/me/").data
        self.assertTrue(fam["needs_family_name"])
        # Placeholder names are refused everywhere they can be typed.
        resp = self.client.patch(
            "/api/v1/families/me/", {"name": "My family"}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.patch(
            "/api/v1/auth/me/", {"name": "Me"}, format="json")
        self.assertEqual(resp.status_code, 400)
        # Create-family with a placeholder must not join the program
        # under "My family" (signup-link path, Dec 22 rerun).
        for bad in ("My family", "Me", "Unknown"):
            resp = self.client.post("/api/v1/families/", {
                "name": bad, "primary_name": "Me",
                "program_slug": self.program.slug}, format="json")
            self.assertEqual(resp.status_code, 400, (bad, resp.data))
        resp = self.client.post("/api/v1/families/", {
            "name": "Sharma family", "primary_name": "Me",
            "program_slug": self.program.slug}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        # Onboarding create-family renames the auto-created family.
        resp = self.client.post("/api/v1/families/", {
            "name": "Sharma family", "primary_name": "Priya Sharma",
            "program_slug": self.program.slug}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["name"], "Sharma family")
        self.assertFalse(resp.data["needs_family_name"])
        me = self.client.get("/api/v1/auth/me/").data
        self.assertNotIn("family_name", me["profile_setup_reasons"])
        self.assertNotIn("name", me["profile_setup_reasons"])
        member = FamilyMember.objects.get(user=user)
        self.assertEqual(member.name, "Priya Sharma")

    def test_signup_with_real_name_skips_placeholder(self):
        _, code = request_otp("+14255550709")
        result = verify_otp_detailed(
            "+14255550709", code, signup_name="Asha Patel")
        family = Family.objects.get(pk=result["family_id"])
        self.assertEqual(family.name, "Asha Patel")
        member = FamilyMember.objects.get(user=result["user"])
        self.assertEqual(member.name, "Asha Patel")
