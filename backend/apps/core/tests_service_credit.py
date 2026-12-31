"""Issue #13: one credited service per family+shelter+date.

Imported meals are authoritative. Completing in-app after an
import links the existing credit instead of creating a second
record; importing after in-app completion is a duplicate.
Cook and delivery families still each get full credit.
Fictional families/shelters only.
"""
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.communications.models import NotificationLog
from apps.families.models import FamilyMember, VolunteerHours
from apps.imports.services import approve_import, create_import
from apps.programs.models import get_default_program
from apps.programs.services import my_history
from apps.shelters.models import Shelter
from apps.shifts.models import DeliveryRun, Photo, ServiceRecord, Shift
from apps.shifts.services import (
    apply_shift_exception,
    assign_family,
    complete_delivery,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class ServiceCreditTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        # Today: delivery completes on/after the Signup date (#141).
        self.date = timezone.localdate()
        self.base = Shelter.objects.create(
            name="Credit Base Shelter", program=self.program,
            city="Fictional", area="Fictional", latitude=47.0,
            longitude=-122.0, meals_needed=50)
        self.near = Shelter.objects.create(
            name="Credit Near Shelter", program=self.program,
            city="Fictional", area="Fictional", latitude=47.05,
            longitude=-122.0, meals_needed=35)
        self.shifts = {
            s.name: Shift.objects.create(
                shelter=s, date=self.date, meals_needed=s.meals_needed)
            for s in (self.base, self.near)}
        self.host_user = User.objects.create_user(
            phone="+14255550401", name="Credit Host")
        self.host, _ = make_family(
            "Credit Host Family", phone=self.host_user.phone,
            user=self.host_user, address="9 Credit Place (fictional)")
        join_program(self.host, self.program)
        self.driver_user = User.objects.create_user(
            phone="+14255550402", name="Credit Driver")
        self.driver, _ = make_family(
            "Credit Driver Family", phone=self.driver_user.phone,
            user=self.driver_user)
        join_program(self.driver, self.program)
        self.coordinator = User.objects.create_user(
            phone="+14255550403", name="Credit Coordinator")

    def test_import_then_complete_keeps_imported_meals_once(self):
        imported = ServiceRecord.objects.create(
            family=self.host, shelter=self.base, service_date=self.date,
            kind=ServiceRecord.Kind.IMPORTED, meals_served=100,
            verified=True, source="import")
        assign_family(self.shifts["Credit Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        complete_delivery(
            DeliveryRun.objects.get(
                shift=self.shifts["Credit Base Shelter"]))
        records = ServiceRecord.objects.filter(family=self.host)
        # Grouped near shelter gets its own credit; base stays the
        # single imported record with its authoritative 100 meals.
        base_records = records.filter(shelter=self.base)
        self.assertEqual(base_records.count(), 1)
        record = base_records.get()
        self.assertEqual(record.id, imported.id)
        self.assertEqual(record.meals_served, 100)
        self.assertEqual(record.kind, ServiceRecord.Kind.IMPORTED)
        self.assertIsNotNone(record.shift_id)
        history = my_history(self.host)
        self.assertEqual(
            history["totals"]["meals_served"],
            100 + records.get(shelter=self.near).meals_served)
        self.assertEqual(
            history["programs"][0]["service_records"][0]
            ["shelter_name"] is not None, True)

    def test_complete_then_import_is_duplicate(self):
        assign_family(self.shifts["Credit Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        complete_delivery(
            DeliveryRun.objects.get(
                shift=self.shifts["Credit Base Shelter"]))
        before = ServiceRecord.objects.filter(
            family=self.host, shelter=self.base).count()
        self.assertEqual(before, 1)
        batch = create_import(self.coordinator, [{
            "date": self.date.isoformat(),
            "shelter": "Credit Base Shelter",
            "family": "Credit Host Family", "meals": "100",
        }], filename="past.csv", program=self.program)
        approve_import(batch)
        self.assertEqual(
            ServiceRecord.objects.filter(
                family=self.host, shelter=self.base).count(), 1)
        self.assertFalse(ServiceRecord.objects.filter(
            family=self.host, shelter=self.base,
            kind=ServiceRecord.Kind.IMPORTED).exists())

    def test_grouped_and_cook_delivery_families_both_credited(self):
        assign_family(self.shifts["Credit Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        assign_family(self.shifts["Credit Base Shelter"], self.driver,
                      "delivery", notify=False)
        run = DeliveryRun.objects.filter(
            shift=self.shifts["Credit Base Shelter"]).first()
        self.assertIsNotNone(run)
        complete_delivery(run)
        for family in (self.host, self.driver):
            records = ServiceRecord.objects.filter(family=family)
            self.assertEqual(records.count(), 2)  # base + grouped near
            self.assertEqual(
                {r.shelter.name: r.meals_served for r in records},
                {"Credit Base Shelter": 50,
                 "Credit Near Shelter": 35})


class DeliveredNeverTappedTests(AnnalakshmiAPITestCase):
    """A Signup nobody marked Delivered still moves on by date, so
    confirming it must record the same service and hours."""

    def setUp(self):
        self.program = get_default_program()
        self.yesterday = timezone.localdate() - timedelta(days=1)
        self.shelter = Shelter.objects.create(
            name="Untapped Shelter", program=self.program,
            city="Fictional", area="Fictional", latitude=47.0,
            longitude=-122.0, meals_needed=50)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=timezone.localdate(),
            meals_needed=50)
        self.organizer = User.objects.create_user(
            phone="+14255550410", name="Untapped Organizer",
            is_staff=True)
        self.host_user, self.host = self.family("Host", "11")
        self.driver_user, self.driver = self.family("Driver", "12")
        _user, self.helper = self.family("Helper", "13")
        FamilyMember.objects.create(
            family=self.host, name="Untapped Kid", is_minor_override=True)

    def family(self, name, digits):
        user = User.objects.create_user(
            phone=f"+142555504{digits}", name=f"Untapped {name}")
        family, _ = make_family(
            f"Untapped {name} Family", phone=user.phone, user=user,
            address="9 Untapped Place (fictional)")
        join_program(family, self.program)
        return user, family

    def staff_team(self, delivery=True):
        """Assign the team, then let the Signup date pass."""
        assign_family(self.shift, self.host, "cook", notify=False)
        if delivery:
            assign_family(self.shift, self.driver, "delivery", notify=False)
        assign_family(self.shift, self.helper, "contributor", notify=False)
        Shift.objects.filter(shelter__program=self.program).update(
            date=self.yesterday)
        self.shift.refresh_from_db()

    def add_picture(self):
        Photo.objects.create(
            shift=self.shift, uploaded_by=self.host_user,
            consent_confirmed=True,
            image_url="https://example.com/fictional.jpg")

    def call(self, user, method, path, data):
        self.client.force_authenticate(user)
        return getattr(self.client, method)(
            f"/api/v1/{path}", data, format="json")

    def host_submit(self, meals=60, user=None):
        self.add_picture()
        resp = self.call(
            user or self.host_user, "post",
            f"shifts/{self.shift.id}/host-submit/",
            {"attendees": "Everyone", "meal": "Rice", "meals_count": meals})
        self.assertEqual(resp.status_code, 200, resp.data)

    def ready_without_pics(self):
        resp = self.call(
            self.organizer, "post", f"shifts/{self.shift.id}/post/",
            {"action": "mark_ready_without_pics", "reason": "No camera"})
        self.assertEqual(resp.status_code, 200, resp.data)

    def mark_posted(self):
        resp = self.call(
            self.organizer, "post", f"shifts/{self.shift.id}/post/", {})
        self.assertEqual(resp.status_code, 200, resp.data)

    def tap_delivered(self, **data):
        run = DeliveryRun.objects.get(shift=self.shift)
        return self.call(
            self.driver_user, "patch", f"delivery-runs/{run.id}/status/",
            {"status": "delivered", **data})

    def meals_by_family(self):
        rows = ServiceRecord.objects.filter(shift=self.shift, verified=True)
        self.assertEqual(
            rows.count(), rows.values("family").distinct().count())
        return {r.family_id: r.meals_served for r in rows}

    def everyone(self, meals):
        return {f.id: meals for f in (self.host, self.driver, self.helper)}

    def home(self, user=None):
        self.client.force_authenticate(user or self.host_user)
        return self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/"
        ).data["volunteer"]

    def stage(self):
        return Shift.objects.get(pk=self.shift.pk).lifecycle_stage

    def test_host_details_record_service_and_hours(self):
        self.staff_team()
        self.assertEqual(self.stage(), Shift.Stage.WAITING_FOR_PICS)
        self.host_submit()
        self.assertEqual(self.meals_by_family(), self.everyone(60))
        # Three hours each: host and child, driver, helper.
        hours = VolunteerHours.objects.filter(
            shift=self.shift, status=VolunteerHours.Status.APPROVED)
        self.assertEqual([row.hours for row in hours], [3, 3, 3, 3])
        run = DeliveryRun.objects.get(shift=self.shift)
        self.assertEqual(run.status, DeliveryRun.Status.DELIVERED)
        self.assertEqual(run.meals_delivered, 60)
        self.assertFalse(self.shift.offers.filter(status="accepted").exists())
        # Pictures are already in: nobody is asked for them again.
        self.assertFalse(NotificationLog.objects.filter(
            reference_type="delivery_run").exists())
        self.mark_posted()
        self.assertEqual(self.stage(), Shift.Stage.COMPLETED)
        self.assertEqual(self.meals_by_family(), self.everyone(60))
        self.assertEqual(hours.count(), 4)

    def test_ready_without_pics_records_service(self):
        self.staff_team()
        self.ready_without_pics()
        self.assertEqual(self.meals_by_family(), self.everyone(50))

    def test_no_delivery_family_still_credits_host_and_helper(self):
        self.staff_team(delivery=False)
        self.host_submit()
        self.assertEqual(
            self.meals_by_family(), {self.host.id: 60, self.helper.id: 60})
        self.assertFalse(
            DeliveryRun.objects.filter(shift=self.shift).exists())

    def test_waiting_signup_has_no_credit_and_can_be_a_no_show(self):
        self.staff_team()
        self.assertEqual(self.meals_by_family(), {})
        apply_shift_exception(self.shift, "no_show", actor=self.organizer)
        self.assertEqual(self.stage(), Shift.Stage.CANCELLED)
        self.assertEqual(self.meals_by_family(), {})

    def test_signup_already_ready_is_recorded_when_posted(self):
        self.staff_team()
        self.add_picture()
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.READY_FOR_POST, host_meals_count=60,
            host_submitted_at=timezone.now())
        self.mark_posted()
        self.assertEqual(self.meals_by_family(), self.everyone(60))

    def test_late_delivered_tap_never_moves_signup_back(self):
        self.staff_team()
        self.host_submit()
        self.assertEqual(self.tap_delivered().status_code, 200)
        self.assertEqual(self.stage(), Shift.Stage.READY_FOR_POST)
        self.mark_posted()
        self.assertEqual(self.tap_delivered().status_code, 200)
        self.assertEqual(self.stage(), Shift.Stage.COMPLETED)
        self.assertEqual(self.meals_by_family(), self.everyone(60))

    def test_delivered_meals_win_over_later_host_count(self):
        self.staff_team()
        self.assertEqual(
            self.tap_delivered(meals_delivered=55).status_code, 200)
        self.host_submit(meals=70)
        self.assertEqual(self.meals_by_family(), self.everyone(55))
        self.assertEqual(
            DeliveryRun.objects.get(shift=self.shift).meals_delivered, 55)

    def test_unlikely_host_count_credits_planned_meals(self):
        self.staff_team()
        self.host_submit(meals=5000)
        self.assertEqual(self.meals_by_family(), self.everyone(50))

    def test_organizer_can_confirm_a_larger_count(self):
        self.staff_team()
        self.host_submit(meals=150, user=self.organizer)
        self.assertEqual(self.meals_by_family(), self.everyone(150))

    def test_called_off_delivery_family_gets_no_credit(self):
        self.staff_team()
        DeliveryRun.objects.filter(shift=self.shift).update(
            status=DeliveryRun.Status.CANCELLED)
        self.host_submit()
        self.assertEqual(
            self.meals_by_family(), {self.host.id: 60, self.helper.id: 60})
        self.assertEqual(
            DeliveryRun.objects.get(shift=self.shift).status,
            DeliveryRun.Status.CANCELLED)

    def test_grouped_shelters_keep_their_own_meals(self):
        near = Shelter.objects.create(
            name="Untapped Near Shelter", program=self.program,
            city="Fictional", area="Fictional", latitude=47.05,
            longitude=-122.0, meals_needed=35)
        Shift.objects.create(
            shelter=near, date=timezone.localdate(), meals_needed=35)
        self.staff_team()
        self.host_submit(meals=85)
        for family in (self.host, self.driver, self.helper):
            self.assertEqual(
                {r.shelter.name: r.meals_served for r in
                 ServiceRecord.objects.filter(family=family)},
                {"Untapped Shelter": 50, "Untapped Near Shelter": 35})
        # Hours count once per person, not once per shelter.
        self.assertEqual(VolunteerHours.objects.count(), 4)
        # Home: both shelters served, one thank-you post waiting.
        history = self.home()["history"]
        self.assertEqual(history["total_services"], 2)
        self.assertEqual(history["meals_served"], 85)
        self.assertEqual(history["pending_post_services"], 1)
        self.mark_posted()
        self.assertEqual(
            self.home()["history"]["pending_post_services"], 0)

    def test_home_asks_host_for_pics_after_delivered(self):
        near = Shelter.objects.create(
            name="Untapped Near Shelter", program=self.program,
            city="Fictional", area="Fictional", latitude=47.05,
            longitude=-122.0, meals_needed=35)
        Shift.objects.create(
            shelter=near, date=timezone.localdate(), meals_needed=35)
        self.staff_team()

        def cards(user=None):
            return [(c["shift_id"], c["total_meals"])
                    for c in self.home(user)["waiting_for_pics_items"]]

        card = [(str(self.shift.id), 85)]  # one card for the group
        self.assertEqual(cards(), card)
        self.assertEqual(self.tap_delivered().status_code, 200)
        self.assertEqual(cards(), card)
        self.assertEqual(cards(self.driver_user), [])  # host only
        # Credit counted once: the waiting Signup is not added again.
        history = self.home()["history"]
        self.assertEqual(history["total_services"], 2)
        self.assertEqual(history["meals_served"], 85)
        self.host_submit(meals=85)
        self.assertEqual(cards(), [])
