"""Nearby-shelter mapping (no main shelter): direct 10-mile
radius, sticky per-shelter leaves, new-shelter auto-attach,
backfill, auto offers across mapped shelters, ZIP fallback
neighbors, missing-coordinates flag. Fictional 555 numbers only.
"""
import importlib

from django.apps import apps as django_apps
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.models import WhatsAppOptIn
from apps.programs.models import Program, ProgramSupervisor
from apps.shelters.closest import serve_shelter_ids
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shelters.nearby import (
    attach_families_to_shelter,
    backfill_nearby_mappings,
    map_family_to_nearby,
    mapped_shelters,
    nearby_shelters,
)
from apps.shifts.models import Shift, ShiftOffer
from apps.shifts.services import next_sundays

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class NearbyBase(AnnalakshmiAPITestCase):
    # Latitudes: A-B and B-C are ~9 miles, A-C is ~18 miles, so
    # direct-radius vs transitive chaining is distinguishable.
    def setUp(self):
        self.today = timezone.localdate()
        self.sundays = next_sundays(self.today, 6)
        self.program = Program.objects.create(
            name="Nearby Program", slug="nearby-program",
            brand_name="Annalakshmi")
        self.a = Shelter.objects.create(
            program=self.program, name="Alpha Shelter",
            address="1 Alpha Way", latitude=47.00, longitude=-122.00)
        self.b = Shelter.objects.create(
            program=self.program, name="Beta Shelter",
            address="2 Beta Way", latitude=47.13, longitude=-122.00)
        self.c = Shelter.objects.create(
            program=self.program, name="Gamma Shelter",
            address="3 Gamma Way", latitude=47.26, longitude=-122.00)
        self.organizer = make_user("+14255550601", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.family_user = make_user("+14255550602", "Nearby Parent")
        self.family, _ = make_family(
            "Nearby Family", phone="+14255550602",
            user=self.family_user)
        join_program(self.family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=self.family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes")

    def mapped_ids(self, family=None):
        return {s.id for s in mapped_shelters(
            self.program, family or self.family)}


class DirectRadiusTests(NearbyBase):
    def test_pick_maps_direct_neighbors_not_transitive(self):
        result = map_family_to_nearby(self.family, self.a)
        self.assertEqual(self.mapped_ids(), {self.a.id, self.b.id})
        self.assertEqual(
            [s.name for s in result["added_shelters"]], ["Beta Shelter"])
        # Picking B reaches both A and C directly.
        other, _ = make_family("Other Family", phone="+14255550603")
        join_program(other, self.program)
        map_family_to_nearby(other, self.b)
        self.assertEqual(self.mapped_ids(other),
                         {self.a.id, self.b.id, self.c.id})

    def test_inactive_neighbor_not_mapped(self):
        self.b.is_active = False
        self.b.save(update_fields=["is_active"])
        map_family_to_nearby(self.family, self.a)
        self.assertEqual(self.mapped_ids(), {self.a.id})

    def test_missing_coordinates_maps_only_picked_and_flags(self):
        no_coords = Shelter.objects.create(
            program=self.program, name="No Coords Shelter",
            address="4 Nowhere Way", city="Alpha")
        # Same city does not substitute for coordinates.
        self.a.city = "Alpha"
        self.a.save(update_fields=["city"])
        result = map_family_to_nearby(self.family, no_coords)
        self.assertTrue(result["coordinates_missing"])
        self.assertEqual(self.mapped_ids(), {no_coords.id})
        self.assertEqual(nearby_shelters(no_coords), [no_coords])
        # Organizer flag on the shelter payload.
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/shelters/?program={self.program.slug}")
        rows = {r["name"]: r for r in resp.data}
        self.assertTrue(rows["No Coords Shelter"]["coordinates_missing"])
        self.assertFalse(rows["Alpha Shelter"]["coordinates_missing"])


class StickyLeaveTests(NearbyBase):
    def test_sticky_leave_and_ineligible_survive_pick(self):
        ShelterVolunteer.objects.create(
            shelter=self.b, family=self.family, is_active=False)
        map_family_to_nearby(self.family, self.a)
        self.assertEqual(self.mapped_ids(), {self.a.id})
        row = ShelterVolunteer.objects.get(
            shelter=self.b, family=self.family)
        self.assertFalse(row.is_active)

        other, _ = make_family("Other Family", phone="+14255550603")
        join_program(other, self.program)
        ShelterVolunteer.objects.create(
            shelter=self.b, family=other, is_active=True,
            eligible=False)
        map_family_to_nearby(other, self.a)
        self.assertEqual(self.mapped_ids(other), {self.a.id})
        row = ShelterVolunteer.objects.get(shelter=self.b, family=other)
        self.assertFalse(row.eligible)

    def test_explicit_rejoin_of_left_shelter_reactivates_only_it(self):
        ShelterVolunteer.objects.create(
            shelter=self.b, family=self.family, is_active=False)
        map_family_to_nearby(self.family, self.b)
        self.assertEqual(self.mapped_ids(),
                         {self.a.id, self.b.id, self.c.id})


class NewShelterAttachTests(NearbyBase):
    def test_create_shelter_attaches_nearby_families_with_count(self):
        map_family_to_nearby(self.family, self.a)  # serves A + B
        far, _ = make_family("Far Family", phone="+14255550603")
        join_program(far, self.program)
        ShelterVolunteer.objects.create(shelter=self.c, family=far)
        auth(self.client, self.organizer)
        resp = self.client.post("/api/v1/shelters/", {
            "name": "Delta Shelter", "address": "5 Delta Way",
            "program_slug": self.program.slug,
            "latitude": 47.05, "longitude": -122.00}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        # Near A/B (family), far from C (far family not added).
        self.assertEqual(resp.data["nearby_families_added"], 1)
        self.assertEqual(resp.data["nearby_families_added_names"],
                         ["Nearby Family"])
        self.assertFalse(resp.data["coordinates_missing"])
        delta = Shelter.objects.get(name="Delta Shelter")
        self.assertIn(delta.id, self.mapped_ids())
        self.assertNotIn(delta.id, self.mapped_ids(far))
        row = ShelterVolunteer.objects.get(
            shelter=delta, family=self.family)
        self.assertEqual(row.source, ShelterVolunteer.Source.NEARBY)

    def test_create_without_coordinates_attaches_nobody_and_flags(self):
        map_family_to_nearby(self.family, self.a)
        auth(self.client, self.organizer)
        resp = self.client.post("/api/v1/shelters/", {
            "name": "Delta Shelter", "address": "5 Delta Way",
            "program_slug": self.program.slug}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["nearby_families_added"], 0)
        self.assertTrue(resp.data["coordinates_missing"])

    def test_coordinate_edit_and_reopen_rerun_attach_sticky(self):
        map_family_to_nearby(self.family, self.a)
        delta = Shelter.objects.create(
            program=self.program, name="Delta Shelter",
            address="5 Delta Way")  # no coordinates yet
        auth(self.client, self.organizer)
        resp = self.client.patch(
            f"/api/v1/shelters/{delta.id}/",
            {"latitude": 47.05, "longitude": -122.00}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["nearby_families_added"], 1)
        self.assertIn(delta.id, self.mapped_ids())
        # Family leaves Delta; closing and reopening must not
        # resurrect the sticky leave.
        ShelterVolunteer.objects.filter(
            shelter=delta, family=self.family).update(is_active=False)
        resp = self.client.patch(
            f"/api/v1/shelters/{delta.id}/",
            {"is_active": False}, format="json")
        self.assertEqual(resp.data["nearby_families_added"], 0)
        resp = self.client.patch(
            f"/api/v1/shelters/{delta.id}/",
            {"is_active": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["nearby_families_added"], 0)
        self.assertNotIn(delta.id, self.mapped_ids())

    def test_attach_respects_ineligible_row(self):
        delta = Shelter.objects.create(
            program=self.program, name="Delta Shelter",
            address="5 Delta Way", latitude=47.05, longitude=-122.00)
        ShelterVolunteer.objects.create(
            shelter=self.a, family=self.family)
        ShelterVolunteer.objects.create(
            shelter=delta, family=self.family, is_active=True,
            eligible=False)
        added = attach_families_to_shelter(delta)
        self.assertEqual(added, [])
        row = ShelterVolunteer.objects.get(
            shelter=delta, family=self.family)
        self.assertFalse(row.eligible)


class BackfillTests(NearbyBase):
    def _seed_legacy(self):
        # Active mapping at A only + retired main-shelter storage.
        ShelterVolunteer.objects.create(
            shelter=self.a, family=self.family, preferred=True)
        self.family.preferred_shelter = self.a
        self.family.save(update_fields=["preferred_shelter"])
        # Sticky leave at B for another family mapped at A.
        sticky, _ = make_family("Sticky Family", phone="+14255550603")
        join_program(sticky, self.program)
        ShelterVolunteer.objects.create(shelter=self.a, family=sticky)
        ShelterVolunteer.objects.create(
            shelter=self.b, family=sticky, is_active=False)
        # Legacy preferred shelter with no mapping row at all.
        legacy, _ = make_family("Legacy Family", phone="+14255550604")
        join_program(legacy, self.program)
        legacy.preferred_shelter = self.c
        legacy.save(update_fields=["preferred_shelter"])
        # Preferred shelter whose row was left: sticky, no anchor.
        left, _ = make_family("Left Family", phone="+14255550605")
        join_program(left, self.program)
        ShelterVolunteer.objects.create(
            shelter=self.a, family=left, is_active=False,
            preferred=True)
        left.preferred_shelter = self.a
        left.save(update_fields=["preferred_shelter"])
        return sticky, legacy, left

    def _assert_backfilled(self, sticky, legacy, left):
        # A expands to direct neighbor B only, never transitive C.
        self.assertEqual(self.mapped_ids(), {self.a.id, self.b.id})
        self.assertEqual(self.mapped_ids(sticky), {self.a.id})
        # Legacy main shelter kept as a mapping plus neighbors.
        self.assertEqual(self.mapped_ids(legacy),
                         {self.b.id, self.c.id})
        # Sticky leave not resurrected.
        self.assertEqual(self.mapped_ids(left), set())
        # Retired storage cleared everywhere.
        self.assertFalse(ShelterVolunteer.objects.filter(
            preferred=True).exists())
        for fam in (self.family, sticky, legacy, left):
            fam.refresh_from_db()
            self.assertIsNone(fam.preferred_shelter)

    def test_backfill_helper(self):
        sticky, legacy, left = self._seed_legacy()
        counts = backfill_nearby_mappings()
        self.assertGreaterEqual(counts["mappings_created"], 2)
        self._assert_backfilled(sticky, legacy, left)
        # Idempotent: a second run creates nothing.
        counts = backfill_nearby_mappings()
        self.assertEqual(counts["mappings_created"], 0)

    def test_backfill_migration_function(self):
        sticky, legacy, left = self._seed_legacy()
        migration = importlib.import_module(
            "apps.shelters.migrations.0005_nearby_shelter_mapping")
        migration.backfill_nearby_mappings(django_apps, None)
        self._assert_backfilled(sticky, legacy, left)


class AutoOfferAcrossMappedTests(NearbyBase):
    def test_earliest_open_signup_across_mapped_shelters_offered(self):
        # Picked A has a later Signup; neighbor B has an earlier
        # one; unmapped C has the earliest of all and must not win.
        Shift.objects.create(shelter=self.c, date=self.sundays[0])
        earlier = Shift.objects.create(
            shelter=self.b, date=self.sundays[1])
        Shift.objects.create(shelter=self.a, date=self.sundays[2])
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/me/auto-scheduling/",
            {"enabled": True, "nearby_shelter_id": str(self.a.id)},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["offer_created"])
        self.assertEqual(resp.data["offered_sunday"]["shift_id"],
                         str(earlier.id))
        self.assertEqual(resp.data["offered_sunday"]["shelter_name"],
                         "Beta Shelter")

    def test_deprecated_main_shelter_id_alias_accepted(self):
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/me/auto-scheduling/",
            {"enabled": True, "main_shelter_id": str(self.a.id)},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.a.id), str(self.b.id)})
        self.assertIsNone(resp.data["main_shelter_id"])

    def test_no_mapped_shelter_offer_reason(self):
        from apps.shifts.services import offer_next_open_sunday_to_family

        WhatsAppOptIn.objects.filter(
            program=self.program, family=self.family).update(
                auto_scheduling_enabled=True)
        result = offer_next_open_sunday_to_family(
            self.program, self.family)
        self.assertEqual(result["reason"], "no_mapped_shelter")
        self.assertFalse(ShiftOffer.objects.exists())


class ZipFallbackTests(NearbyBase):
    def test_zip_fallback_closest_plus_neighbors(self):
        # ZIP 98004 centroid is Bellevue; place A there, B within
        # 10 miles, C beyond B (direct radius from A only).
        self.a.latitude, self.a.longitude = 47.610, -122.201
        self.a.save(update_fields=["latitude", "longitude"])
        self.b.latitude, self.b.longitude = 47.740, -122.201
        self.b.save(update_fields=["latitude", "longitude"])
        self.c.latitude, self.c.longitude = 47.870, -122.201
        self.c.save(update_fields=["latitude", "longitude"])
        self.family.home_zip = "98004"
        self.family.save(update_fields=["home_zip"])
        self.assertEqual(serve_shelter_ids(self.program, self.family),
                         {self.a.id, self.b.id})

    def test_zip_fallback_respects_sticky_leave(self):
        self.a.latitude, self.a.longitude = 47.610, -122.201
        self.a.save(update_fields=["latitude", "longitude"])
        self.b.latitude, self.b.longitude = 47.740, -122.201
        self.b.save(update_fields=["latitude", "longitude"])
        self.family.home_zip = "98004"
        self.family.save(update_fields=["home_zip"])
        ShelterVolunteer.objects.create(
            shelter=self.b, family=self.family, is_active=False)
        self.assertEqual(serve_shelter_ids(self.program, self.family),
                         {self.a.id})

    def test_picks_win_over_zip(self):
        self.family.home_zip = "98004"
        self.family.save(update_fields=["home_zip"])
        ShelterVolunteer.objects.create(
            shelter=self.c, family=self.family)
        self.assertEqual(serve_shelter_ids(self.program, self.family),
                         {self.c.id})


class OrganizerPickAndSearchTests(NearbyBase):
    def test_coordinator_map_expands_unless_ineligible(self):
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/shelters/{self.a.id}/volunteers/",
            {"family_id": str(self.family.id)}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["added_shelter_names"],
                         ["Beta Shelter"])
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.a.id), str(self.b.id)})
        other, _ = make_family("Other Family", phone="+14255550603")
        join_program(other, self.program)
        resp = self.client.post(
            f"/api/v1/shelters/{self.a.id}/volunteers/",
            {"family_id": str(other.id), "eligible": False},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["added_shelter_names"], [])
        self.assertEqual(self.mapped_ids(other), set())

    def test_volunteer_search_by_mapped_shelter_name(self):
        map_family_to_nearby(self.family, self.a)
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/?q=Beta")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual([r["family_name"] for r in resp.data],
                         ["Nearby Family"])
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/?q=Gamma")
        self.assertEqual(resp.data, [])


class AttachMembershipAndMemberPatchTests(NearbyBase):
    def test_attach_skips_removed_membership_family(self):
        from apps.programs.models import ProgramMembership

        ShelterVolunteer.objects.create(
            shelter=self.a, family=self.family)
        ProgramMembership.objects.filter(
            program=self.program, family=self.family).update(
                status=ProgramMembership.Status.REMOVED)
        delta = Shelter.objects.create(
            program=self.program, name="Delta Shelter",
            address="5 Delta Way", latitude=47.05, longitude=-122.00)
        self.assertEqual(attach_families_to_shelter(delta), [])

    def test_organizer_member_patch_nearby_pick(self):
        auth(self.client, self.organizer)
        resp = self.client.patch(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.family.id}/",
            {"nearby_shelter_id": str(self.a.id)}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.a.id), str(self.b.id)})
        self.assertIsNone(resp.data["preferred_shelter_id"])
        self.assertIsNone(resp.data["main_shelter_id"])
        resp = self.client.patch(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.family.id}/",
            {"nearby_shelter_id": "not-a-shelter"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "invalid_nearby_shelter")
