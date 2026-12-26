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
from apps.imports.services import approve_import, create_import
from apps.programs.models import get_default_program
from apps.programs.services import my_history
from apps.shelters.models import Shelter
from apps.shifts.models import DeliveryRun, ServiceRecord, Shift
from apps.shifts.services import assign_family, complete_delivery

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def next_sunday():
    today = timezone.localdate()
    return today + timedelta(days=(6 - today.weekday()) % 7 or 7)


class ServiceCreditTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.date = next_sunday()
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
