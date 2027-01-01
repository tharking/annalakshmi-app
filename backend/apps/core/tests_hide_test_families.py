"""Hide test families (#245): flag at birth, backfill, organizer flip,
viewer toggle, scrubbed Signups. Fictional numbers only; real-looking
numbers below are invented for tests and never messaged."""
from apps.families.models import Family, FamilyMember, TestFamilyFlagAudit
from apps.programs.models import Program, ProgramMembership, ProgramSupervisor

from .tests import AnnalakshmiAPITestCase, make_family, make_user

REAL = "+14255550200"       # invented, outside 555-01XX
REAL2 = "+14255550201"
FICTIONAL = "+14255550100"  # 555-01XX fictional range
FICTIONAL2 = "+14255550101"
LISTED = "+15555555555"     # organizer-listed test number, NOT fictional


def refresh(family):
    family.refresh_from_db()
    return family


class TestFamilyFlagTests(AnnalakshmiAPITestCase):
    def test_fictional_phone_member_flags_family_at_creation(self):
        fam, _ = make_family("Fictional family", phone=FICTIONAL)
        self.assertTrue(refresh(fam).is_demo)
        audit = TestFamilyFlagAudit.objects.get(family=fam)
        self.assertTrue(audit.is_demo)
        self.assertEqual(audit.source, "auto_fictional")

    def test_real_phone_family_not_flagged(self):
        fam, _ = make_family("Real family", phone=REAL)
        self.assertFalse(refresh(fam).is_demo)

    def test_listed_test_number_not_flagged(self):
        # +1 555-555-5555 is on the organizer test list but is not a
        # fictional number; a real family can hold it. No widening.
        fam, _ = make_family("Listed family", phone=LISTED)
        self.assertFalse(refresh(fam).is_demo)

    def test_name_pattern_with_real_phone_not_flagged(self):
        fam, _ = make_family("Fam123 family", phone=REAL)
        self.assertFalse(refresh(fam).is_demo)

    def test_mixed_phones_not_flagged(self):
        fam, _ = make_family("Mixed family", phone=REAL)
        FamilyMember.objects.create(
            family=fam, name="Second", relationship="spouse",
            phone=FICTIONAL)
        self.assertFalse(refresh(fam).is_demo)

    def test_real_phone_added_clears_flag(self):
        fam, _ = make_family("Becomes real", phone=FICTIONAL)
        self.assertTrue(refresh(fam).is_demo)
        FamilyMember.objects.create(
            family=fam, name="Real spouse", relationship="spouse",
            phone=REAL)
        self.assertFalse(refresh(fam).is_demo)
        audit = TestFamilyFlagAudit.objects.filter(family=fam).first()
        self.assertEqual(audit.source, "real_phone_added")
        self.assertFalse(audit.is_demo)

    def test_name_edit_does_not_reflag_after_organizer_unflag(self):
        fam, member = make_family("Unflagged", phone=FICTIONAL)
        fam.is_demo = False
        fam.save(update_fields=["is_demo"])
        member.name = "Renamed"
        member.save(update_fields=["name"])
        self.assertFalse(refresh(fam).is_demo)

    def test_backfill_flags_only_fictional_phone_families(self):
        # Simulate pre-#245 rows: create, then clear the auto flag.
        fictional, _ = make_family("Old test", phone=FICTIONAL)
        listed, _ = make_family("Old listed", phone=LISTED)
        named, _ = make_family("Fam999 family", phone=REAL)
        phoneless = Family.objects.create(name="Name only family")
        Family.objects.filter(pk=fictional.pk).update(is_demo=False)

        import importlib

        migration = importlib.import_module(
            "apps.families.migrations.0020_backfill_test_family_flag")
        from django.apps import apps as django_apps

        migration.backfill(django_apps, None)
        self.assertTrue(refresh(fictional).is_demo)
        self.assertFalse(refresh(listed).is_demo)
        self.assertFalse(refresh(named).is_demo)
        self.assertFalse(refresh(phoneless).is_demo)
        self.assertTrue(TestFamilyFlagAudit.objects.filter(
            family=fictional, source="backfill").exists())


class OrganizerFlipTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Flip Program", slug="flip-program",
            brand_name="Annalakshmi")
        self.organizer = make_user(REAL2, name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.family, _ = make_family("Listed test", phone=LISTED)
        ProgramMembership.objects.create(
            program=self.program, family=self.family)
        self.client.force_authenticate(self.organizer)

    def _patch(self, data):
        return self.client.patch(
            f"/api/v1/programs/{self.program.slug}"
            f"/members/{self.family.id}/", data, format="json")

    def test_organizer_flip_flags_and_audits(self):
        resp = self._patch({"is_demo": True})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["is_demo"])
        self.assertTrue(refresh(self.family).is_demo)
        audit = TestFamilyFlagAudit.objects.get(family=self.family)
        self.assertEqual(audit.actor, self.organizer)
        self.assertEqual(audit.source, "organizer_flip")
        self.assertTrue(audit.is_demo)

    def test_organizer_flip_back_off(self):
        self._patch({"is_demo": True})
        resp = self._patch({"is_demo": False})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(refresh(self.family).is_demo)
        self.assertEqual(
            TestFamilyFlagAudit.objects.filter(
                family=self.family).count(), 2)

    def test_flip_requires_boolean(self):
        resp = self._patch({"is_demo": "yes"})
        self.assertEqual(resp.status_code, 400)

    def test_volunteer_cannot_flip(self):
        volunteer = make_user(REAL, name="Volunteer")
        self.client.force_authenticate(volunteer)
        resp = self._patch({"is_demo": True})
        self.assertIn(resp.status_code, (403, 404))
        self.assertFalse(refresh(self.family).is_demo)


class ShowTestDataResolutionTests(AnnalakshmiAPITestCase):
    def test_real_number_default_off(self):
        from apps.core.test_families import show_test_data

        user = make_user(REAL, name="Real")
        make_family("Real fam", phone=REAL, user=user)
        self.assertFalse(show_test_data(user))

    def test_fictional_login_default_on(self):
        from apps.core.test_families import show_test_data

        user = make_user(FICTIONAL, name="Test login")
        self.assertTrue(show_test_data(user))

    def test_listed_number_default_off(self):
        from apps.core.test_families import show_test_data

        user = make_user(LISTED, name="Listed organizer")
        make_family("Listed fam", phone=LISTED, user=user)
        self.assertFalse(show_test_data(user))

    def test_own_test_family_default_on(self):
        from apps.core.test_families import show_test_data

        user = make_user(LISTED, name="Flagged listed")
        fam, _ = make_family("Flagged fam", phone=LISTED, user=user)
        fam.is_demo = True
        fam.save(update_fields=["is_demo"])
        self.assertTrue(show_test_data(user))

    def test_explicit_toggle_wins_both_ways(self):
        from apps.core.test_families import show_test_data

        real = make_user(REAL, name="Real")
        real.show_test_families = True
        self.assertTrue(show_test_data(real))
        test = make_user(FICTIONAL, name="Test")
        test.show_test_families = False
        self.assertFalse(show_test_data(test))

    def test_anonymous_off(self):
        from apps.core.test_families import show_test_data

        self.assertFalse(show_test_data(None))

    def test_me_patch_toggle_and_effective(self):
        user = make_user(REAL, name="Real")
        self.client.force_authenticate(user)
        resp = self.client.get("/api/v1/auth/me/")
        self.assertIsNone(resp.data["show_test_families"])
        self.assertFalse(resp.data["show_test_families_effective"])
        resp = self.client.patch(
            "/api/v1/auth/me/", {"show_test_families": True},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["show_test_families"])
        self.assertTrue(resp.data["show_test_families_effective"])
        resp = self.client.patch(
            "/api/v1/auth/me/", {"show_test_families": None},
            format="json")
        self.assertIsNone(resp.data["show_test_families"])
        resp = self.client.patch(
            "/api/v1/auth/me/", {"show_test_families": "yes"},
            format="json")
        self.assertEqual(resp.status_code, 400)


class ToggleListsCountsTests(AnnalakshmiAPITestCase):
    def setUp(self):
        from django.utils import timezone

        from apps.shelters.models import Shelter, ShelterVolunteer
        from apps.shifts.models import ServiceRecord

        self.program = Program.objects.create(
            name="Toggle Program", slug="toggle-program",
            brand_name="Annalakshmi")
        self.organizer = make_user(REAL2, name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.shelter = Shelter.objects.create(
            program=self.program, name="Toggle Shelter",
            meals_needed=50)
        self.real_family, _ = make_family("Real Volunteers",
                                          phone=REAL)
        self.test_family, _ = make_family("Test Volunteers",
                                          phone=FICTIONAL)
        self.assertTrue(refresh(self.test_family).is_demo)
        for fam in (self.real_family, self.test_family):
            ProgramMembership.objects.create(
                program=self.program, family=fam)
            ShelterVolunteer.objects.create(
                shelter=self.shelter, family=fam, is_active=True,
                eligible=True)
            ServiceRecord.objects.create(
                family=fam, shelter=self.shelter,
                service_date=timezone.localdate(), meals_served=50,
                verified=True)
        self.client.force_authenticate(self.organizer)

    def _names(self, resp):
        return [row["family_name"] if "family_name" in row
                else row.get("name") for row in resp.data]

    def test_manage_volunteers_hidden_then_shown(self):
        url = f"/api/v1/programs/{self.program.slug}/members/"
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, resp.data)
        blob = str(resp.data)
        self.assertIn("Real Volunteers", blob)
        self.assertNotIn("Test Volunteers", blob)
        self.organizer.show_test_families = True
        self.organizer.save(update_fields=["show_test_families"])
        resp = self.client.get(url)
        self.assertIn("Test Volunteers", str(resp.data))

    def test_shelter_volunteers_and_count(self):
        resp = self.client.get(
            f"/api/v1/shelters/{self.shelter.id}/volunteers/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn("Test Volunteers", str(resp.data))
        resp = self.client.get(
            "/api/v1/shelters/", {"program": self.program.slug})
        self.assertEqual(resp.status_code, 200, resp.data)
        row = [r for r in resp.data
               if r["id"] == str(self.shelter.id)][0]
        if row.get("volunteer_count") is not None:
            self.assertEqual(row["volunteer_count"], 1)

    def test_awards_exclude_test(self):
        resp = self.client.get(
            "/api/v1/awards/", {"program": self.program.slug})
        self.assertEqual(resp.status_code, 200, resp.data)
        names = [a["family_name"] for a in resp.data["awards"]]
        self.assertIn("Real Volunteers", names)
        self.assertNotIn("Test Volunteers", names)
        self.organizer.show_test_families = True
        self.organizer.save(update_fields=["show_test_families"])
        resp = self.client.get(
            "/api/v1/awards/", {"program": self.program.slug})
        names = [a["family_name"] for a in resp.data["awards"]]
        self.assertIn("Test Volunteers", names)

    def test_home_supervisor_totals_exclude_test(self):
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
        totals = resp.data["supervisor"]["totals"]
        self.assertEqual(totals["active_volunteers"], 1)
        self.assertEqual(totals["meals_served_all_time"], 50)
        self.assertEqual(totals["services_all_time"], 1)
        self.assertNotIn(
            "Test Volunteers",
            str(resp.data["supervisor"]["recent_service"]))

    def test_family_search_hidden_for_real_shown_for_test(self):
        from apps.families.join_requests import search_families

        real_user = make_user("+14255550202", name="Searcher")
        make_family("Searcher fam", phone="+14255550202",
                    user=real_user)
        results = search_families(real_user, "Test Volunteers")
        self.assertEqual(results, [])
        test_user = make_user(FICTIONAL2, name="Test searcher")
        results = search_families(test_user, "Test Volunteers")
        self.assertEqual(len(results), 1)


class HealthStatsToggleTests(AnnalakshmiAPITestCase):
    def test_dashboard_excludes_test_offers(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.core.telemetry import dashboard_payload
        from apps.shelters.models import Shelter
        from apps.shifts.models import Shift, ShiftOffer

        program = Program.objects.create(
            name="Health Program", slug="health-program",
            brand_name="Annalakshmi")
        shelter = Shelter.objects.create(
            program=program, name="Health Shelter", meals_needed=50)
        shift = Shift.objects.create(
            shelter=shelter, date=timezone.localdate(),
            meals_needed=50)
        real_family, _ = make_family("Health Real", phone=REAL)
        test_family, _ = make_family("Health Test", phone=FICTIONAL)
        for fam in (real_family, test_family):
            ShiftOffer.objects.create(
                shift=shift, family=fam, role="contributor",
                status=ShiftOffer.Status.ACCEPTED,
                offered_at=timezone.now() - timedelta(hours=1),
                responded_at=timezone.now())
        off = dashboard_payload(days=7)
        self.assertEqual(
            off["signup_fill_by_shelter"][0]["contributors"], 1)
        on = dashboard_payload(days=7, show_test=True)
        self.assertEqual(
            on["signup_fill_by_shelter"][0]["contributors"], 2)


class SignupScrubbingTests(AnnalakshmiAPITestCase):
    def setUp(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.shelters.models import Shelter
        from apps.shifts.models import Shift, ShiftOffer

        self.Shift = Shift
        self.ShiftOffer = ShiftOffer
        self.today = timezone.localdate()
        self.program = Program.objects.create(
            name="Scrub Program", slug="scrub-program",
            brand_name="Annalakshmi")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Scrub Shelter",
            meals_needed=50)
        self.organizer = make_user(REAL2, name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.real_user = make_user(REAL, name="Real Viewer")
        self.real_family, _ = make_family(
            "Real Viewer Family", phone=REAL, user=self.real_user)
        self.test_family, _ = make_family(
            "Secret Test Family", phone=FICTIONAL)
        self.test_contributor, _ = make_family(
            "Secret Test Contributor", phone=FICTIONAL2)
        for fam in (self.real_family, self.test_family,
                    self.test_contributor):
            ProgramMembership.objects.create(
                program=self.program, family=fam)
        # Future Signup: test host + test contributor, delivery open.
        self.future = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=7), meals_needed=50)
        ShiftOffer.objects.create(
            shift=self.future, family=self.test_family, role="cook",
            status=ShiftOffer.Status.ACCEPTED)
        ShiftOffer.objects.create(
            shift=self.future, family=self.test_contributor,
            role="contributor", status=ShiftOffer.Status.ACCEPTED)
        ShiftOffer.objects.create(
            shift=self.future, family=self.test_contributor,
            role="delivery", status=ShiftOffer.Status.OFFERED)
        # Past all-test Signup.
        self.past = Shift.objects.create(
            shelter=self.shelter,
            date=self.today - timedelta(days=7), meals_needed=50,
            status=Shift.Status.READY_FOR_POST)
        ShiftOffer.objects.create(
            shift=self.past, family=self.test_family,
            role="cook_delivery", status=ShiftOffer.Status.COMPLETED)
        self.client.force_authenticate(self.real_user)

    def test_future_row_visible_host_taken_contributor_omitted(self):
        resp = self.client.get(f"/api/v1/shifts/{self.future.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["cook_family"]["name"], "Host taken")
        self.assertIsNone(resp.data["cook_family"]["id"])
        self.assertIsNone(resp.data["delivery_family"])
        self.assertEqual(resp.data["contributors"], [])
        self.assertEqual(resp.data["contributor_count"], 0)
        self.assertEqual(resp.data["pending_invite_count"], 0)
        self.assertFalse(resp.data["is_test_family"])
        self.assertNotIn("Secret Test", str(resp.data))

    def test_debug_on_sees_names_and_badge_flag(self):
        self.real_user.show_test_families = True
        self.real_user.save(update_fields=["show_test_families"])
        resp = self.client.get(f"/api/v1/shifts/{self.future.id}/")
        self.assertEqual(
            resp.data["cook_family"]["name"], "Secret Test Family")
        self.assertTrue(resp.data["is_test_family"])
        self.assertTrue(resp.data["host_is_test_family"])
        self.assertEqual(resp.data["pending_invite_count"], 1)

    def test_past_all_test_hidden_from_list_and_queue_detail_opens(self):
        resp = self.client.get("/api/v1/shifts/", {
            "program": self.program.slug, "view": "all",
            "from": (self.today.replace(day=1)).isoformat()})
        ids = [row["id"] for row in resp.data]
        self.assertIn(str(self.future.id), ids)
        self.assertNotIn(str(self.past.id), ids)
        self.client.force_authenticate(self.organizer)
        resp = self.client.get("/api/v1/shifts/queue/", {
            "program": self.program.slug})
        self.assertEqual(resp.status_code, 200, resp.data)
        queue_ids = [row["id"] for row in resp.data["items"]]
        self.assertNotIn(str(self.past.id), queue_ids)
        # Direct link still opens, scrubbed.
        resp = self.client.get(f"/api/v1/shifts/{self.past.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["cook_family"]["name"], "Host taken")

    def test_home_card_host_taken(self):
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn("Secret Test", str(resp.data))

    def test_test_actor_notification_skips_real_team(self):
        from unittest.mock import patch

        from apps.shifts import services

        test_user = make_user("+14255550103", name="Test Actor")
        _fam, member = make_family(
            "Actor Test Family", phone="+14255550103",
            user=test_user)
        self.ShiftOffer.objects.create(
            shift=self.future, family=self.real_family,
            role="contributor", status=self.ShiftOffer.Status.ACCEPTED)
        self.ShiftOffer.objects.create(
            shift=self.future, family=_fam, role="contributor",
            status=self.ShiftOffer.Status.ACCEPTED)
        with patch.object(services, "notify_family") as notify:
            services.notify_team_families(
                self.future, "Menu changed", actor=test_user)
        notified = {call.args[0].id for call in notify.call_args_list}
        self.assertNotIn(self.real_family.id, notified)
        self.assertIn(self.test_family.id, notified)
