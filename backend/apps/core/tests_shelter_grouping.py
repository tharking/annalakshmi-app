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
    JoinRequest,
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
    respond_to_join_request,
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
        self.assertEqual(data["group"]["party_id"], str(party.id))
        self.assertEqual(data["party_id"], str(party.id))
        self.assertIsNone(
            data["group"]["delivery_pickup"]["address"])
        request = APIRequestFactory().get("/")
        request.user = self.host_user
        host_data = ShiftSerializer(
            near, context={"request": request}).data
        self.assertEqual(
            host_data["group"]["delivery_pickup"]["address"],
            "9 Host Place (fictional)")

    def test_guest_join_counts_service_for_group(self):
        assign_family(self.shifts["Base Shelter"], self.host,
                      "cook_delivery", notify=False)
        party = CookingParty.objects.get(
            shift=self.shifts["Base Shelter"])
        join = JoinRequest.objects.create(
            party=party, family=self.other, guest_count=2)
        respond_to_join_request(join, accept=True)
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
            near.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
            self.host)

    def test_application_approve_groups_by_default(self):
        application = ShiftApplication.objects.create(
            shift=self.shifts["Base Shelter"], family=self.host,
            role="cook_delivery")
        self.auth(self.organizer)
        resp = self.client.post(
            f"/api/v1/applications/{application.id}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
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
            near.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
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
            near.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
            self.other)
        self.assertEqual(
            base.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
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
            executor.migrate(
                [("shifts", "0011_primary_shift_grouping")])
        finally:
            executor.loader.build_graph()
            executor.migrate(
                [("shifts", "0011_primary_shift_grouping")])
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
        join = JoinRequest.objects.create(
            party=party, family=self.other, guest_count=2)
        respond_to_join_request(join, accept=True)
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
            base.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
            self.host)
        self.assertEqual(near2.primary_shift_id, base.id)
        self.assertEqual(
            near2.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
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
        join = JoinRequest.objects.create(
            party=party, family=self.other, guest_count=2)
        respond_to_join_request(join, accept=True)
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
        self.assertIn("Near Shelter is now the main shelter", log.body)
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
        self.assertIn("main shelter", base.notes)
        # Promoted primary inherits party/run/menu/pics/host details.
        self.assertIsNone(near.primary_shift_id)
        self.assertTrue(near.is_primary)
        self.assertEqual(near.status, Shift.Status.ASSIGNED)
        self.assertEqual(
            near.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
            self.host)
        self.assertEqual(near.host_attendees,
                         "Host Family (fictional)")
        self.assertEqual(near.host_meal, "Rajma and rice")
        self.assertEqual([m.name for m in near.menu_items.all()],
                         ["Rajma (fictional)"])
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
            near2.offers.get(status=ShiftOffer.Status.ACCEPTED).family,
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
        # Host told the new total + main shelter; organizer not echoed.
        self.assertTrue(NotificationLog.objects.filter(
            reference_type="shift_unlinked",
            body__contains="you now cook 35 meals").exists())
        self.assertTrue(NotificationLog.objects.filter(
            reference_type="shift_unlinked",
            body__contains="Near Shelter is now the main shelter"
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
