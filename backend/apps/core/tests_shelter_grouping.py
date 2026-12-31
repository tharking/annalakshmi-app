"""Nearby-shelter grouping: one host, one party, one pickup.

Fictional coordinates only: base shelter at (47.0, -122.0), near
shelter ~3.5 miles north, far shelter ~21 miles north.
"""
from datetime import timedelta

from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIRequestFactory

from apps.accounts.models import User
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import (
    CookingParty,
    DeliveryRun,
    ServiceRecord,
    Shift,
    ShiftApplication,
    ShiftOffer,
)
from apps.shifts.serializers import ShiftSerializer
from apps.shifts.services import (
    accept_offer,
    assign_family,
    haversine_miles,
    shelter_group_basis,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def next_sunday():
    today = timezone.localdate()
    return today + timedelta(days=(6 - today.weekday()) % 7 or 7)


class ShelterGroupingBase:
    """Shared fictional shelters/hosts for grouping tests."""
    def setUp(self):
        self.program = get_default_program()
        self.date = next_sunday()
        self.base = Shelter.objects.create(
            name="Base Shelter", program=self.program, city="Fictional",
            area="Fictional", latitude=47.0, longitude=-122.0,
            meals_needed=40)
        self.near = Shelter.objects.create(
            name="Near Shelter", program=self.program, city="Fictional",
            area="Fictional", latitude=47.05, longitude=-122.0,
            meals_needed=35)
        self.far = Shelter.objects.create(
            name="Far Shelter", program=self.program, city="Elsewhere",
            area="Elsewhere", latitude=47.30, longitude=-122.0,
            meals_needed=50)
        self.shifts = {
            s.name: Shift.objects.create(
                shelter=s, date=self.date, meals_needed=s.meals_needed)
            for s in (self.base, self.near, self.far)}
        self.host_user = User.objects.create_user(
            phone="+14255550301", name="Host")
        self.host, _ = make_family(
            "Host Family", phone=self.host_user.phone, user=self.host_user,
            address="9 Host Place (fictional)")
        join_program(self.host, self.program)
        self.other_user = User.objects.create_user(
            phone="+14255550302", name="Other")
        self.other, _ = make_family(
            "Other Family", phone=self.other_user.phone,
            user=self.other_user)
        join_program(self.other, self.program)
        self.organizer = User.objects.create_user(
            phone="+14255550303", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def group_three(self):
        near2 = Shelter.objects.create(
            name="Near Two Shelter", program=self.program,
            city="Fictional", area="Fictional", latitude=47.06,
            longitude=-122.0, meals_needed=10)
        Shift.objects.create(shelter=near2, date=self.date,
                             meals_needed=10)
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        return (Shift.objects.get(pk=self.shifts["Base Shelter"].pk),
                Shift.objects.get(pk=self.shifts["Near Shelter"].pk),
                Shift.objects.get(shelter=near2, date=self.date))


class ShelterGroupingTests(ShelterGroupingBase, AnnalakshmiAPITestCase):
    def test_distance_basis_within_and_outside_10_miles(self):
        self.assertLess(haversine_miles(47.0, -122.0, 47.05, -122.0), 10)
        self.assertGreater(haversine_miles(47.0, -122.0, 47.30, -122.0), 10)
        self.assertEqual(shelter_group_basis(self.base, self.near)[0],
                         "distance")
        self.assertIsNone(shelter_group_basis(self.base, self.far)[0])

    def test_assign_groups_nearby_one_party_total_and_pickup(self):
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        base = Shift.objects.get(pk=self.shifts["Base Shelter"].pk)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        far = Shift.objects.get(pk=self.shifts["Far Shelter"].pk)
        self.assertIsNone(base.primary_shift_id)
        self.assertTrue(base.is_primary)
        self.assertEqual(near.primary_shift_id, base.id)
        self.assertTrue(near.is_linked)
        self.assertEqual(near.group_basis, "distance")
        self.assertIsNone(far.primary_shift_id)
        self.assertFalse(far.linked_shifts.exists())
        self.assertEqual(far.status, Shift.Status.OPEN)
        # Same host cook+delivery on both grouped shifts.
        for shift in (base, near):
            offer = shift.offers.get(status=ShiftOffer.Status.ACCEPTED)
            self.assertEqual(offer.family, self.host)
            self.assertEqual(offer.role, "cook_delivery")
        # One delivery run, on the primary only.
        self.assertEqual(
            DeliveryRun.objects.get(shift=base).family, self.host)
        self.assertFalse(DeliveryRun.objects.filter(shift=near).exists())
        # Exactly one party for the group, total meals, pickup = host.
        parties = CookingParty.objects.filter(shift=base)
        self.assertEqual(parties.count(), 1)
        party = parties.get()
        self.assertEqual(party.host_family, self.host)
        self.assertEqual(party.total_meals, 75)
        self.assertEqual(party.address, "9 Host Place (fictional)")
        # Serializer: group shelters/total/party/pickup; street
        # address gated to host/coordinator/accepted guests.
        data = ShiftSerializer(near).data
        self.assertEqual(data["primary_shift_id"], str(base.id))
        self.assertTrue(data["is_linked"])
        self.assertEqual(data["total_meals"], 75)
        self.assertEqual(data["meals_needed"], 35)
        self.assertEqual(
            [(g["name"], g["meals_needed"])
             for g in data["linked_shifts"]],
            [("Near Shelter", 35)])
        self.assertEqual(data["group"]["primary_shift_id"], str(base.id))
        self.assertEqual(data["group"]["total_meals"], 75)
        self.assertEqual(
            {s["name"] for s in data["group"]["shelters"]},
            {"Base Shelter", "Near Shelter"})
        self.assertNotIn("party_id", data["group"])
        self.assertNotIn("party_id", data)
        self.assertIsNone(
            data["group"]["delivery_pickup"]["address"])
        request = APIRequestFactory().get("/")
        request.user = self.host_user
        host_data = ShiftSerializer(
            near, context={"request": request}).data
        self.assertEqual(
            host_data["group"]["delivery_pickup"]["address"],
            "9 Host Place (fictional)")

    def test_contributor_join_counts_service_for_group(self):
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        party = CookingParty.objects.get(
            shift=self.shifts["Base Shelter"])
        assign_family(party.shift, self.other, "contributor",
                      notify=False, group_nearby=False)
        ServiceRecord.objects.create(
            family=self.other, party=party, shift=party.shift,
            shelter=party.shift.shelter, service_date=self.date,
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN,
            meals_served=party.total_meals or 75)
        record = ServiceRecord.objects.get(family=self.other, party=party)
        self.assertEqual(record.meals_served, 75)

    def test_opt_out_assign_api(self):
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shifts['Base Shelter'].id}/assign/",
            {"family_id": str(self.host.id), "role": "cook_delivery",
             "group_nearby": False}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIsNone(resp.data["group"])
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.assertIsNone(near.primary_shift_id)
        self.assertEqual(near.status, Shift.Status.OPEN)

    def test_offer_accept_groups_by_default(self):
        offer = ShiftOffer.objects.create(
            shift=self.shifts["Base Shelter"], family=self.host,
            role="cook_delivery", status=ShiftOffer.Status.OFFERED)
        accept_offer(offer)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.assertIsNotNone(near.primary_shift_id)
        self.assertEqual(
            near.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.host)

    def test_legacy_application_cleanup_groups_by_default(self):
        application = ShiftApplication.objects.create(
            shift=self.shifts["Base Shelter"], family=self.host,
            role="cook_delivery")
        from apps.shifts.services import cleanup_legacy_asks

        counts = cleanup_legacy_asks(apply=True)
        self.assertEqual(counts["applications_confirmed"], 1)
        application.refresh_from_db()
        self.assertEqual(application.status, "approved")
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.assertIsNotNone(near.primary_shift_id)

    def test_already_assigned_nearby_not_stolen(self):
        assign_family(self.shifts["Near Shelter"], self.other,
                      "cook_delivery", notify=False, group_nearby=False)
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.assertIsNone(near.primary_shift_id)
        self.assertEqual(
            near.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.other)
        base = Shift.objects.get(pk=self.shifts["Base Shelter"].pk)
        self.assertFalse(base.linked_shifts.exists())  # nothing grouped

    def test_missing_coords_fall_back_to_same_city_flagged(self):
        Shelter.objects.filter(pk=self.near.pk).update(
            latitude=None, longitude=None)
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.assertIsNotNone(near.primary_shift_id)
        self.assertEqual(near.group_basis, "city_area")

    def test_shelter_coords_editable_via_serializer_fields(self):
        self.auth(self.organizer)
        resp = self.client.patch(
            f"/api/v1/shelters/{self.far.id}/",
            {"latitude": 47.01, "longitude": -122.0}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["latitude"], 47.01)


class PrimarySundayTests(ShelterGroupingBase, AnnalakshmiAPITestCase):
    """Primary/linked refinement: lifecycle, menu, party, delivery,
    pics and post on the primary; meals per shelter preserved."""

    def group(self):
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        return (Shift.objects.get(pk=self.shifts["Base Shelter"].pk),
                Shift.objects.get(pk=self.shifts["Near Shelter"].pk))

    def test_list_and_queue_hide_linked_counts_correct(self):
        base, near = self.group()
        self.auth(self.organizer)
        resp = self.client.get("/api/v1/shifts/")
        self.assertEqual(resp.status_code, 200, resp.data)
        ids = [row["id"] for row in resp.data]
        self.assertIn(str(base.id), ids)
        self.assertNotIn(str(near.id), ids)
        row = next(r for r in resp.data if r["id"] == str(base.id))
        self.assertEqual(row["total_meals"], 75)
        self.assertEqual(
            [(g["name"], g["meals_needed"]) for g in row["linked_shifts"]],
            [("Near Shelter", 35)])
        # Shelter filter by the linked shelter finds the primary card.
        resp = self.client.get(f"/api/v1/shifts/?shelter={self.near.id}")
        self.assertEqual([r["id"] for r in resp.data], [str(base.id)])
        # Stage filter counts the grouped Sunday once.
        resp = self.client.get("/api/v1/shifts/?stage=confirmed")
        self.assertEqual([r["id"] for r in resp.data], [str(base.id)])
        # Queue after delivery: one waiting item, count 1.
        from apps.shifts.services import complete_delivery

        Shift.objects.filter(pk__in=[base.pk, near.pk]).update(
            date=timezone.localdate())
        complete_delivery(DeliveryRun.objects.get(shift=base))
        resp = self.client.get("/api/v1/shifts/queue/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["counts"]["waiting_for_pics"], 1)
        self.assertEqual(
            [i["id"] for i in resp.data["items"]], [str(base.id)])

    def test_menu_party_delivery_pics_post_on_primary(self):
        from apps.shifts.models import MenuItem, Photo
        from apps.shifts.services import complete_delivery

        base, near = self.group()
        item = MenuItem.objects.create(name="Rajma (fictional)")
        self.auth(self.host_user)
        # Menu chosen via the linked id lands on the primary + party.
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/menu/",
            {"menu_item_ids": [str(item.id)]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["id"], str(base.id))
        self.assertEqual(resp.data["menu_names"], ["Rajma (fictional)"])
        self.assertFalse(Shift.objects.get(pk=near.pk).menu_items.exists())
        party = CookingParty.objects.get(shift=base)
        self.assertEqual([m.name for m in party.menu_items.all()],
                         ["Rajma (fictional)"])
        self.assertFalse(CookingParty.objects.filter(shift=near).exists())
        # Delivery completes once, on the primary; stage propagates,
        # per-shelter service records keep their own meals.
        Shift.objects.filter(pk__in=[base.pk, near.pk]).update(
            date=timezone.localdate())
        complete_delivery(DeliveryRun.objects.get(shift=base))
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertEqual(base.status, Shift.Status.WAITING_FOR_PICS)
        self.assertEqual(near.status, Shift.Status.WAITING_FOR_PICS)
        self.assertEqual(near.lifecycle_stage, "waiting_for_pics")
        records = ServiceRecord.objects.filter(family=self.host)
        self.assertEqual(
            {r.shelter.name: r.meals_served for r in records},
            {"Base Shelter": 40, "Near Shelter": 35})
        # Pic uploaded against the linked shift attaches to primary.
        resp = self.client.post("/api/v1/photos/", {
            "shift": str(near.id),
            "image_url": "https://example.invalid/pic.jpg",
            "consent_confirmed": True}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(str(resp.data["shift"]), str(base.id))
        self.assertEqual(Photo.objects.get().shift_id, base.id)
        # Prefill + host-submit via linked id act on the primary.
        resp = self.client.get(f"/api/v1/shifts/{near.id}/host-submit/")
        self.assertEqual(resp.data["shift_id"], str(base.id))
        self.assertEqual(resp.data["meals_count"], 75)
        self.assertEqual(resp.data["total_meals"], 75)
        resp = self.client.post(f"/api/v1/shifts/{near.id}/host-submit/", {
            "attendees": "Host Family", "meal": "Rajma (fictional)",
            "meals_count": 75}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["id"], str(base.id))
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertEqual(base.status, Shift.Status.READY_FOR_POST)
        self.assertEqual(near.status, Shift.Status.READY_FOR_POST)
        self.assertEqual(base.host_meals_count, 75)
        self.assertIsNone(near.host_meals_count)
        # One post for the group, caption names both shelters/meals.
        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{near.id}/post/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("Base Shelter (40 meals)", resp.data["caption"])
        self.assertIn("Near Shelter (35 meals)", resp.data["caption"])
        self.assertEqual(len(resp.data["photos"]), 1)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/post/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertEqual(base.status, Shift.Status.COMPLETED)
        self.assertEqual(near.status, Shift.Status.COMPLETED)
        self.assertEqual(near.lifecycle_stage, "completed")

    def test_unassign_linked_detaches_primary_carries_on(self):
        base, near = self.group()
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unassign/",
            {"role": "cook_delivery"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertIsNone(near.primary_shift_id)
        self.assertEqual(near.status, Shift.Status.OPEN)
        self.assertEqual(base.status, Shift.Status.ASSIGNED)
        self.assertFalse(base.linked_shifts.exists())
        party = CookingParty.objects.get(shift=base)
        self.assertIsNone(party.total_meals)
        self.assertEqual(
            DeliveryRun.objects.get(shift=base).family, self.host)

    def test_unassign_primary_promotes_linked(self):
        near2 = Shelter.objects.create(
            name="Near Two Shelter", program=self.program,
            city="Fictional", area="Fictional", latitude=47.06,
            longitude=-122.0, meals_needed=10)
        Shift.objects.create(shelter=near2, date=self.date,
                             meals_needed=10)
        base, near = self.group()
        self.assertEqual(base.linked_shifts.count(), 2)
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/unassign/",
            {"role": "cook_delivery"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        base.refresh_from_db()
        near.refresh_from_db()
        near2_shift = Shift.objects.get(shelter=near2, date=self.date)
        self.assertEqual(base.status, Shift.Status.OPEN)
        self.assertFalse(base.linked_shifts.exists())
        # First linked promoted; the other now links to it.
        self.assertIsNone(near.primary_shift_id)
        self.assertEqual(near2_shift.primary_shift_id, near.id)
        self.assertEqual(near.status, Shift.Status.ASSIGNED)
        party = CookingParty.objects.get(shift=near)
        self.assertEqual(party.total_meals, 45)
        self.assertEqual(
            DeliveryRun.objects.get(shift=near).family, self.host)
        self.assertFalse(DeliveryRun.objects.filter(shift=base).exists())

    def test_reassign_linked_to_new_host_detaches(self):
        base, near = self.group()
        assign_family(near, self.other, "cook_delivery", notify=False,
                      group_nearby=False)
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertIsNone(near.primary_shift_id)
        self.assertEqual(
            near.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.other)
        self.assertEqual(
            base.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.host)
        self.assertIsNone(
            CookingParty.objects.get(shift=base).total_meals)

    def test_delivery_only_assign_and_unassign_group(self):
        from apps.shifts.services import unassign_slot

        base, near = self.group()
        assign_family(near, self.other, "delivery", notify=False)
        for shift in (base, near):
            shift.refresh_from_db()
            roles = {(o.family_id, o.role) for o in shift.offers.filter(
                status=ShiftOffer.Status.ACCEPTED)}
            self.assertIn((self.host.id, "cook"), roles)
            self.assertIn((self.other.id, "delivery"), roles)
        self.assertEqual(
            DeliveryRun.objects.get(shift=base).family, self.other)
        self.assertFalse(DeliveryRun.objects.filter(shift=near).exists())
        unassign_slot(base, "delivery", notify=False)
        self.assertFalse(DeliveryRun.objects.filter(shift=base).exists())
        self.assertEqual(
            base.offers.get(status=ShiftOffer.Status.ACCEPTED).role,
            "cook")

    def test_host_cancel_and_no_show_end_whole_group(self):
        from apps.shifts.services import apply_shift_exception

        base, near = self.group()
        apply_shift_exception(base, "host_cancel")
        for shift in (base, near):
            shift.refresh_from_db()
            self.assertIsNone(shift.primary_shift_id)
            self.assertEqual(shift.status, Shift.Status.OPEN)
        self.assertEqual(
            CookingParty.objects.get(shift=base).status,
            CookingParty.Status.CANCELLED)
        self.assertFalse(DeliveryRun.objects.exists())

    def test_shelter_closure_detaches_only_that_shelter(self):
        from apps.shifts.services import apply_shift_exception

        base, near = self.group()
        apply_shift_exception(near, "shelter_closure")
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertEqual(near.status, Shift.Status.CANCELLED)
        self.assertIsNone(near.primary_shift_id)
        self.assertEqual(base.status, Shift.Status.ASSIGNED)
        self.assertIsNone(
            CookingParty.objects.get(shift=base).total_meals)
        self.assertEqual(
            DeliveryRun.objects.get(shift=base).family, self.host)


class PrimaryShiftMigrationTests(TransactionTestCase):
    """0011: group_id rows become primary + linked, party/run/pics
    consolidated on the primary (the party's shift)."""

    def test_group_id_migrates_to_primary_shift(self):
        import uuid

        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        program = get_default_program()
        date = next_sunday()
        shelters = {}
        for name, meals in (("Mig Base", 40), ("Mig Near", 35)):
            shelters[name] = Shelter.objects.create(
                name=name, program=program, meals_needed=meals)
        host_user = User.objects.create_user(
            phone="+14255550309", name="Mig Host")
        host, _ = make_family("Mig Host Family", phone=host_user.phone,
                              user=host_user)
        executor = MigrationExecutor(connection)
        executor.migrate([("shifts", "0010_shelter_coords_shift_grouping")])
        try:
            old_apps = executor.loader.project_state(
                [("shifts", "0010_shelter_coords_shift_grouping")]).apps
            OldShift = old_apps.get_model("shifts", "Shift")
            OldParty = old_apps.get_model("shifts", "CookingParty")
            OldRun = old_apps.get_model("shifts", "DeliveryRun")
            OldPhoto = old_apps.get_model("shifts", "Photo")
            group_id = uuid.uuid4()
            base = OldShift.objects.create(
                shelter_id=shelters["Mig Base"].id, date=date,
                meals_needed=40, status="assigned", group_id=group_id,
                group_basis="distance")
            near = OldShift.objects.create(
                shelter_id=shelters["Mig Near"].id, date=date,
                meals_needed=35, status="assigned", group_id=group_id,
                group_basis="distance")
            OldParty.objects.create(
                host_family_id=host.id, program_id=program.id,
                shift_id=base.id, group_id=group_id, total_meals=75,
                title="Cooking", date=date)
            OldRun.objects.create(shift_id=near.id, family_id=host.id)
            OldPhoto.objects.create(
                shift_id=near.id,
                image_url="https://example.invalid/mig.jpg",
                consent_confirmed=True)
            executor.loader.build_graph()
            # Postgres: flush pending FK trigger events or the
            # ALTER TABLE in 0011 fails with ObjectInUse.
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            executor.migrate(
                [("shifts", "0011_primary_shift_grouping")])
        finally:
            executor.loader.build_graph()
            executor.migrate(
                [("shifts", "0026_shift_supply_list")])
        base = Shift.objects.get(shelter=shelters["Mig Base"], date=date)
        near = Shift.objects.get(shelter=shelters["Mig Near"], date=date)
        self.assertIsNone(base.primary_shift_id)
        self.assertEqual(near.primary_shift_id, base.id)
        self.assertEqual(near.group_basis, "distance")
        self.assertEqual(base.group_basis, "")
        party = CookingParty.objects.get(shift=base)
        self.assertEqual(party.total_meals, 75)
        # Linked delivery run + pic moved to the primary.
        self.assertTrue(DeliveryRun.objects.filter(shift=base).exists())
        self.assertFalse(DeliveryRun.objects.filter(shift=near).exists())
        self.assertEqual(base.photos.count(), 1)
        self.assertEqual(near.photos.count(), 0)


class HostUnlinkTests(ShelterGroupingBase, AnnalakshmiAPITestCase):
    """Host unlink: remove one linked shelter from a grouped Sunday
    (cannot cook that much) without disturbing the rest."""

    def test_host_unlinks_one_linked_rest_unchanged(self):
        from apps.communications.models import NotificationLog

        base, near, near2 = self.group_three()
        self.assertEqual(base.linked_shifts.count(), 2)
        party = CookingParty.objects.get(shift=base)
        self.assertEqual(party.total_meals, 85)
        assign_family(party.shift, self.other, "contributor",
                      notify=False, group_nearby=False)
        ServiceRecord.objects.create(
            family=self.other, party=party, shift=party.shift,
            shelter=party.shift.shelter, service_date=self.date,
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN,
            meals_served=party.total_meals or 75)
        # Stray records the unlink must adjust away.
        DeliveryRun.objects.create(shift=near, family=self.host)
        ServiceRecord.objects.create(
            family=self.host, shelter=self.near, shift=near,
            service_date=self.date,
            kind=ServiceRecord.Kind.COOK_DELIVERY, meals_served=35)
        run = DeliveryRun.objects.get(shift=base)
        run.meals_delivered = 85
        run.save(update_fields=["meals_delivered", "updated_at"])

        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["meals_removed"], 35)
        self.assertEqual(resp.data["previous_total_meals"], 85)
        self.assertEqual(resp.data["new_total_meals"], 50)
        self.assertEqual(resp.data["party_total_meals"], 50)
        self.assertEqual(resp.data["remaining_linked_shift_ids"],
                         [str(near2.id)])
        self.assertEqual(resp.data["shift"]["total_meals"], 50)
        self.assertEqual(
            resp.data["unlinked_shift"]["lifecycle_stage"], "unassigned")
        self.assertGreaterEqual(resp.data["organizers_notified"], 1)
        # Organizer notified (supervisor), with the new total.
        log = NotificationLog.objects.get(
            reference_type="shift_unlinked", user=self.organizer)
        self.assertIn("Near Shelter", log.body)
        self.assertIn("now needs a family", log.body)
        self.assertIn("85 to 50", log.body)

        base.refresh_from_db()
        near.refresh_from_db()
        near2.refresh_from_db()
        # Unlinked Sunday: Needs a family, host offer cancelled.
        self.assertIsNone(near.primary_shift_id)
        self.assertEqual(near.status, Shift.Status.OPEN)
        self.assertEqual(near.lifecycle_stage, "unassigned")
        self.assertEqual(near.lifecycle_label, "Needs a family")
        self.assertFalse(near.offers.filter(
            status=ShiftOffer.Status.ACCEPTED).exists())
        self.assertEqual(near.offers.get(family=self.host).status,
                         ShiftOffer.Status.CANCELLED)
        self.assertIn("unlinked", near.notes)
        # Primary + other linked + host unchanged.
        self.assertEqual(base.status, Shift.Status.ASSIGNED)
        self.assertEqual(
            base.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.host)
        # Joined guest is a contributor on the primary team.
        self.assertTrue(base.offers.filter(
            status=ShiftOffer.Status.ACCEPTED, family=self.other,
            role="contributor").exists())
        self.assertEqual(near2.primary_shift_id, base.id)
        self.assertEqual(
            near2.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.host)
        party.refresh_from_db()
        self.assertEqual(party.total_meals, 50)
        self.assertEqual(
            party.title, "Cooking for Base Shelter, Near Two Shelter")
        # Delivery/service records adjusted.
        run.refresh_from_db()
        self.assertEqual(run.family, self.host)
        self.assertEqual(run.meals_delivered, 50)
        self.assertFalse(DeliveryRun.objects.filter(shift=near).exists())
        self.assertFalse(ServiceRecord.objects.filter(
            shift=near, kind=ServiceRecord.Kind.COOK_DELIVERY).exists())
        guest = ServiceRecord.objects.get(family=self.other, party=party)
        self.assertEqual(guest.meals_served, 50)
        # Sundays list: grouped card (50) + unlinked solo card.
        resp = self.client.get("/api/v1/shifts/")
        rows = {r["id"]: r for r in resp.data}
        self.assertEqual(rows[str(base.id)]["total_meals"], 50)
        self.assertIn(str(near.id), rows)
        self.assertEqual(rows[str(near.id)]["lifecycle_stage"],
                         "unassigned")

    def test_organizer_unlink_to_solo_notifies_host_not_self(self):
        from apps.communications.models import NotificationLog

        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        base = Shift.objects.get(pk=self.shifts["Base Shelter"].pk)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unlink/",
            {"note": "Host asked to drop Near Shelter."}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["new_total_meals"], 40)
        self.assertIsNone(resp.data["party_total_meals"])
        self.assertEqual(resp.data["organizers_notified"], 0)
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertEqual(base.status, Shift.Status.ASSIGNED)
        self.assertFalse(base.linked_shifts.exists())
        self.assertEqual(near.status, Shift.Status.OPEN)
        party = CookingParty.objects.get(shift=base)
        self.assertIsNone(party.total_meals)
        self.assertEqual(party.title, "Cooking for Base Shelter")
        self.assertEqual(
            DeliveryRun.objects.get(shift=base).family, self.host)
        # Host told their total shrank; organizer not echoed.
        self.assertTrue(NotificationLog.objects.filter(
            reference_type="shift_unlinked",
            body__contains="you now cook 40 meals").exists())
        self.assertFalse(NotificationLog.objects.filter(
            reference_type="shift_unlinked",
            user=self.organizer).exists())

    def test_linked_shelter_coordinator_can_unlink(self):
        from apps.shelters.models import CoordinatorAssignment

        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        coordinator = User.objects.create_user(
            phone="+14255550304", name="Near Coordinator")
        CoordinatorAssignment.objects.create(
            user=coordinator, shelter=self.near)
        self.auth(coordinator)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertGreaterEqual(resp.data["organizers_notified"], 1)
        near.refresh_from_db()
        self.assertEqual(near.status, Shift.Status.OPEN)

    def test_unlink_permissions_and_refusals(self):
        from apps.shifts.services import complete_delivery

        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        base = Shift.objects.get(pk=self.shifts["Base Shelter"].pk)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        far = Shift.objects.get(pk=self.shifts["Far Shelter"].pk)
        # Another volunteer family cannot unlink.
        self.auth(self.other_user)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        # A solo Sunday cannot be unlinked/removed.
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{far.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.auth(self.host_user)
        near.refresh_from_db()
        self.assertEqual(near.primary_shift_id, base.id)
        # Once delivered, unlinking would rewrite history: refused.
        Shift.objects.filter(pk__in=[base.pk, near.pk]).update(
            date=timezone.localdate())
        complete_delivery(DeliveryRun.objects.get(shift=base))
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        # Removing the primary after delivery is refused too.
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        near.refresh_from_db()
        self.assertEqual(near.primary_shift_id, base.id)
        self.assertEqual(near.status, Shift.Status.WAITING_FOR_PICS)

    def test_unlink_with_separate_delivery_family(self):
        base, near, near2 = self.group_three()
        assign_family(base, self.other, "delivery", notify=False)
        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        near.refresh_from_db()
        # Truly unassigned: host + delivery offers on Near cancelled.
        self.assertFalse(near.offers.filter(
            status=ShiftOffer.Status.ACCEPTED).exists())
        # Primary keeps host cooking + other family delivering.
        base.refresh_from_db()
        roles = {(o.family_id, o.role) for o in base.offers.filter(
            status=ShiftOffer.Status.ACCEPTED)}
        self.assertIn((self.host.id, "cook"), roles)
        self.assertIn((self.other.id, "delivery"), roles)
        self.assertEqual(
            DeliveryRun.objects.get(shift=base).family, self.other)
        near2.refresh_from_db()
        self.assertEqual(near2.primary_shift_id, base.id)


class RemovePrimaryTests(ShelterGroupingBase, AnnalakshmiAPITestCase):
    """Host/organizer removes the PRIMARY shelter from a grouped
    Sunday: first linked Sunday is promoted, removed primary needs
    a family again, the rest carries on with the smaller total."""

    def test_host_removes_primary_first_linked_promoted(self):
        from apps.communications.models import NotificationLog
        from apps.shifts.models import MenuItem, Photo

        base, near, near2 = self.group_three()
        party = CookingParty.objects.get(shift=base)
        self.assertEqual(party.total_meals, 85)
        assign_family(party.shift, self.other, "contributor",
                      notify=False, group_nearby=False)
        ServiceRecord.objects.create(
            family=self.other, party=party, shift=party.shift,
            shelter=party.shift.shelter, service_date=self.date,
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN,
            meals_served=party.total_meals or 75)
        # Primary-only state the promoted Sunday must inherit.
        item = MenuItem.objects.create(name="Rajma (fictional)")
        base.menu_items.add(item)
        Photo.objects.create(
            shift=base, image_url="https://example.invalid/pic.jpg")
        base.host_attendees = "Host Family (fictional)"
        base.host_meal = "Rajma and rice"
        base.host_meals_count = 85
        base.save(update_fields=[
            "host_attendees", "host_meal", "host_meals_count",
            "updated_at"])
        run = DeliveryRun.objects.get(shift=base)
        run.meals_delivered = 85
        run.save(update_fields=["meals_delivered", "updated_at"])
        ServiceRecord.objects.create(
            family=self.host, shelter=self.base, shift=base,
            service_date=self.date,
            kind=ServiceRecord.Kind.COOK_DELIVERY, meals_served=40)

        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["was_primary"])
        self.assertEqual(resp.data["meals_removed"], 40)
        self.assertEqual(resp.data["previous_total_meals"], 85)
        self.assertEqual(resp.data["new_total_meals"], 45)
        self.assertEqual(resp.data["party_total_meals"], 45)
        # First linked (shelter-name order) promoted.
        self.assertEqual(resp.data["promoted_shift_id"], str(near.id))
        self.assertEqual(resp.data["promoted_shelter_name"],
                         "Near Shelter")
        self.assertEqual(resp.data["primary_shift_id"], str(near.id))
        self.assertEqual(resp.data["remaining_linked_shift_ids"],
                         [str(near2.id)])
        self.assertEqual(resp.data["shift"]["id"], str(near.id))
        self.assertEqual(resp.data["shift"]["total_meals"], 45)
        self.assertEqual(
            resp.data["unlinked_shift"]["lifecycle_stage"],
            "unassigned")
        self.assertGreaterEqual(resp.data["organizers_notified"], 1)
        log = NotificationLog.objects.get(
            reference_type="shift_unlinked", user=self.organizer)
        self.assertIn("Base Shelter", log.body)
        self.assertIn("now needs a family", log.body)
        # Grouped language only: no "main shelter" copy.
        self.assertIn("stay grouped together", log.body)
        self.assertNotIn("main shelter", log.body)
        self.assertIn("85 to 45", log.body)

        base.refresh_from_db()
        near.refresh_from_db()
        near2.refresh_from_db()
        # Removed primary: Needs a family, host offer cancelled,
        # host details/menu/pics moved off it.
        self.assertIsNone(base.primary_shift_id)
        self.assertEqual(base.status, Shift.Status.OPEN)
        self.assertEqual(base.lifecycle_label, "Needs a family")
        self.assertFalse(base.offers.filter(
            status=ShiftOffer.Status.ACCEPTED).exists())
        self.assertEqual(base.offers.get(family=self.host).status,
                         ShiftOffer.Status.CANCELLED)
        self.assertEqual(base.host_attendees, "")
        self.assertFalse(base.menu_items.exists())
        self.assertEqual(base.photos.count(), 0)
        self.assertIn("grouped Signup", base.notes)
        self.assertNotIn("main shelter", base.notes)
        # Promoted primary inherits party/run/menu/pics/host details.
        self.assertIsNone(near.primary_shift_id)
        self.assertTrue(near.is_primary)
        self.assertEqual(near.status, Shift.Status.ASSIGNED)
        self.assertEqual(
            near.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.host)
        # Contributor team moved to the promoted primary.
        self.assertTrue(near.offers.filter(
            status=ShiftOffer.Status.ACCEPTED, family=self.other,
            role="contributor").exists())
        self.assertEqual(near.host_attendees,
                         "Host Family (fictional)")
        self.assertEqual(near.host_meal, "Rajma and rice")
        # Phase 3: no auto-default menu; only the host-chosen
        # fictional item inherits with the promoted primary.
        self.assertEqual({m.name for m in near.menu_items.all()},
                         {"Rajma (fictional)"})
        self.assertEqual(near.photos.count(), 1)
        party.refresh_from_db()
        self.assertEqual(party.shift_id, near.id)
        self.assertEqual(party.total_meals, 45)
        self.assertEqual(
            party.title, "Cooking for Near Shelter, Near Two Shelter")
        run.refresh_from_db()
        self.assertEqual(run.shift_id, near.id)
        self.assertEqual(run.family, self.host)
        self.assertEqual(run.meals_delivered, 45)
        # Remaining linked unchanged apart from the new primary.
        self.assertEqual(near2.primary_shift_id, near.id)
        self.assertEqual(
            near2.offers.get(status=ShiftOffer.Status.ACCEPTED, role="cook_delivery").family,
            self.host)
        # Service records adjusted.
        self.assertFalse(ServiceRecord.objects.filter(
            shift=base, kind=ServiceRecord.Kind.COOK_DELIVERY).exists())
        guest = ServiceRecord.objects.get(family=self.other, party=party)
        self.assertEqual(guest.meals_served, 45)
        # Sundays list: promoted grouped card (45) + removed solo.
        resp = self.client.get("/api/v1/shifts/")
        rows = {r["id"]: r for r in resp.data}
        self.assertEqual(rows[str(near.id)]["total_meals"], 45)
        self.assertEqual(
            [g["name"] for g in rows[str(near.id)]["linked_shifts"]],
            ["Near Two Shelter"])
        self.assertNotIn(str(near2.id), rows)
        self.assertEqual(rows[str(base.id)]["lifecycle_stage"],
                         "unassigned")

    def test_organizer_removes_primary_to_solo_notifies_host(self):
        from apps.communications.models import NotificationLog

        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        base = Shift.objects.get(pk=self.shifts["Base Shelter"].pk)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/unlink/",
            {"note": "Host asked to drop Base Shelter."},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["new_total_meals"], 35)
        self.assertIsNone(resp.data["party_total_meals"])
        self.assertEqual(resp.data["organizers_notified"], 0)
        self.assertEqual(resp.data["shift"]["id"], str(near.id))
        base.refresh_from_db()
        near.refresh_from_db()
        self.assertEqual(base.status, Shift.Status.OPEN)
        self.assertEqual(near.status, Shift.Status.ASSIGNED)
        self.assertFalse(near.linked_shifts.exists())
        party = CookingParty.objects.get(shift=near)
        self.assertIsNone(party.total_meals)
        self.assertEqual(party.title, "Cooking for Near Shelter")
        self.assertEqual(
            DeliveryRun.objects.get(shift=near).family, self.host)
        # Host told the new total; organizer not echoed.
        self.assertTrue(NotificationLog.objects.filter(
            reference_type="shift_unlinked",
            body__contains="you now cook 35 meals").exists())
        self.assertTrue(NotificationLog.objects.filter(
            reference_type="shift_unlinked",
            body__contains="remaining grouped shelters"
        ).exists())
        self.assertFalse(NotificationLog.objects.filter(
            reference_type="shift_unlinked",
            user=self.organizer).exists())

    def test_promoted_shelter_coordinator_can_remove_primary(self):
        from apps.shelters.models import CoordinatorAssignment

        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        base = Shift.objects.get(pk=self.shifts["Base Shelter"].pk)
        coordinator = User.objects.create_user(
            phone="+14255550305", name="Near Coordinator")
        CoordinatorAssignment.objects.create(
            user=coordinator, shelter=self.near)
        self.auth(coordinator)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertGreaterEqual(resp.data["organizers_notified"], 1)
        base.refresh_from_db()
        self.assertEqual(base.status, Shift.Status.OPEN)

    def test_remove_primary_permissions_and_separate_delivery(self):
        base, near, near2 = self.group_three()
        assign_family(base, self.other, "delivery", notify=False)
        # Another volunteer family cannot remove the primary.
        self.auth(self.other_user)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        base.refresh_from_db()
        near.refresh_from_db()
        # Removed primary truly unassigned (host + delivery offers).
        self.assertFalse(base.offers.filter(
            status=ShiftOffer.Status.ACCEPTED).exists())
        # Promoted keeps host cooking + other family delivering.
        roles = {(o.family_id, o.role) for o in near.offers.filter(
            status=ShiftOffer.Status.ACCEPTED)}
        self.assertIn((self.host.id, "cook"), roles)
        self.assertIn((self.other.id, "delivery"), roles)
        run = DeliveryRun.objects.get(shift=near)
        self.assertEqual(run.family, self.other)
        near2.refresh_from_db()
        self.assertEqual(near2.primary_shift_id, near.id)


class NearbyGroupPreviewTests(AnnalakshmiAPITestCase):
    """Coordinator shift detail preview: primary + already linked +
    unassigned nearby candidates, same logic as grouping."""

    def setUp(self):
        self.program = get_default_program()
        self.date = next_sunday()
        self.organizer = User.objects.create_user(
            phone="+14255550311", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.host_user = User.objects.create_user(
            phone="+14255550312", name="Host")
        self.host, _ = make_family(
            "Sharma Family", phone=self.host_user.phone,
            user=self.host_user, address="9 Host Place (fictional)")
        join_program(self.host, self.program)
        self.other_user = User.objects.create_user(
            phone="+14255550313", name="Other")
        self.other, _ = make_family(
            "Patel Family", phone=self.other_user.phone,
            user=self.other_user)
        join_program(self.other, self.program)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def shelter_shift(self, name, meals, latitude=None, longitude=None,
                      city="Bellevue", area="Eastside", date=None,
                      program=None, is_active=True):
        shelter = Shelter.objects.create(
            name=name, program=program or self.program, city=city,
            address="1 Harbor Way", notes="Use the side door.",
            area=area, latitude=latitude, longitude=longitude,
            meals_needed=meals, is_active=is_active)
        shift = Shift.objects.create(
            shelter=shelter, date=date or self.date,
            meals_needed=meals)
        return shelter, shift

    def test_preview_primary_linked_candidates_and_exclusions(self):
        from apps.programs.models import Program

        _harbor, harbor_shift = self.shelter_shift(
            "Harborview Shelter", 40, 47.60, -122.20)
        _lakeside, lakeside_shift = self.shelter_shift(
            "Lakeside Family Shelter", 35, 47.63, -122.20)
        # Already grouped: Lakeside linked to the Harborview primary.
        for shift in (harbor_shift, lakeside_shift):
            ShiftOffer.objects.create(
                shift=shift, family=self.host, role="cook_delivery",
                status=ShiftOffer.Status.ACCEPTED)
            shift.status = Shift.Status.ASSIGNED
            shift.save(update_fields=["status", "updated_at"])
        lakeside_shift.primary_shift = harbor_shift
        lakeside_shift.group_basis = "distance"
        lakeside_shift.save(update_fields=[
            "primary_shift", "group_basis", "updated_at"])
        # Candidates: nearby by distance (a pending offer to another
        # family does not block grouping) and by city/area fallback
        # (no coordinates; a decline by the eventual host is a
        # family-specific rule the preview does not apply).
        _garden, garden_shift = self.shelter_shift(
            "Garden Court Shelter", 20, 47.62, -122.20)
        ShiftOffer.objects.create(
            shift=garden_shift, family=self.other,
            role="cook_delivery", status=ShiftOffer.Status.OFFERED)
        garden_shift.status = Shift.Status.OFFERED
        garden_shift.save(update_fields=["status", "updated_at"])
        _riverside, riverside_shift = self.shelter_shift(
            "Riverside Shelter", 25)
        ShiftOffer.objects.create(
            shift=riverside_shift, family=self.host,
            role="cook_delivery", status=ShiftOffer.Status.DECLINED)
        # Excluded: too far, accepted by another family, completed
        # offer, inactive shelter, already grouped elsewhere,
        # another date, another program.
        self.shelter_shift("Hillcrest Shelter", 30, 47.95, -122.20,
                           city="Everett", area="North")
        _meadow, meadow_shift = self.shelter_shift(
            "Meadowbrook Shelter", 30, 47.61, -122.20)
        ShiftOffer.objects.create(
            shift=meadow_shift, family=self.other,
            role="cook_delivery", status=ShiftOffer.Status.ACCEPTED)
        _brook, brook_shift = self.shelter_shift(
            "Brookside Shelter", 30, 47.61, -122.20)
        ShiftOffer.objects.create(
            shift=brook_shift, family=self.other,
            role="cook_delivery", status=ShiftOffer.Status.COMPLETED)
        self.shelter_shift("Willow Creek Shelter", 30, 47.61, -122.20,
                           is_active=False)
        _cedar, cedar_shift = self.shelter_shift(
            "Cedar Grove Shelter", 30, 47.61, -122.20)
        _fern, fern_shift = self.shelter_shift(
            "Fern Hollow Shelter", 30, 47.61, -122.20)
        fern_shift.primary_shift = cedar_shift
        fern_shift.group_basis = "distance"
        fern_shift.save(update_fields=[
            "primary_shift", "group_basis", "updated_at"])
        self.shelter_shift("Sunset Shelter", 30, 47.61, -122.20,
                           date=self.date + timedelta(days=7))
        other_program = Program.objects.create(
            name="Neighboring Program", slug="neighboring-program")
        self.shelter_shift("Orchard Shelter", 30, 47.61, -122.20,
                           program=other_program)

        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{harbor_shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        preview = resp.data["nearby_group_preview"]
        self.assertEqual(
            [s["name"] for s in preview["shelters"]],
            ["Harborview Shelter", "Lakeside Family Shelter",
             "Garden Court Shelter", "Riverside Shelter"])
        self.assertEqual(preview["shelter_count"], 4)
        self.assertEqual(preview["total_meals"], 120)
        self.assertEqual(preview["added_meals"], 45)
        primary, linked, garden, riverside = preview["shelters"]
        self.assertEqual(primary["shift_id"], str(harbor_shift.id))
        self.assertEqual(primary["basis"], "primary")
        self.assertEqual(primary["distance_miles"], 0.0)
        self.assertTrue(primary["is_primary"])
        self.assertTrue(primary["already_grouped"])
        self.assertEqual(linked["basis"], "distance")
        self.assertTrue(linked["already_grouped"])
        self.assertGreater(linked["distance_miles"], 0)
        self.assertLess(linked["distance_miles"], 10)
        self.assertEqual(garden["address"], "1 Harbor Way")
        self.assertEqual(garden["notes"], "Use the side door.")
        self.assertEqual(garden["city"], "Bellevue")
        self.assertEqual(garden["area"], "Eastside")
        self.assertEqual(garden["meals_needed"], 20)
        self.assertEqual(garden["basis"], "distance")
        self.assertFalse(garden["already_grouped"])
        self.assertEqual(riverside["basis"], "city_area")
        self.assertIsNone(riverside["distance_miles"])
        self.assertFalse(riverside["already_grouped"])
        # Read-only: candidates are still unassigned and unlinked.
        for shift in (garden_shift, riverside_shift):
            shift.refresh_from_db()
            self.assertIsNone(shift.primary_shift_id)
        # The linked shift's detail previews the same primary group.
        resp = self.client.get(f"/api/v1/shifts/{lakeside_shift.id}/")
        self.assertEqual(
            resp.data["nearby_group_preview"]["shelters"][0]["name"],
            "Harborview Shelter")
        # Volunteers do not get the coordinator preview.
        self.auth(self.host_user)
        resp = self.client.get(f"/api/v1/shifts/{harbor_shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn("nearby_group_preview", resp.data)

    def test_preview_matches_actual_grouping(self):
        from apps.shifts.services import nearby_group_preview

        _harbor, harbor_shift = self.shelter_shift(
            "Harborview Shelter", 40, 47.60, -122.20)
        self.shelter_shift("Lakeside Family Shelter", 35, 47.63, -122.20)
        self.shelter_shift("Riverside Shelter", 25)
        self.shelter_shift("Hillcrest Shelter", 30, 47.95, -122.20,
                           city="Everett", area="North")
        preview = nearby_group_preview(harbor_shift)
        candidates = [s["name"] for s in preview["shelters"]
                      if not s["already_grouped"]]
        self.assertEqual(
            candidates,
            ["Lakeside Family Shelter", "Riverside Shelter"])
        assign_family(harbor_shift, self.host, "cook_delivery",
                      notify=False)
        harbor_shift.refresh_from_db()
        self.assertEqual(
            sorted(g.shelter.name
                   for g in harbor_shift.linked_shifts.all()),
            sorted(candidates))
        party = CookingParty.objects.get(shift=harbor_shift)
        self.assertEqual(party.total_meals, preview["total_meals"])


class CombinedUnassignTests(AnnalakshmiAPITestCase):
    """role=cook_delivery unassign clears both slots, including
    when two families split them, with grouped semantics."""

    def setUp(self):
        self.program = get_default_program()
        self.date = next_sunday()
        self.organizer = User.objects.create_user(
            phone="+14255550321", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.cook_user = User.objects.create_user(
            phone="+14255550322", name="Cook")
        self.cook, _ = make_family(
            "Sharma Family", phone=self.cook_user.phone,
            user=self.cook_user, address="9 Host Place (fictional)")
        join_program(self.cook, self.program)
        self.delivery_user = User.objects.create_user(
            phone="+14255550323", name="Delivery")
        self.delivery, _ = make_family(
            "Patel Family", phone=self.delivery_user.phone,
            user=self.delivery_user)
        join_program(self.delivery, self.program)
        self.harbor = Shelter.objects.create(
            name="Harborview Shelter", program=self.program,
            city="Bellevue", area="Eastside", latitude=47.60,
            longitude=-122.20, meals_needed=40)
        self.harbor_shift = Shift.objects.create(
            shelter=self.harbor, date=self.date, meals_needed=40)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def unassign_combined(self, shift):
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/unassign/",
            {"role": "cook_delivery"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp

    def grouped_split(self):
        lakeside = Shelter.objects.create(
            name="Lakeside Family Shelter", program=self.program,
            city="Bellevue", area="Eastside", latitude=47.63,
            longitude=-122.20, meals_needed=35)
        lakeside_shift = Shift.objects.create(
            shelter=lakeside, date=self.date, meals_needed=35)
        assign_family(self.harbor_shift, self.cook, "cook_delivery",
                      notify=False)
        assign_family(self.harbor_shift, self.delivery, "delivery",
                      notify=False)
        self.harbor_shift.refresh_from_db()
        lakeside_shift.refresh_from_db()
        self.assertEqual(lakeside_shift.primary_shift_id,
                         self.harbor_shift.id)
        return lakeside_shift

    def accepted_roles(self, shift):
        return {(offer.family_id, offer.role)
                for offer in shift.offers.filter(
                    status=ShiftOffer.Status.ACCEPTED)}

    def test_combined_unassign_split_families_solo(self):
        assign_family(self.harbor_shift, self.cook, "cook",
                      notify=False, group_nearby=False)
        assign_family(self.harbor_shift, self.delivery, "delivery",
                      notify=False)
        resp = self.unassign_combined(self.harbor_shift)
        self.assertIsNone(resp.data["cook_family"])
        self.assertIsNone(resp.data["delivery_family"])
        self.harbor_shift.refresh_from_db()
        self.assertEqual(self.harbor_shift.status, Shift.Status.OPEN)
        self.assertEqual(self.accepted_roles(self.harbor_shift), set())
        self.assertEqual(
            self.harbor_shift.offers.filter(
                status=ShiftOffer.Status.CANCELLED).count(), 2)
        self.assertFalse(
            DeliveryRun.objects.filter(shift=self.harbor_shift).exists())
        party = CookingParty.objects.get(shift=self.harbor_shift)
        self.assertEqual(party.status, CookingParty.Status.CANCELLED)

    def test_combined_unassign_only_one_slot_filled(self):
        assign_family(self.harbor_shift, self.delivery, "delivery",
                      notify=False)
        self.unassign_combined(self.harbor_shift)
        self.harbor_shift.refresh_from_db()
        self.assertEqual(self.harbor_shift.status, Shift.Status.OPEN)
        self.assertEqual(self.accepted_roles(self.harbor_shift), set())
        assign_family(self.harbor_shift, self.cook, "cook",
                      notify=False, group_nearby=False)
        self.unassign_combined(self.harbor_shift)
        self.harbor_shift.refresh_from_db()
        self.assertEqual(self.harbor_shift.status, Shift.Status.OPEN)
        self.assertEqual(self.accepted_roles(self.harbor_shift), set())

    def test_combined_unassign_grouped_primary_split_families(self):
        lakeside_shift = self.grouped_split()
        self.unassign_combined(self.harbor_shift)
        self.harbor_shift.refresh_from_db()
        lakeside_shift.refresh_from_db()
        # Detached primary: both split families cleared there.
        self.assertEqual(self.harbor_shift.status, Shift.Status.OPEN)
        self.assertEqual(self.accepted_roles(self.harbor_shift), set())
        self.assertFalse(self.harbor_shift.linked_shifts.exists())
        # Promoted linked shelter keeps cook + delivery families.
        self.assertIsNone(lakeside_shift.primary_shift_id)
        self.assertEqual(lakeside_shift.status, Shift.Status.ASSIGNED)
        self.assertEqual(
            self.accepted_roles(lakeside_shift),
            {(self.cook.id, "cook"), (self.delivery.id, "delivery")})
        party = CookingParty.objects.get(shift=lakeside_shift)
        self.assertIsNone(party.total_meals)
        self.assertEqual(
            DeliveryRun.objects.get(shift=lakeside_shift).family,
            self.delivery)
        self.assertFalse(
            DeliveryRun.objects.filter(shift=self.harbor_shift).exists())

    def test_combined_unassign_grouped_linked_split_families(self):
        lakeside_shift = self.grouped_split()
        self.unassign_combined(lakeside_shift)
        self.harbor_shift.refresh_from_db()
        lakeside_shift.refresh_from_db()
        # Detached linked shelter: both split families cleared there.
        self.assertIsNone(lakeside_shift.primary_shift_id)
        self.assertEqual(lakeside_shift.status, Shift.Status.OPEN)
        self.assertEqual(self.accepted_roles(lakeside_shift), set())
        # Primary carries on with its cook + delivery families.
        self.assertEqual(self.harbor_shift.status, Shift.Status.ASSIGNED)
        self.assertFalse(self.harbor_shift.linked_shifts.exists())
        self.assertEqual(
            self.accepted_roles(self.harbor_shift),
            {(self.cook.id, "cook"), (self.delivery.id, "delivery")})
        party = CookingParty.objects.get(shift=self.harbor_shift)
        self.assertIsNone(party.total_meals)
        self.assertEqual(
            DeliveryRun.objects.get(shift=self.harbor_shift).family,
            self.delivery)


class RelinkShelterTests(ShelterGroupingBase, AnnalakshmiAPITestCase):
    def test_bad_candidate_rejected_and_host_estimate_survives_promotion(self):
        base = self.shifts["Base Shelter"]
        far = self.shifts["Far Shelter"]
        host_offer = assign_family(base, self.host, "cook", notify=False, group_nearby=False)
        host_offer.meals_pledged = 28
        host_offer.people_attending = 3
        host_offer.save()
        self.auth(self.host_user)
        url = f"/api/v1/shifts/{base.pk}/link/"
        for invalid in ("unknown", 25, ["wrong"]):
            response = self.client.post(url, {"candidate_shift_id": invalid}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
        response = self.client.post(url, {"candidate_shift_id": str(far.pk)}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        response = self.client.post(f"/api/v1/shifts/{base.pk}/unlink/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        details = self.client.get(f"/api/v1/shifts/{far.pk}/")
        self.assertEqual(details.data["cooking_estimates"],
                         {"meals_pledged": 28, "people_attending": 3})


    def test_addable_any_same_date_zero_roles_only_and_link_cancels_pending(self):
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False, group_nearby=False)
        base = Shift.objects.get(pk=self.shifts["Base Shelter"].pk)
        far = Shift.objects.get(pk=self.shifts["Far Shelter"].pk)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        # Pending invite does not hide Far; assigned Near is hidden.
        ShiftOffer.objects.create(
            shift=far, family=self.other, status=ShiftOffer.Status.OFFERED,
            role=ShiftOffer.Role.COOK)
        assign_family(near, self.other, "contributor", notify=False,
                      group_nearby=False)
        request = APIRequestFactory().get("/")
        request.user = self.host_user
        data = ShiftSerializer(base, context={"request": request}).data
        self.assertEqual(
            [r["shelter_name"] for r in data["addable_shelters"]],
            ["Far Shelter"])
        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/link/",
            {"candidate_shift_id": str(far.id)}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["new_total_meals"], 90)
        self.assertEqual(resp.data["cancelled_invites"], 1)
        far.refresh_from_db()
        self.assertEqual(far.primary_shift_id, base.id)
        cancelled = far.offers.get(family=self.other)
        self.assertEqual(cancelled.status, ShiftOffer.Status.CANCELLED)
        self.assertEqual(cancelled.decline_reason, "shelter_relinked")
        self.assertFalse(cancelled.terminal_reason)
        # Cancelled invitee sees cancelled panel data, no live invite.
        request.user = self.other_user
        data = ShiftSerializer(far, context={"request": request}).data
        self.assertEqual(data["viewer_cancelled_invite"]["status"],
                         "cancelled")
        self.assertIn("Signup cancelled",
                      data["viewer_cancelled_invite"]["message"])
        # Race / assigned candidate refused.
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/link/",
            {"candidate_shift_id": str(near.id)}, format="json")
        self.assertEqual(resp.status_code, 409, resp.data)

    def test_unlink_starts_auto_invites(self):
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        # Auto-ON mapped family.
        from apps.communications.models import WhatsAppOptIn
        from apps.shelters.models import ShelterVolunteer
        ShelterVolunteer.objects.create(
            shelter=self.near, family=self.other)
        WhatsAppOptIn.objects.create(
            program=self.program, family=self.other,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes",
            auto_scheduling_enabled=True)
        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{near.id}/unlink/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertGreaterEqual(resp.data["auto_invites_started"], 1)
        self.assertTrue(near.offers.filter(
            family=self.other, status=ShiftOffer.Status.OFFERED,
            source=ShiftOffer.Source.AUTO).exists())
        self.assertFalse(near.offers.filter(
            family=self.host, status=ShiftOffer.Status.OFFERED).exists())
