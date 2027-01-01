"""A shelter that closes and reopens gets its Signups back.
Fictional data only."""
from datetime import time, timedelta

from django.utils import timezone

from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts import services
from apps.shifts.models import (
    DeliveryRun,
    MenuItem,
    ReplacementRequest,
    Shift,
    SupplyClaim,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class ReopenShelterTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.sundays = services.next_sundays(
            self.today + timedelta(days=1), 3)
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Example Shelter", slug="example-shelter",
            address="1 Example Avenue", program=self.program,
            meals_needed=30)
        organizer = make_user("+14255550701", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        self.host, _ = make_family("Host Family", phone="+14255550704")
        join_program(self.host, self.program)
        auth(self.client, organizer)

    def _close(self):
        resp = self.client.post(
            f"/api/v1/shelters/{self.shelter.id}/closure/",
            {"note": "Renovation"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)

    def _reopen(self):
        resp = self.client.patch(
            f"/api/v1/shelters/{self.shelter.id}/",
            {"is_active": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)

    def _generate(self):
        resp = self.client.post(
            "/api/v1/shifts/generate/",
            {"shelter_id": str(self.shelter.id), "weeks": 4,
             "offer_next": False}, format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        return resp.data["created_count"]

    def _add(self, date, **extra):
        return self.client.post("/api/v1/shifts/create/", {
            "shelter_id": str(self.shelter.id),
            "date": date.isoformat(), **extra}, format="json")

    def test_generate_brings_back_signups_the_closure_cancelled(self):
        self._generate()
        self._close()
        closed = Shift.objects.filter(shelter=self.shelter)
        self.assertEqual(
            set(closed.values_list("status", "cancel_reason")),
            {("cancelled", "shelter_closed")})
        self.assertEqual(
            closed.first().cancellation_label, "Cancelled by organizer")
        self.assertEqual(self._generate(), 0)  # Still closed.
        self._reopen()
        self.assertEqual(self._generate(), 4)
        for shift in closed.all():
            self.assertEqual(
                (shift.status, shift.cancel_reason, shift.cancelled_at,
                 shift.cancellation_source, shift.notes),
                ("open", "", None, "", ""))
        self.assertEqual(self._generate(), 0)

    def test_signup_comes_back_without_its_old_team(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.sundays[0], meals_needed=30,
            start_time=time(14, 30), menu_mode="in_app",
            supply_checks={"rice": True})
        shift.menu_items.add(MenuItem.objects.create(name="Example rice"))
        services.assign_family(shift, self.host, "cook_delivery")
        offer = shift.offers.get(family=self.host)
        claim = SupplyClaim.objects.create(
            shift=shift, line_key="rice", family=self.host)
        request = ReplacementRequest.objects.create(
            shift=shift, offer=offer, requested_by_family=self.host)
        self._close()
        self._reopen()
        self._generate()

        shift = Shift.objects.get(pk=shift.pk)
        self.assertEqual(shift.status, "open")
        self.assertIsNone(services.slot_family(shift, "cook"))
        self.assertIsNone(services.slot_family(shift, "delivery"))
        self.assertEqual(shift.start_time, time(14, 30))
        self.assertEqual(shift.menu_mode, "unset")
        self.assertEqual(shift.supply_checks, {})
        self.assertFalse(shift.menu_items.exists())
        claim.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(claim.status, "released")
        self.assertEqual(request.status, "cancelled")

        # The next family starts with a planned delivery.
        other, _ = make_family("Next Family", phone="+14255550705")
        join_program(other, self.program)
        services.assign_family(shift, other, "cook_delivery")
        run = DeliveryRun.objects.get(shift=shift)
        self.assertEqual((run.family, run.status), (other, "planned"))

    def test_a_single_cancelled_date_stays_cancelled(self):
        self._generate()
        shift = Shift.objects.filter(shelter=self.shelter).last()
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/exception/",
            {"kind": "shelter_closure"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self._close()
        self._reopen()
        self.assertEqual(self._generate(), 3)
        shift.refresh_from_db()
        self.assertEqual(shift.status, "cancelled")

        # Adding that date by hand is a clear ask, so it reopens.
        resp = self._add(shift.date, start_time="15:00", meals_needed=12)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["id"], str(shift.id))
        shift.refresh_from_db()
        self.assertEqual(
            (shift.status, shift.start_time, shift.meals_needed, shift.notes),
            ("open", time(15, 0), 12, ""))
        self.assertEqual(self._add(shift.date).status_code, 409)

    def test_closed_shelter_and_todays_signup_are_not_reopened_by_add(self):
        self._generate()
        self._close()
        self.assertEqual(self._add(self.sundays[0]).status_code, 409)
        self._reopen()
        Shift.objects.update_or_create(
            shelter=self.shelter, date=self.today,
            defaults={"status": "cancelled", "cancel_reason": ""})
        self.assertEqual(self._add(self.today).status_code, 409)

    def test_closure_is_not_listed_as_an_auto_cancel(self):
        self._generate()
        self._close()
        shift = Shift.objects.filter(shelter=self.shelter).first()
        self.assertEqual(services.invite_status_rows(shift), [])
