"""Role-model tests (Kamal, Dec 20 2026): program-first roles, user !=
volunteer, multiple supervisors/coordinators, and every permission
boundary between supervisor / shelter coordinator / volunteer."""
import base64
import io
import json
from datetime import timedelta
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.models import NotificationLog
from apps.programs.models import (
    ChannelConfigAuditLog,
    Program,
    ProgramChannelConfig,
    ProgramMembership,
    ProgramSupervisor,
)
from apps.recognition.models import RecognitionPost
from apps.shelters.models import CoordinatorAssignment, Shelter, ShelterVolunteer
from apps.shifts.models import (
    CookingParty,
    DeliveryRun,
    MenuItem,
    ServiceRecord,
    Shift,
    ShiftApplication,
    ShiftOffer,
)
from apps.shifts.services import rank_families

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDasKb6QAAAABJRU5ErkJggg==")


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class RoleFixture(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.prog_a = Program.objects.create(name="Program A", slug="program-a")
        self.prog_b = Program.objects.create(name="Program B", slug="program-b")
        self.shelter_a1 = Shelter.objects.create(
            program=self.prog_a, name="A One", area="Bellevue", meals_needed=50)
        self.shelter_a2 = Shelter.objects.create(
            program=self.prog_a, name="A Two", area="Bellevue")
        self.shelter_b1 = Shelter.objects.create(
            program=self.prog_b, name="B One", area="Austin")
        # Supervisor/coordinators: login users, NO family/volunteer profile.
        self.sup_a = make_user("+14255551001", "Supervisor A")
        self.sup_a2 = make_user("+14255551002", "Supervisor A2")
        for user in (self.sup_a, self.sup_a2):
            ProgramSupervisor.objects.create(program=self.prog_a, user=user)
        self.coord_a1 = make_user("+14255551003", "Coordinator A1")
        self.coord_a1b = make_user("+14255551004", "Coordinator A1 Second")
        self.coord_a2 = make_user("+14255551005", "Coordinator A2")
        CoordinatorAssignment.objects.create(user=self.coord_a1,
                                             shelter=self.shelter_a1)
        CoordinatorAssignment.objects.create(user=self.coord_a1b,
                                             shelter=self.shelter_a1)
        CoordinatorAssignment.objects.create(user=self.coord_a2,
                                             shelter=self.shelter_a2)
        self.admin = make_user("+14255551006", "Admin", staff=True)
        # Volunteer families in A.
        self.vol1 = make_user("+14255551011", "Vol One")
        self.fam1, _ = make_family("Family One", phone="+14255551011",
                                   user=self.vol1)
        self.vol2 = make_user("+14255551012", "Vol Two")
        self.fam2, _ = make_family("Family Two", phone="+14255551012",
                                   user=self.vol2)
        self.vol3 = make_user("+14255551013", "Vol Three")
        self.fam3, _ = make_family("Family Three", phone="+14255551013",
                                   user=self.vol3)
        for fam in (self.fam1, self.fam2, self.fam3):
            join_program(fam, self.prog_a)
        # Dual-role user: supervisor in A, volunteer in B.
        self.dual_family, _ = make_family(
            "Dual Family", phone="+14255551001", user=self.sup_a)
        join_program(self.dual_family, self.prog_b)
        self.shift_a1 = Shift.objects.create(
            shelter=self.shelter_a1, date=self.today + timedelta(days=14))
        self.shift_b1 = Shift.objects.create(
            shelter=self.shelter_b1, date=self.today + timedelta(days=14))

    def as_user(self, user):
        auth(self.client, user)


class RoleResolutionTests(RoleFixture):
    def test_auth_me_and_programs_mine_per_program_roles(self):
        self.as_user(self.sup_a)
        me = self.client.get("/api/v1/auth/me/").data
        roles = {r["program_slug"]: r for r in me["program_roles"]}
        self.assertEqual(roles["program-a"]["roles"], ["supervisor"])
        self.assertEqual(roles["program-b"]["roles"], ["volunteer"])
        self.assertEqual(me["volunteer_program_slugs"], ["program-b"])
        self.assertEqual(me["supervised_program_slugs"], ["program-a"])
        mine = {p["slug"]: p for p in self.client.get("/api/v1/programs/mine/").data}
        self.assertEqual(mine["program-a"]["my_role"], "supervisor")
        self.assertEqual(mine["program-a"]["roles"], ["supervisor"])
        self.assertEqual(mine["program-b"]["roles"], ["volunteer"])

    def test_coordinator_roles_include_shelter_ids(self):
        CoordinatorAssignment.objects.create(user=self.coord_a1,
                                             shelter=self.shelter_a2)
        self.as_user(self.coord_a1)
        me = self.client.get("/api/v1/auth/me/").data
        entry = [r for r in me["program_roles"]
                 if r["program_slug"] == "program-a"][0]
        self.assertEqual(entry["roles"], ["coordinator"])
        self.assertEqual(set(entry["coordinator_shelter_ids"]),
                         {str(self.shelter_a1.id), str(self.shelter_a2.id)})
        self.assertIsNone(me["family_id"])  # coordinator need not volunteer
        self.assertEqual(me["volunteer_program_slugs"], [])

    def test_supervisor_not_volunteer_capabilities_and_absence(self):
        # sup_a2 has no family at all.
        self.as_user(self.sup_a2)
        me = self.client.get("/api/v1/auth/me/").data
        self.assertIsNone(me["family_id"])
        self.assertFalse(me["has_family"])
        # Supervisor capabilities work without a volunteer profile.
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/roster/").status_code, 200)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/channel-config/").status_code, 200)
        resp = self.client.post("/api/v1/shelters/", {
            "name": "A Three", "program_slug": self.prog_a.slug,
            "address": "1 Main St"}, format="json")
        self.assertEqual(resp.status_code, 201)
        # Not in volunteer lists or scheduling ranking.
        members = self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/members/").data
        self.assertNotIn("+14255551002", str(members))
        ranked_ids = {r["family"].id for r in rank_families(shelter=self.shelter_a1)}
        self.assertEqual(ranked_ids, {self.fam1.id, self.fam2.id, self.fam3.id})
        # Volunteer capabilities require explicit membership.
        resp = self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/apply/",
                                {"role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 400)  # no family/volunteer profile


class MultipleSupervisorsCoordinatorsTests(RoleFixture):
    def test_two_supervisors_both_manage_remove_one_other_works(self):
        for sup in (self.sup_a, self.sup_a2):
            self.as_user(sup)
            self.assertEqual(self.client.get(
                f"/api/v1/programs/{self.prog_a.slug}/members/").status_code, 200)
        # Old appoint/remove paths are gone: Program settings only.
        self.as_user(self.sup_a)
        self.assertEqual(self.client.post(
            f"/api/v1/programs/{self.prog_a.slug}/supervisors/",
            {"phone": "+14255551999"}, format="json").status_code, 410)
        self.assertEqual(self.client.delete(
            f"/api/v1/programs/{self.prog_a.slug}/supervisors/{self.sup_a2.id}/"
        ).status_code, 410)
        # Remove one in Program settings; removed loses access.
        resp = self.client.post(
            f"/api/v1/programs/{self.prog_a.slug}/access-settings/",
            {"action": "remove_organizer", "phone": self.sup_a2.phone},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.as_user(self.sup_a)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/members/").status_code, 200)
        self.as_user(self.sup_a2)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/members/").status_code, 404)
        # Self-removal refused in Program settings.
        self.as_user(self.sup_a)
        resp = self.client.post(
            f"/api/v1/programs/{self.prog_a.slug}/access-settings/",
            {"action": "remove_organizer", "phone": self.sup_a.phone},
            format="json")
        self.assertEqual(resp.status_code, 400, resp.data)

    def test_two_coordinators_both_manage_supervisor_appoints_removes(self):
        for coord, fam in ((self.coord_a1, self.fam1), (self.coord_a1b, self.fam2)):
            self.as_user(coord)
            resp = self.client.post(
                f"/api/v1/shifts/{self.shift_a1.id}/assign/",
                {"family_id": str(fam.id), "role": "cook_delivery"}, format="json")
            self.assertEqual(resp.status_code, 200)
        # Coordinator appoint/remove paths are gone for everyone:
        # organizer access changes only in Program settings.
        self.as_user(self.coord_a1)
        self.assertEqual(self.client.post(
            f"/api/v1/shelters/{self.shelter_a1.id}/coordinators/",
            {"phone": "+14255551998"}, format="json").status_code, 410)
        self.as_user(self.sup_a)
        self.assertEqual(self.client.post(
            f"/api/v1/shelters/{self.shelter_a1.id}/coordinators/",
            {"phone": "+14255551998", "name": "New Coord"},
            format="json").status_code, 410)
        listing = self.client.get(
            f"/api/v1/shelters/{self.shelter_a1.id}/coordinators/").data
        self.assertEqual(len(listing), 2)


class BoundaryTests(RoleFixture):
    def test_coordinator_cannot_supervisor_actions_or_other_shelter(self):
        self.as_user(self.coord_a1)
        slug = self.prog_a.slug
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{slug}/channel-config/").status_code, 404)
        self.assertEqual(self.client.post(
            f"/api/v1/programs/{slug}/channel-config/test-whatsapp/",
            {}, format="json").status_code, 404)
        self.assertEqual(self.client.post(
            f"/api/v1/programs/{slug}/volunteers/import/preview/",
            {"rows": []}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(
            f"/api/v1/programs/{slug}/members/{self.fam1.id}/").status_code, 404)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{slug}/roster/").status_code, 404)
        self.assertEqual(self.client.post("/api/v1/shelters/", {
            "name": "Nope", "program_slug": slug}, format="json").status_code, 403)
        # Other shelter in same program: 403.
        shift_a2 = Shift.objects.create(
            shelter=self.shelter_a2, date=self.today + timedelta(days=7))
        self.assertEqual(self.client.post(
            f"/api/v1/shifts/{shift_a2.id}/assign/",
            {"family_id": str(self.fam1.id), "role": "cook"},
            format="json").status_code, 403)
        self.assertEqual(self.client.get(
            f"/api/v1/shelters/{self.shelter_a2.id}/volunteers/").status_code, 403)
        self.assertEqual(self.client.post(
            f"/api/v1/shelters/{self.shelter_a2.id}/menus/",
            {"menu_item_id": str(MenuItem.objects.create(name="Dal").id)},
            format="json").status_code, 403)
        # Other program: invisible (404).
        self.assertEqual(self.client.get(
            f"/api/v1/shifts/{self.shift_b1.id}/").status_code, 404)
        self.assertEqual(self.client.get(
            f"/api/v1/shelters/{self.shelter_b1.id}/volunteers/").status_code, 404)

    def test_volunteer_cannot_coordinator_actions(self):
        self.as_user(self.vol1)
        self.assertEqual(self.client.post(
            f"/api/v1/shifts/{self.shift_a1.id}/assign/",
            {"family_id": str(self.fam1.id), "role": "cook"},
            format="json").status_code, 403)
        self.assertEqual(self.client.get(
            f"/api/v1/shifts/{self.shift_a1.id}/applications/").status_code, 410)
        self.assertEqual(self.client.get(
            "/api/v1/recognition/queue/").status_code, 403)
        self.assertEqual(self.client.get(
            f"/api/v1/shelters/{self.shelter_a1.id}/volunteers/").status_code, 403)
        self.assertEqual(self.client.post(
            "/api/v1/shifts/create/",
            {"shelter_id": str(self.shelter_a1.id),
             "date": str(self.today + timedelta(days=21))},
            format="json").status_code, 403)
        self.assertEqual(self.client.delete(
            f"/api/v1/shifts/{self.shift_a1.id}/").status_code, 403)
        # Cross-program volunteer actions: 404.
        self.assertEqual(self.client.post(
            f"/api/v1/shifts/{self.shift_b1.id}/apply/",
            {"role": "cook"}, format="json").status_code, 404)


class SupervisorVolunteerManagementTests(RoleFixture):
    CSV = ("name,phone,email,shelter\n"
           "New Family,4255555201,new@example.org,A One\n"
           "Dup In File,4255555201,,\n"
           "Existing Vol,4255551011,,\n"
           "Bad Row,123,not-an-email,Nowhere\n")

    def test_csv_preview_then_confirm_dedupe(self):
        self.as_user(self.sup_a)
        url = f"/api/v1/programs/{self.prog_a.slug}/volunteers/import"
        resp = self.client.post(f"{url}/preview/", {"csv": self.CSV},
                                format="json")
        self.assertEqual(resp.status_code, 200)
        # Legacy email column is ignored: never previewed/stored.
        self.assertTrue(all("email" not in r for r in resp.data["rows"]))
        # Duplicate phones queue for merge review, never silent skip.
        self.assertEqual(resp.data["summary"],
                         {"total": 4, "create": 1, "duplicate_review": 2,
                          "error": 1})
        # Preview writes nothing.
        self.assertFalse(ProgramMembership.objects.filter(
            program=self.prog_a, family__name="New Family").exists())
        resp = self.client.post(f"{url}/confirm/", {"csv": self.CSV},
                                format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["summary"]["created"], 1)
        self.assertEqual(resp.data["summary"]["queued"], 2)
        self.assertEqual(resp.data["summary"]["errors"], 1)
        membership = ProgramMembership.objects.get(
            program=self.prog_a, family__name="New Family")
        self.assertFalse(hasattr(membership.family, "contact_email"))
        self.assertTrue(all("email" not in r
                            for r in resp.data["created"] + resp.data["queued"]))
        self.assertTrue(ShelterVolunteer.objects.filter(
            shelter=self.shelter_a1, family=membership.family,
            source="import").exists())
        # Re-confirm creates no second family (rows queue for review).
        resp = self.client.post(f"{url}/confirm/", {"csv": self.CSV},
                                format="json")
        self.assertEqual(resp.data["summary"]["created"], 0)

    def test_edit_soft_and_hard_delete(self):
        self.as_user(self.sup_a)
        url = f"/api/v1/programs/{self.prog_a.slug}/members/{self.fam1.id}/"
        # Legacy city/area/contact_email from old clients are
        # accepted and ignored, never stored or echoed back.
        resp = self.client.patch(url, {"name": "Family One Renamed",
                                       "contact_email": "one@example.org",
                                       "city": "Bothell",
                                       "area": "Bothell"},
                                 format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["name"], "Family One Renamed")
        for removed in ("city", "area", "contact_email"):
            self.assertNotIn(removed, resp.data)
        self.assertNotIn("home_address", resp.data)
        self.assertEqual(self.client.patch(
            url, {"home_address": "secret"}, format="json").status_code, 400)
        # #143: fam1's primary is linked to a login, so changing
        # primary_phone here is refused outright (400), even onto
        # another family's number.
        resp = self.client.patch(
            url, {"primary_phone": "+14255551012"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "use_phone_change")
        # Hard delete blocked by history.
        ServiceRecord.objects.create(family=self.fam1, shelter=self.shelter_a1,
                                     service_date=self.today)
        resp = self.client.delete(f"{url}?hard=true")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("service history", str(resp.data["blockers"]))
        # Soft remove works; hard delete of no-history family works.
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.prog_a, family=self.fam1, status="removed").exists())
        url3 = f"/api/v1/programs/{self.prog_a.slug}/members/{self.fam3.id}/"
        self.assertEqual(self.client.delete(f"{url3}?hard=true").status_code, 204)
        self.assertFalse(type(self.fam3).objects.filter(pk=self.fam3.pk).exists())

    def test_roster_and_history(self):
        self.as_user(self.coord_a1)
        self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/assign/",
                         {"family_id": str(self.fam1.id), "role": "cook"},
                         format="json")
        self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/assign/",
                         {"family_id": str(self.fam2.id), "role": "delivery"},
                         format="json")
        ServiceRecord.objects.create(
            family=self.fam1, shelter=self.shelter_a1,
            service_date=self.today - timedelta(days=30), meals_served=50)
        self.as_user(self.sup_a)
        roster = self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/roster/").data
        row = [r for r in roster if r["shift_id"] == str(self.shift_a1.id)][0]
        self.assertEqual(row["cook_family"]["name"], "Family One")
        self.assertEqual(row["delivery_family"]["name"], "Family Two")
        self.assertEqual(row["shelter"]["name"], "A One")
        filtered = self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/roster/"
            f"?shelter={self.shelter_a2.id}").data
        self.assertEqual(filtered, [])
        history = self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/members/{self.fam1.id}/history/"
        ).data
        self.assertEqual(history["counts"]["upcoming"], 1)
        self.assertEqual(history["counts"]["service_records"], 1)
        self.assertEqual(history["counts"]["meals_served"], 50)


class ChannelTestTests(RoleFixture):
    def setUp(self):
        super().setUp()
        self.config = ProgramChannelConfig.objects.create(
            program=self.prog_a, whatsapp_enabled=True,
            whatsapp_phone_number_id="999", facebook_enabled=True,
            facebook_page_id="page-a", posting_mode="dry_run")
        self.config.set_secret("whatsapp_access_token", "wa-token")
        self.config.set_secret("facebook_page_access_token", "fb-token")
        self.config.save()

    def test_dry_run_simulated_no_network_and_audit(self):
        self.as_user(self.sup_a)
        base = f"/api/v1/programs/{self.prog_a.slug}/channel-config"
        with patch("apps.communications.providers.urllib.request.urlopen") as wa, \
                patch("apps.communications.social.urllib.request.urlopen") as fb:
            resp = self.client.post(f"{base}/test-whatsapp/", {}, format="json")
            self.assertEqual(resp.data["status"], "simulated")
            self.assertEqual(resp.data["mode"], "dry_run")
            resp = self.client.post(f"{base}/test-facebook/", {}, format="json")
            self.assertEqual(resp.data["status"], "simulated")
            resp = self.client.post(f"{base}/test-instagram/", {}, format="json")
            self.assertEqual(resp.data["status"], "skipped_disabled")
        wa.assert_not_called()
        fb.assert_not_called()
        audits = ChannelConfigAuditLog.objects.filter(program=self.prog_a)
        self.assertEqual(sum(1 for a in audits
                             if any(f.startswith("channel_test")
                                    for f in a.changed_fields)), 3)
        log = NotificationLog.objects.get(reference_type="channel_test")
        self.assertEqual(log.phone, self.sup_a.phone)  # own phone only
        self.assertEqual(self.client.post(
            f"{base}/test-whatsapp/", {"phone": "+14255551011"},
            format="json").status_code, 400)

    def test_live_social_requires_confirm_then_posts_mocked(self):
        self.config.posting_mode = "live"
        self.config.save(update_fields=["posting_mode"])
        self.as_user(self.sup_a)
        url = f"/api/v1/programs/{self.prog_a.slug}/channel-config/test-facebook/"
        with patch("apps.communications.social.urllib.request.urlopen") as mock:
            resp = self.client.post(url, {}, format="json")
            self.assertEqual(resp.status_code, 409)
            self.assertEqual(resp.data["status"], "requires_confirmation")
            mock.assert_not_called()
            fake = io.BytesIO(json.dumps({"id": "page-a_1"}).encode())
            fake.__enter__ = lambda s: s
            fake.__exit__ = lambda s, *a: False
            mock.return_value = fake
            resp = self.client.post(url, {"confirm": True}, format="json")
            self.assertEqual(resp.data["status"], "posted")
            self.assertEqual(resp.data["external_id"], "page-a_1")


class CoordinatorShiftTests(RoleFixture):
    def test_assign_split_reassign_unassign_syncs_party_and_run(self):
        self.as_user(self.coord_a1)
        url = f"/api/v1/shifts/{self.shift_a1.id}"
        resp = self.client.post(f"{url}/assign/",
                                {"family_id": str(self.fam1.id), "role": "cook"},
                                format="json")
        self.assertEqual(resp.data["cook_family"]["name"], "Family One")
        self.assertIsNone(resp.data["delivery_family"])
        party = CookingParty.objects.get(shift=self.shift_a1)
        self.assertEqual(party.host_family, self.fam1)
        resp = self.client.post(f"{url}/assign/",
                                {"family_id": str(self.fam2.id), "role": "delivery"},
                                format="json")
        self.assertEqual(resp.data["delivery_family"]["name"], "Family Two")
        self.assertEqual(DeliveryRun.objects.get(shift=self.shift_a1).family,
                         self.fam2)
        # Reassign cook: delivery family untouched, party host moves.
        resp = self.client.post(f"{url}/assign/",
                                {"family_id": str(self.fam3.id), "role": "cook"},
                                format="json")
        self.assertEqual(resp.data["cook_family"]["name"], "Family Three")
        self.assertEqual(resp.data["delivery_family"]["name"], "Family Two")
        party.refresh_from_db()
        self.assertEqual(party.host_family, self.fam3)
        self.assertEqual(party.address, "")
        # Non-member family cannot be assigned.
        outsider, _ = make_family("Outsider", phone="+14255551021")
        self.assertEqual(self.client.post(
            f"{url}/assign/", {"family_id": str(outsider.id), "role": "cook"},
            format="json").status_code, 400)
        # Unassign delivery removes the planned run.
        resp = self.client.post(f"{url}/unassign/", {"role": "delivery"},
                                format="json")
        self.assertIsNone(resp.data["delivery_family"])
        self.assertFalse(DeliveryRun.objects.filter(shift=self.shift_a1).exists())
        self.assertTrue(NotificationLog.objects.filter(
            reference_type="shift_offer").exists())

    def test_shelter_mapping_ranking_and_self_join_leave(self):
        self.as_user(self.coord_a1)
        resp = self.client.post(
            f"/api/v1/shelters/{self.shelter_a1.id}/volunteers/",
            {"family_id": str(self.fam2.id), "preferred": True}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.client.post(f"/api/v1/shelters/{self.shelter_a1.id}/volunteers/",
                         {"family_id": str(self.fam3.id), "eligible": False},
                         format="json")
        # A legacy preferred flag in the request is ignored: no
        # main shelter, and the response reports it false.
        self.assertFalse(resp.data["preferred"])
        self.assertFalse(resp.data["is_main_shelter"])
        ranked = rank_families(shelter=self.shelter_a1)
        # No ranking boost; stale-first only. Ineligible mapping
        # still excluded.
        by_id = {r["family"].id: r for r in ranked}
        self.assertTrue(by_id[self.fam2.id]["mapped_here"])
        self.assertNotIn("preferred_here", by_id[self.fam2.id])
        self.assertNotIn("preferred volunteer",
                         " ".join(by_id[self.fam2.id]["reasons"]))
        self.assertNotIn(self.fam3.id, by_id)
        # Volunteer self join/leave own mapping.
        self.as_user(self.vol1)
        resp = self.client.post(f"/api/v1/shelters/{self.shelter_a2.id}/join/",
                                {}, format="json")
        self.assertEqual(resp.status_code, 201)
        resp = self.client.post(f"/api/v1/shelters/{self.shelter_a2.id}/leave/",
                                {}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(ShelterVolunteer.objects.get(
            shelter=self.shelter_a2, family=self.fam1).is_active)

    def test_shelter_menus_and_shift_create_delete_guard(self):
        item = MenuItem.objects.create(name="Chole", serves=25)
        self.as_user(self.coord_a1)
        resp = self.client.post(f"/api/v1/shelters/{self.shelter_a1.id}/menus/",
                                {"menu_item_id": str(item.id),
                                 "serves_override": 50}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["effective_serves"], 50)
        selection_id = resp.data["id"]
        # Volunteer reads shelter menu; coordinator of other shelter cannot edit.
        self.as_user(self.vol1)
        self.assertEqual(len(self.client.get(
            f"/api/v1/shelters/{self.shelter_a1.id}/menus/").data), 1)
        self.as_user(self.coord_a2)
        self.assertEqual(self.client.patch(
            f"/api/v1/shelters/{self.shelter_a1.id}/menus/{selection_id}/",
            {"notes": "no"}, format="json").status_code, 403)
        # Phase 3: single shift create gets NO auto-default menu
        # until the host picks in_app; duplicate 409.
        self.as_user(self.coord_a1)
        resp = self.client.post("/api/v1/shifts/create/", {
            "shelter_id": str(self.shelter_a1.id),
            "date": str(self.today + timedelta(days=28))}, format="json")
        self.assertEqual(resp.status_code, 201)
        new_shift_id = resp.data["id"]
        self.assertEqual(resp.data["menu_mode"], "unset")
        self.assertEqual(resp.data["menu_items"], [])
        self.assertEqual(self.client.post("/api/v1/shifts/create/", {
            "shelter_id": str(self.shelter_a1.id),
            "date": str(self.today + timedelta(days=28))},
            format="json").status_code, 409)
        # Delete guard with confirmed assignment, then force.
        self.client.post(f"/api/v1/shifts/{new_shift_id}/assign/",
                         {"family_id": str(self.fam1.id), "role": "cook_delivery"},
                         format="json")
        self.assertEqual(self.client.delete(
            f"/api/v1/shifts/{new_shift_id}/").status_code, 409)
        self.assertEqual(self.client.delete(
            f"/api/v1/shifts/{new_shift_id}/?force=true").status_code, 204)
        self.assertFalse(Shift.objects.filter(pk=new_shift_id).exists())


class VolunteerFlowTests(RoleFixture):
    def test_apply_instant_confirms_and_filled_slot(self):
        # Issue #87: open slot confirms immediately, confirmation
        # WhatsApp/inbox sent, organizers alerted in-app.
        from apps.communications.models import AppNotification

        self.as_user(self.vol1)
        resp = self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/apply/",
                                {"role": "cook", "message": "We can cook"},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "approved")
        self.assertTrue(ShiftOffer.objects.filter(
            shift=self.shift_a1, family=self.fam1,
            status="accepted").exists())
        self.assertTrue(NotificationLog.objects.filter(
            phone=self.vol1.phone).exists())
        self.assertTrue(AppNotification.objects.filter(
            kind="organizer_alert",
            recipient_user__in=[self.sup_a, self.coord_a1]).exists())
        # Filled slot: clear 409, no silent pending ask.
        self.as_user(self.vol2)
        resp = self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/apply/",
                                {"role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("already filled", resp.data["detail"])
        self.assertFalse(ShiftApplication.objects.filter(
            shift=self.shift_a1, family=self.fam2,
            status="pending").exists())

    def test_blocked_number_never_instant_confirmed(self):
        # Blocked numbers check (Kamal Dec 25): 403, no assignment,
        # no application, slot stays open for others.
        self.prog_a.blocked_phone_numbers = [self.vol1.phone]
        self.prog_a.save(update_fields=["blocked_phone_numbers"])
        self.as_user(self.vol1)
        resp = self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/apply/",
                                {"role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")
        self.assertFalse(ShiftOffer.objects.filter(
            shift=self.shift_a1, status="accepted").exists())
        self.assertFalse(ShiftApplication.objects.filter(
            shift=self.shift_a1, family=self.fam1).exists())
        # An unblocked family can still take the open slot.
        self.as_user(self.vol2)
        resp = self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/apply/",
                                {"role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertTrue(ShiftOffer.objects.filter(
            shift=self.shift_a1, family=self.fam2,
            status="accepted").exists())

    def test_replacement_claim_confirm_and_decline(self):
        self.as_user(self.coord_a1)
        self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/assign/",
                         {"family_id": str(self.fam1.id), "role": "cook_delivery"},
                         format="json")
        offer = ShiftOffer.objects.get(shift=self.shift_a1, family=self.fam1,
                                       status="accepted")
        self.as_user(self.vol1)
        resp = self.client.post(f"/api/v1/offers/{offer.id}/request-replacement/",
                                {"note": "Travel"}, format="json")
        req_id = resp.data["replacement"]["id"]
        # Original stays assigned until confirmation.
        offer.refresh_from_db()
        self.assertEqual(offer.status, "accepted")
        self.as_user(self.vol2)
        listing = self.client.get("/api/v1/replacements/?program=program-a").data
        self.assertEqual([r["id"] for r in listing], [req_id])
        self.assertEqual(self.client.get(
            "/api/v1/replacements/?program=program-b").data, [])
        resp = self.client.post(f"/api/v1/replacements/{req_id}/claim/", {},
                                format="json")
        self.assertEqual(resp.data["status"], "claimed")
        # Third family cannot claim or confirm.
        self.as_user(self.vol3)
        self.assertEqual(self.client.post(
            f"/api/v1/replacements/{req_id}/claim/", {},
            format="json").status_code, 409)
        self.assertEqual(self.client.post(
            f"/api/v1/replacements/{req_id}/confirm/", {},
            format="json").status_code, 403)
        # Original declines claim -> open again; re-claim + confirm moves it.
        self.as_user(self.vol1)
        resp = self.client.post(
            f"/api/v1/replacements/{req_id}/decline-claim/", {}, format="json")
        self.assertEqual(resp.data["status"], "open")
        self.as_user(self.vol2)
        self.client.post(f"/api/v1/replacements/{req_id}/claim/", {}, format="json")
        self.as_user(self.vol1)
        resp = self.client.post(f"/api/v1/replacements/{req_id}/confirm/", {},
                                format="json")
        self.assertEqual(resp.data["status"], "confirmed")
        offer.refresh_from_db()
        self.assertEqual(offer.status, "cancelled")
        self.assertTrue(ShiftOffer.objects.filter(
            shift=self.shift_a1, family=self.fam2, status="accepted").exists())
        self.assertEqual(DeliveryRun.objects.get(shift=self.shift_a1).family,
                         self.fam2)
        self.assertEqual(CookingParty.objects.get(shift=self.shift_a1).host_family,
                         self.fam2)

    def test_party_invite_card_address_gating_and_photo(self):
        self.as_user(self.coord_a1)
        self.client.post(f"/api/v1/shifts/{self.shift_a1.id}/assign/",
                         {"family_id": str(self.fam1.id), "role": "cook_delivery"},
                         format="json")
        party = CookingParty.objects.get(shift=self.shift_a1)
        party.address = "9 Host Home Ln"
        party.menu_items.set([MenuItem.objects.create(name="Rice", serves=25)])
        party.save()
        # Invite-card menu shows only when host chose in_app.
        self.shift_a1.menu_mode = "in_app"
        self.shift_a1.save(update_fields=["menu_mode"])
        # Other volunteer: invite card without address.
        self.as_user(self.vol2)
        data = self.client.get(f"/api/v1/parties/{party.id}/").data
        self.assertIsNone(data["invite_card"]["address"])
        self.assertEqual(data["invite_card"]["shelter"]["name"], "A One")
        self.assertEqual(data["invite_card"]["menu"][0]["batches_needed"], 2)
        self.assertEqual(data["invite_card"]["meals_needed"], 50)
        join_id = self.client.post(
            f"/api/v1/parties/{party.id}/join-requests/",
            {"guest_count": 1}, format="json").data["id"]
        # Joining confirmed instantly; host accept is gone (410)
        # and a non-host cannot list joined families.
        self.assertEqual(self.client.post(
            f"/api/v1/join-requests/{join_id}/accept/", {},
            format="json").status_code, 410)
        self.assertEqual(self.client.get(
            f"/api/v1/parties/{party.id}/join-requests/list/").status_code, 403)
        # Address already visible to the joined guest.
        self.as_user(self.vol1)
        listing = self.client.get(
            f"/api/v1/parties/{party.id}/join-requests/list/").data
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["status"], "accepted")
        self.as_user(self.vol2)
        data = self.client.get(f"/api/v1/parties/{party.id}/").data
        self.assertEqual(data["invite_card"]["address"], "9 Host Home Ln")
        # Multipart photo upload linked to party + delivery run.
        run = DeliveryRun.objects.get(shift=self.shift_a1)
        with override_settings(MEDIA_ROOT="/tmp/annalakshmi-test-media"):
            resp = self.client.post("/api/v1/photos/", {
                "image": SimpleUploadedFile("cook.png", PNG_1PX,
                                            content_type="image/png"),
                "party": str(party.id), "delivery_run": str(run.id),
                "caption": "Cooking", "consent_confirmed": "true"},
                format="multipart")
            self.assertEqual(resp.status_code, 201)
            self.assertEqual(str(resp.data["delivery_run"]), str(run.id))
            listing = self.client.get(f"/api/v1/photos/?party={party.id}").data
            self.assertEqual(len(listing), 1)


class RecognitionApprovalTests(RoleFixture):
    def test_queue_approve_reject_publish_gate(self):
        post = RecognitionPost.objects.create(
            title="Thanks", body="Grateful", program=self.prog_a,
            shelter=self.shelter_a1, signup_url=self.prog_a.signup_url())
        # Coordinator of other shelter cannot see/approve it.
        self.as_user(self.coord_a2)
        self.assertEqual(self.client.get(
            f"/api/v1/recognition/queue/?shelter={self.shelter_a1.id}"
        ).status_code, 403)
        self.assertEqual(self.client.post(
            f"/api/v1/recognition/{post.id}/approve/", {},
            format="json").status_code, 403)
        # Own coordinator: queue, publish blocked before approval, approve.
        self.as_user(self.coord_a1)
        queue = self.client.get("/api/v1/recognition/queue/").data
        self.assertEqual([p["id"] for p in queue], [str(post.id)])
        self.assertEqual(self.client.post(
            f"/api/v1/recognition/{post.id}/publish/", {},
            format="json").status_code, 409)
        resp = self.client.post(f"/api/v1/recognition/{post.id}/approve/", {},
                                format="json")
        self.assertEqual(resp.data["status"], "approved")
        self.assertEqual(str(resp.data["approved_by"]), str(self.coord_a1.id))
        self.assertIsNotNone(resp.data["approved_at"])
        # Publish with channels disabled: stays approved, clear results.
        resp = self.client.post(f"/api/v1/recognition/{post.id}/publish/", {},
                                format="json")
        self.assertEqual(resp.data["post"]["status"], "approved")
        self.assertTrue(all(r["status"] == "skipped_disabled"
                            for r in resp.data["results"]))
        # Supervisor approves program-wide; reject + edit returns to draft.
        post2 = RecognitionPost.objects.create(
            title="Thanks 2", body="Grateful", program=self.prog_a,
            shelter=self.shelter_a2)
        self.as_user(self.sup_a)
        resp = self.client.post(f"/api/v1/recognition/{post2.id}/reject/",
                                {"reason": "Fix names"}, format="json")
        self.assertEqual(resp.data["status"], "rejected")
        self.assertEqual(resp.data["rejection_reason"], "Fix names")
        resp = self.client.patch(f"/api/v1/recognition/{post2.id}/",
                                 {"body": "Fixed"}, format="json")
        self.assertEqual(resp.data["status"], "draft")
        resp = self.client.post(f"/api/v1/recognition/{post2.id}/approve/", {},
                                format="json")
        self.assertEqual(resp.data["status"], "approved")
        # Volunteer sees neither draft in list.
        self.as_user(self.vol1)
        listing = self.client.get("/api/v1/recognition/").data
        self.assertEqual(listing, [])


class BackendGapFixTests(RoleFixture):
    """Mobile-found gaps: coordinator volunteer list, my shelter
    mappings, and role fields inside auth/me programs[]."""

    def test_coordinator_lists_program_volunteers_privacy_safe(self):
        ShelterVolunteer.objects.create(
            shelter=self.shelter_a1, family=self.fam1, preferred=True,
            source=ShelterVolunteer.Source.COORDINATOR)
        ShelterVolunteer.objects.create(
            shelter=self.shelter_a2, family=self.fam2)
        # Mapping in another program must not leak into program A's list.
        ShelterVolunteer.objects.create(
            shelter=self.shelter_b1, family=self.fam1)
        self.as_user(self.coord_a1)
        resp = self.client.get(f"/api/v1/programs/{self.prog_a.slug}/members/")
        self.assertEqual(resp.status_code, 200)
        rows = {r["family_name"]: r for r in resp.data}
        self.assertEqual(set(rows), {"Family One", "Family Two",
                                     "Family Three"})
        row = rows["Family One"]
        self.assertEqual(row["family_id"], str(self.fam1.id))
        self.assertEqual(row["family"]["id"], str(self.fam1.id))
        self.assertEqual(row["membership_status"], "active")
        self.assertEqual(row["status"], "active")
        self.assertEqual(
            [(m["shelter_id"], m["preferred"], m["is_active"])
             for m in row["shelter_mappings"]],
            [(str(self.shelter_a1.id), False, True)])
        self.assertEqual(
            [m["shelter_id"] for m in rows["Family Two"]["shelter_mappings"]],
            [str(self.shelter_a2.id)])
        self.assertEqual(rows["Family Three"]["shelter_mappings"], [])
        # Privacy: no phone/DOB/social/address anywhere in payload,
        # and no removed family city/area/contact_email fields.
        blob = str(resp.data)
        for secret in ("+14255551011", "1 Private Ln",
                       "date_of_birth", "facebook", "instagram",
                       "home_address", "contact_email", "primary_phone"):
            self.assertNotIn(secret, blob)
        for removed in ("city", "area", "contact_email"):
            self.assertNotIn(removed, row["family"])
        # Writes stay supervisor-only for coordinators.
        self.assertEqual(self.client.post(
            f"/api/v1/programs/{self.prog_a.slug}/members/",
            {"phone": "+14255551997", "name": "Nope"},
            format="json").status_code, 404)

    def test_volunteer_cannot_list_and_cross_program_coordinator_404(self):
        self.as_user(self.vol1)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/members/").status_code, 403)
        # Coordinator of program B only: program A is invisible.
        coord_b = make_user("+14255551007", "Coordinator B")
        CoordinatorAssignment.objects.create(user=coord_b,
                                             shelter=self.shelter_b1)
        self.as_user(coord_b)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/members/").status_code, 404)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_b.slug}/members/").status_code, 200)
        # And program A's coordinator cannot list program B.
        self.as_user(self.coord_a1)
        self.assertEqual(self.client.get(
            f"/api/v1/programs/{self.prog_b.slug}/members/").status_code, 404)

    def test_my_shelter_mappings_across_joined_programs(self):
        join_program(self.fam1, self.prog_b)
        ShelterVolunteer.objects.create(
            shelter=self.shelter_a1, family=self.fam1, preferred=True)
        ShelterVolunteer.objects.create(
            shelter=self.shelter_a2, family=self.fam1, is_active=False)
        ShelterVolunteer.objects.create(
            shelter=self.shelter_b1, family=self.fam1)
        # Another family's mapping, and a mapping in a program the
        # caller never joined, must not appear.
        ShelterVolunteer.objects.create(
            shelter=self.shelter_a1, family=self.fam2)
        ShelterVolunteer.objects.create(
            shelter=self.shelter_b1, family=self.fam3)
        self.as_user(self.vol1)
        resp = self.client.get("/api/v1/me/shelter-mappings/")
        self.assertEqual(resp.status_code, 200)
        by_shelter = {r["shelter_id"]: r for r in resp.data}
        self.assertEqual(set(by_shelter), {str(self.shelter_a1.id),
                                           str(self.shelter_a2.id),
                                           str(self.shelter_b1.id)})
        self.assertTrue(by_shelter[str(self.shelter_a1.id)]["joined"])
        # Deprecated preferred flag always reports false now.
        self.assertFalse(by_shelter[str(self.shelter_a1.id)]["preferred"])
        self.assertFalse(
            by_shelter[str(self.shelter_a1.id)]["is_main_shelter"])
        self.assertFalse(by_shelter[str(self.shelter_a2.id)]["joined"])
        self.assertEqual(by_shelter[str(self.shelter_b1.id)]["program_slug"],
                         "program-b")
        self.assertEqual(
            by_shelter[str(self.shelter_a1.id)]["family_id"],
            str(self.fam1.id))
        filtered = self.client.get(
            "/api/v1/me/shelter-mappings/?program=program-a").data
        self.assertEqual({r["program_slug"] for r in filtered},
                         {"program-a"})
        self.assertEqual(len(filtered), 2)
        # Family mapped in a program it never joined: not "my" state.
        self.as_user(self.vol3)
        self.assertEqual(
            self.client.get("/api/v1/me/shelter-mappings/").data, [])
        # Supervisor/coordinator-only user (no family): empty, not error.
        self.as_user(self.sup_a2)
        resp = self.client.get("/api/v1/me/shelter-mappings/")
        self.assertEqual((resp.status_code, resp.data), (200, []))
        self.client.credentials()
        self.assertEqual(
            self.client.get("/api/v1/me/shelter-mappings/").status_code, 401)

    def test_auth_me_programs_carry_roles(self):
        self.as_user(self.coord_a1)
        me = self.client.get("/api/v1/auth/me/").data
        entry = [p for p in me["programs"]
                 if p["slug"] == "program-a"][0]
        self.assertEqual(entry["my_role"], "coordinator")
        self.assertEqual(entry["roles"], ["coordinator"])
        self.assertEqual(entry["coordinator_shelter_ids"],
                         [str(self.shelter_a1.id)])
        # Dual role: supervisor in A, volunteer in B, in programs[] too.
        self.as_user(self.sup_a)
        me = self.client.get("/api/v1/auth/me/").data
        by_slug = {p["slug"]: p for p in me["programs"]}
        self.assertEqual(by_slug["program-a"]["my_role"], "supervisor")
        self.assertEqual(by_slug["program-a"]["roles"], ["supervisor"])
        self.assertEqual(by_slug["program-b"]["my_role"], "volunteer")
        self.assertEqual(by_slug["program-b"]["roles"], ["volunteer"])
        self.assertEqual(by_slug["program-b"]["coordinator_shelter_ids"], [])
