"""Staging fixture shelter cleanup: staff endpoint, staging/local
only, fixture-name patterns, dry-run/run, idempotent.

Shelter names here are realistic except the pattern fixtures the
cleanup exists to catch.
"""
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import Shift, ShiftOffer

from .staging_cleanup import is_staging_fixture_shelter_name
from .tests import AnnalakshmiAPITestCase, make_family, make_user

URL = "/api/v1/admin/cleanup-staging-fixtures/"


class FixtureNamePatternTests(AnnalakshmiAPITestCase):
    def test_fixture_names_match(self):
        for name in (
                "Demo Shelter", "Test Shelter", "Sim Shelter",
                "Simulation Shelter", "Fixture Shelter",
                "DemoShelter", "test-shelter", "sim_shelter",
                "Cap40 Shelter", "Cap 40 Shelter",
                "Journey Shelter 3", "Shelter 7",
                "Harborview Shelter 2"):
            self.assertTrue(
                is_staging_fixture_shelter_name(name), name)

    def test_real_and_realistic_names_never_match(self):
        for name in (
                # The five real starting shelters.
                "Porchlight", "PorchLight", "Helen's Place",
                "Auburn Shelter", "Friends of Youth", "Sophia's Way",
                # Realistic names merely containing fixture letters
                # or an address number.
                "Simpson Family Shelter", "Testament House",
                "Capitol Hill Shelter", "Harborview Shelter",
                "Lakeside Family Shelter", "Hope Place",
                "Eastside Shelter", "Highway 99 Shelter",
                "5th Street Shelter"):
            self.assertFalse(
                is_staging_fixture_shelter_name(name), name)


@override_settings(APP_ENVIRONMENT="staging")
class CleanupStagingFixturesViewTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.today = timezone.localdate()
        self.staff = make_user("+14255550401", "Staff", staff=True)
        self.real = [
            Shelter.objects.create(program=self.program, name=name)
            for name in ("Porchlight", "Helen's Place",
                         "Harborview Shelter")]
        self.fixtures = [
            Shelter.objects.create(program=self.program, name=name)
            for name in ("Demo Shelter", "Journey Shelter 3",
                         "Cap40 Shelter")]
        self.family, _ = make_family("Sharma Family")
        # Fixture shifts: future open + future offered cancel;
        # past open and future assigned are history/commitments.
        self.future_open = Shift.objects.create(
            shelter=self.fixtures[0],
            date=self.today + timedelta(days=7),
            status=Shift.Status.OPEN)
        self.future_offered = Shift.objects.create(
            shelter=self.fixtures[1],
            date=self.today + timedelta(days=7),
            status=Shift.Status.OFFERED)
        self.offer = ShiftOffer.objects.create(
            shift=self.future_offered, family=self.family,
            status=ShiftOffer.Status.OFFERED)
        self.past_open = Shift.objects.create(
            shelter=self.fixtures[0],
            date=self.today - timedelta(days=7),
            status=Shift.Status.OPEN)
        self.future_assigned = Shift.objects.create(
            shelter=self.fixtures[2],
            date=self.today + timedelta(days=7),
            status=Shift.Status.ASSIGNED)
        self.real_shift = Shift.objects.create(
            shelter=self.real[2], date=self.today + timedelta(days=7),
            status=Shift.Status.OPEN)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_dry_run_reports_without_writing_then_run_cleans(self):
        self.auth(self.staff)
        resp = self.client.post(URL, {"mode": "dry-run"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["mode"], "dry-run")
        self.assertEqual(resp.data["environment"], "staging")
        self.assertEqual(resp.data["counts"], {
            "shelters_deactivated": 3,
            "shifts_cancelled": 2,
            "offers_cancelled": 1,
        })
        self.assertEqual(
            resp.data["shelter_names"],
            ["Cap40 Shelter", "Demo Shelter", "Journey Shelter 3"])
        # Dry-run wrote nothing.
        self.assertTrue(all(
            Shelter.objects.get(pk=s.pk).is_active
            for s in self.fixtures))
        self.future_open.refresh_from_db()
        self.assertEqual(self.future_open.status, Shift.Status.OPEN)

        resp = self.client.post(URL, {"mode": "run"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["counts"]["shelters_deactivated"], 3)
        self.assertEqual(resp.data["counts"]["shifts_cancelled"], 2)
        for shelter in self.fixtures:
            self.assertFalse(
                Shelter.objects.get(pk=shelter.pk).is_active)
        for shelter in self.real:
            self.assertTrue(Shelter.objects.get(pk=shelter.pk).is_active)
        for shift, expected in (
                (self.future_open, Shift.Status.CANCELLED),
                (self.future_offered, Shift.Status.CANCELLED),
                (self.past_open, Shift.Status.OPEN),
                (self.future_assigned, Shift.Status.ASSIGNED),
                (self.real_shift, Shift.Status.OPEN)):
            shift.refresh_from_db()
            self.assertEqual(shift.status, expected)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, ShiftOffer.Status.CANCELLED)

        # Idempotent: a second run finds nothing left to clean.
        resp = self.client.post(URL, {"mode": "run"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["counts"], {
            "shelters_deactivated": 0,
            "shifts_cancelled": 0,
            "offers_cancelled": 0,
        })
        self.assertEqual(resp.data["shelter_names"], [])

    def test_staff_only_and_mode_validated(self):
        resp = self.client.post(URL, {"mode": "run"}, format="json")
        self.assertEqual(resp.status_code, 401, resp.data)
        organizer = make_user("+14255550402", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        self.auth(organizer)
        resp = self.client.post(URL, {"mode": "run"}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.auth(self.staff)
        resp = self.client.post(URL, {"mode": "delete"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertTrue(all(
            Shelter.objects.get(pk=s.pk).is_active
            for s in self.fixtures))

    def test_production_refused_even_for_staff(self):
        self.auth(self.staff)
        with override_settings(APP_ENVIRONMENT="production"):
            for mode in ("dry-run", "run"):
                resp = self.client.post(
                    URL, {"mode": mode}, format="json")
                self.assertEqual(resp.status_code, 403, resp.data)
        self.assertTrue(all(
            Shelter.objects.get(pk=s.pk).is_active
            for s in self.fixtures))
        self.future_open.refresh_from_db()
        self.assertEqual(self.future_open.status, Shift.Status.OPEN)

    def test_local_allowed(self):
        self.auth(self.staff)
        with override_settings(APP_ENVIRONMENT="local"):
            resp = self.client.post(
                URL, {"mode": "dry-run"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["environment"], "local")
