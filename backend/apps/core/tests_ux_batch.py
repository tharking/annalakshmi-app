"""UX batch: assign-time fairness, host-submit prefill,
Ready/Waiting queue, volunteer counts own/hidden.
Fictional data only."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import CoordinatorAssignment, Shelter, ShelterVolunteer
from apps.shifts.models import (
    JoinRequest,
    MenuItem,
    ServiceRecord,
    Shift,
    ShiftApplication,
)
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class UxBatchBase(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Bellevue Shelter", program=self.program,
            city="Bellevue", area="Bellevue", meals_needed=40)
        self.other_shelter = Shelter.objects.create(
            name="Auburn Shelter", program=self.program,
            city="Auburn", area="Auburn", meals_needed=25)
        self.organizer = User.objects.create_user(
            phone="+14255550301", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.host_user = User.objects.create_user(
            phone="+14255550302", name="Host")
        self.host, _ = make_family(
            "Host Family", phone=self.host_user.phone,
            user=self.host_user)
        self.host.preferred_shelter = self.shelter
        self.host.save(update_fields=["preferred_shelter"])
        join_program(self.host, self.program)
        self.fresh_user = User.objects.create_user(
            phone="+14255550303", name="Fresh")
        self.fresh, _ = make_family(
            "Fresh Family", phone=self.fresh_user.phone,
            user=self.fresh_user)
        join_program(self.fresh, self.program)
        # Host served twice in 12m (last 30d ago) + once long ago;
        # fresh never served. One unverified record must not count.
        for days, verified in [(30, True), (200, True), (800, True),
                               (5, False)]:
            ServiceRecord.objects.create(
                family=self.host, shelter=self.shelter,
                service_date=self.today - timedelta(days=days),
                verified=verified)


class FairnessAtAssignTests(UxBatchBase):
    def test_members_pool_fairness_with_shelter_context(self):
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"?shelter={self.shelter.id}")
        self.assertEqual(resp.status_code, 200, resp.data)
        rows = {r["family_name"]: r for r in resp.data}
        host = rows["Host Family"]["fairness"]
        self.assertEqual(host["services_last_12m"], 2)
        self.assertEqual(host["services_12m"], 2)
        self.assertEqual(host["last_served"],
                         (self.today - timedelta(days=30)).isoformat())
        self.assertEqual(host["days_since_last_served"], 30)
        self.assertFalse(host["never_served"])
        self.assertNotIn("distance", host)
        self.assertTrue(host["prefers_this_shelter"])
        fresh = rows["Fresh Family"]["fairness"]
        self.assertEqual(fresh["services_last_12m"], 0)
        self.assertIsNone(fresh["last_served"])
        self.assertTrue(fresh["never_served"])
        self.assertNotIn("distance", fresh)
        self.assertFalse(fresh["prefers_this_shelter"])

    def test_members_pool_without_shelter_and_bad_shelter(self):
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("distance", resp.data[0]["fairness"])
        self.assertFalse(resp.data[0]["fairness"]["prefers_this_shelter"])
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/?shelter=nope")
        self.assertEqual(resp.status_code, 400)

    def test_application_and_shelter_volunteer_fairness(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7))
        ShiftApplication.objects.create(shift=shift, family=self.fresh)
        ShelterVolunteer.objects.create(
            shelter=self.shelter, family=self.host, preferred=True)
        auth(self.client, self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/applications/")
        self.assertEqual(resp.status_code, 200, resp.data)
        fairness = resp.data[0]["fairness"]
        self.assertTrue(fairness["never_served"])
        self.assertNotIn("distance", fairness)
        self.assertFalse(fairness["prefers_this_shelter"])
        resp = self.client.get(
            f"/api/v1/shelters/{self.shelter.id}/volunteers/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data[0]["fairness"]["services_last_12m"], 2)
        self.assertNotIn("distance", resp.data[0]["fairness"])
        self.assertTrue(resp.data[0]["fairness"]["prefers_this_shelter"])
        self.assertNotIn("family_area", resp.data[0])


class HostSubmitPrefillTests(UxBatchBase):
    def _waiting_shift(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=3),
            meals_needed=40)
        menu = MenuItem.objects.create(
            program=self.program, name="Rajma and rice")
        shift.menu_items.add(menu)
        assign_family(shift, self.host, "cook_delivery", notify=False)
        shift.refresh_from_db()
        party = shift.parties.first()
        self.assertIsNotNone(party)
        JoinRequest.objects.create(
            party=party, family=self.fresh, guest_count=2,
            status=JoinRequest.Status.ACCEPTED)
        return shift

    def test_prefill_from_party_and_menu(self):
        shift = self._waiting_shift()
        auth(self.client, self.host_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/host-submit/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["can_submit"])
        self.assertEqual(resp.data["attendees"],
                         "Host Family, Fresh Family")
        self.assertEqual(resp.data["sources"]["attendees"], "party")
        self.assertEqual(resp.data["meal"], "Rajma and rice")
        self.assertEqual(resp.data["sources"]["meal"], "menu")
        self.assertEqual(resp.data["meals_count"], 40)
        self.assertEqual(resp.data["sources"]["meals_count"],
                         "meals_needed")
        self.assertEqual(resp.data["prefill"]["meal"], "Rajma and rice")
        # Prefill saves nothing.
        shift.refresh_from_db()
        self.assertEqual(shift.host_attendees, "")

    def test_prefill_submitted_values_win_and_permission(self):
        shift = self._waiting_shift()
        shift.host_attendees = "Host and Partner"
        shift.host_meal = "Dal"
        shift.host_meals_count = 33
        shift.save()
        auth(self.client, self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/host-submit/")
        self.assertEqual(resp.data["attendees"], "Host and Partner")
        self.assertEqual(resp.data["meal"], "Dal")
        self.assertEqual(resp.data["meals_count"], 33)
        self.assertEqual(resp.data["sources"]["meal"], "submitted")
        # A non-host volunteer cannot read the prefill.
        auth(self.client, self.fresh_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/host-submit/")
        self.assertEqual(resp.status_code, 403)


class ReadyWaitingQueueTests(UxBatchBase):
    def setUp(self):
        super().setUp()
        # Old waiting (outside the default 7-day window), derived
        # waiting (past confirmed), ready, and a future confirmed
        # that must not appear.
        self.old_waiting = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=60),
            status=Shift.Status.WAITING_FOR_PICS)
        self.derived = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=2))
        assign_family(self.derived, self.host, "cook_delivery",
                      notify=False)
        self.ready = Shift.objects.create(
            shelter=self.other_shelter, date=self.today - timedelta(days=9),
            status=Shift.Status.READY_FOR_POST,
            host_attendees="Host Family", host_meal="Dal",
            host_meals_count=25)
        self.future = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7))
        assign_family(self.future, self.host, "cook_delivery",
                      notify=False)

    def test_queue_endpoint_counts_order_and_scope(self):
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/shifts/queue/?program={self.program.slug}")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["counts"],
                         {"ready_for_post": 1, "waiting_for_pics": 2,
                          "total": 3})
        stages = [i["queue_stage"] for i in resp.data["items"]]
        self.assertEqual(stages, ["ready_for_post", "waiting_for_pics",
                                  "waiting_for_pics"])
        # Oldest waiting first within its stage.
        waiting_dates = [i["date"] for i in resp.data["items"]
                         if i["queue_stage"] == "waiting_for_pics"]
        self.assertEqual(waiting_dates, sorted(waiting_dates))
        self.assertIn("checklist", resp.data["items"][0])
        # Queue items carry everything the mobile queue renders, so
        # it does not need home-summary's windowed lifecycle items.
        ready_item = resp.data["items"][0]
        for field in ("family_name", "needs_family_name",
                      "last_nudged_at", "caption", "photos",
                      "photo_count", "missing"):
            self.assertIn(field, ready_item)
        # Stage filter narrows items, not counts.
        resp = self.client.get("/api/v1/shifts/queue/?queue=waiting")
        self.assertEqual(len(resp.data["items"]), 2)
        self.assertEqual(resp.data["counts"]["total"], 3)
        resp = self.client.get("/api/v1/shifts/queue/?stage=confirmed")
        self.assertEqual(resp.status_code, 400)

    def test_queue_volunteer_sees_only_own_host_sundays(self):
        auth(self.client, self.host_user)
        resp = self.client.get("/api/v1/shifts/queue/")
        self.assertEqual(resp.status_code, 200, resp.data)
        ids = {i["id"] for i in resp.data["items"]}
        self.assertEqual(ids, {str(self.derived.id)})

    def test_unified_stage_filter_on_shift_list(self):
        auth(self.client, self.organizer)
        resp = self.client.get(
            "/api/v1/shifts/?stage=ready_for_post,waiting_for_pics")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            [r["lifecycle_stage"] for r in resp.data],
            ["ready_for_post", "waiting_for_pics", "waiting_for_pics"])
        resp = self.client.get("/api/v1/shifts/?queue=ready_waiting")
        self.assertEqual(len(resp.data), 3)
        resp = self.client.get("/api/v1/shifts/?stage=bogus")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.get("/api/v1/shifts/?queue=bogus")
        self.assertEqual(resp.status_code, 400)


class VolunteerCountsOwnHiddenTests(UxBatchBase):
    def setUp(self):
        super().setUp()
        ShelterVolunteer.objects.create(
            shelter=self.shelter, family=self.host)
        ShelterVolunteer.objects.create(
            shelter=self.shelter, family=self.fresh, eligible=False)
        ShelterVolunteer.objects.create(
            shelter=self.other_shelter, family=self.fresh)
        self.coord_user = User.objects.create_user(
            phone="+14255550304", name="Coordinator")
        CoordinatorAssignment.objects.create(
            user=self.coord_user, shelter=self.shelter)

    def _shelters_by_name(self):
        resp = self.client.get(
            f"/api/v1/shelters/?program={self.program.slug}")
        self.assertEqual(resp.status_code, 200, resp.data)
        return {r["name"]: r for r in resp.data}

    def test_own_shelter_count_visible_others_hidden(self):
        # Coordinator of Bellevue: own count (eligible only = 1),
        # Auburn hidden.
        auth(self.client, self.coord_user)
        rows = self._shelters_by_name()
        self.assertEqual(rows["Bellevue Shelter"]["volunteer_count"], 1)
        self.assertTrue(rows["Bellevue Shelter"]["volunteer_count_visible"])
        self.assertIsNone(rows["Auburn Shelter"]["volunteer_count"])
        self.assertFalse(rows["Auburn Shelter"]["volunteer_count_visible"])
        # Volunteer mapped to Bellevue sees its count, not Auburn's.
        auth(self.client, self.host_user)
        rows = self._shelters_by_name()
        self.assertEqual(rows["Bellevue Shelter"]["volunteer_count"], 1)
        self.assertIsNone(rows["Auburn Shelter"]["volunteer_count"])
        # Supervisor sees both.
        auth(self.client, self.organizer)
        rows = self._shelters_by_name()
        self.assertEqual(rows["Auburn Shelter"]["volunteer_count"], 1)
        # Anonymous signup list: all hidden.
        self.client.credentials()
        rows = self._shelters_by_name()
        self.assertIsNone(rows["Bellevue Shelter"]["volunteer_count"])
        self.assertFalse(rows["Bellevue Shelter"]["volunteer_count_visible"])

    def test_my_mappings_count_own_only(self):
        auth(self.client, self.host_user)
        resp = self.client.get("/api/v1/me/shelter-mappings/")
        self.assertEqual(resp.status_code, 200, resp.data)
        row = resp.data[0]
        self.assertEqual(row["volunteer_count"], 1)
        self.assertTrue(row["volunteer_count_visible"])

    def test_program_volunteer_count_own_hidden(self):
        # Anonymous: default program listed, count hidden.
        resp = self.client.get("/api/v1/programs/")
        self.assertEqual(resp.status_code, 200, resp.data)
        row = next(r for r in resp.data if r["slug"] == self.program.slug)
        self.assertIsNone(row["volunteer_count"])
        self.assertIsNone(row["member_family_count"])
        self.assertFalse(row["volunteer_count_visible"])
        # Volunteer in the program: own count visible (2 families).
        auth(self.client, self.host_user)
        resp = self.client.get(f"/api/v1/programs/{self.program.slug}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["volunteer_count"], 2)
        self.assertEqual(resp.data["member_family_count"], 2)
        self.assertTrue(resp.data["volunteer_count_visible"])


class SundaysWindowPaginationTests(UxBatchBase):
    """Generate creates 12 weeks; the default Sundays window must
    reach weeks 9-12, and limit/offset page past the 200 cap."""

    def test_default_window_reaches_week_12(self):
        far = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=84),
            meals_needed=40)
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/shifts/?program={self.program.slug}")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn(str(far.id), [str(r["id"]) for r in resp.data])

    def test_limit_offset_pages(self):
        for i in range(3):
            Shift.objects.create(
                shelter=self.shelter,
                date=self.today + timedelta(days=7 * (i + 1)),
                meals_needed=40)
        auth(self.client, self.organizer)
        page1 = self.client.get(
            f"/api/v1/shifts/?program={self.program.slug}&limit=2")
        page2 = self.client.get(
            f"/api/v1/shifts/?program={self.program.slug}"
            "&limit=2&offset=2")
        self.assertEqual(len(page1.data), 2)
        self.assertEqual(len(page2.data), 1)
        self.assertNotEqual(page1.data[0]["id"], page2.data[0]["id"])
        bad = self.client.get("/api/v1/shifts/?limit=abc")
        self.assertEqual(bad.status_code, 400)


class MaskedNameTests(UxBatchBase):
    def test_masked_family_name_reads_as_placeholder(self):
        from apps.core.utils import display_name, is_placeholder_family_name
        from apps.shifts.services import sunday_post_caption

        self.assertTrue(is_placeholder_family_name("•••"))
        self.assertTrue(is_placeholder_family_name("•••1234"))
        self.assertEqual(display_name("•••"), "Volunteer family")
        self.assertEqual(display_name("Sharma, •••"), "Sharma")
        masked, _ = make_family("•••", phone="+14255550399")
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=1),
            meals_needed=40, host_meal="Rajma and rice")
        assign_family(shift, masked, "cook_delivery", notify=False)
        caption = sunday_post_caption(shift)
        self.assertIn("Thank you, Volunteer family!", caption)
        self.assertNotIn("•••", caption)


class GenerateOfferReportTests(UxBatchBase):
    def test_mapped_opt_in_unknown_skipped_and_named(self):
        # Mapped regular with no login/opt-in basis: skipped, named.
        # Unmapped login family gets the offer, labelled not mapped.
        regular, _ = make_family("Regular Family", phone="+14255550310")
        join_program(regular, self.program)
        ShelterVolunteer.objects.create(
            shelter=self.shelter, family=regular, eligible=True)
        # Organizer enabled auto-scheduling for the login families
        # (off by default) and for the regular, whose WhatsApp
        # opt-in is still unknown.
        from apps.communications.models import WhatsAppOptIn
        for fam, status in [(self.host, "confirmed"),
                            (self.fresh, "confirmed"),
                            (regular, "unknown")]:
            WhatsAppOptIn.objects.create(
                program=self.program, family=fam, status=status,
                basis="Confirmed" if status == "confirmed" else "",
                auto_scheduling_enabled=True)
        auth(self.client, self.organizer)
        resp = self.client.post(
            "/api/v1/shifts/generate/",
            {"shelter_id": str(self.shelter.id), "weeks": 2},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        report = resp.data["offer_reports"][0]
        self.assertIsNotNone(report["offered"])
        self.assertFalse(report["offered"]["mapped_here"])
        skipped = {s["family_name"]: s for s in report["skipped"]}
        self.assertIn("Regular Family", skipped)
        self.assertEqual(skipped["Regular Family"]["reason"],
                         "opt_in_unknown")

    def test_mapped_family_preferred_over_unmapped(self):
        # Host is mapped here but served twice; fresh is unmapped and
        # never served. Mapped tier still wins the offer.
        ShelterVolunteer.objects.create(
            shelter=self.shelter, family=self.host, eligible=True)
        from apps.communications.models import WhatsAppOptIn
        for fam in (self.host, self.fresh):
            WhatsAppOptIn.objects.create(
                program=self.program, family=fam, status="confirmed",
                basis="Confirmed", auto_scheduling_enabled=True)
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=40)
        from apps.shifts.services import offer_shift_with_report

        offer, report = offer_shift_with_report(shift)
        self.assertEqual(offer.family, self.host)
        self.assertTrue(report["offered"]["mapped_here"])


class UpcomingExcludesCancelledTests(UxBatchBase):
    def test_cancelled_sunday_not_upcoming_in_fairness(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=40)
        assign_family(shift, self.host, "cook_delivery", notify=False)
        from apps.shifts.fairness import fairness_for_families

        self.assertTrue(fairness_for_families([self.host])[self.host.id]
                        ["has_upcoming_accepted_shift"])
        shift.status = Shift.Status.CANCELLED
        shift.save(update_fields=["status"])
        self.assertFalse(fairness_for_families([self.host])[self.host.id]
                         ["has_upcoming_accepted_shift"])


class ContributorsThumbnailsTests(UxBatchBase):
    def test_contributors_adults_only_and_thumbnails_only_uploaded(self):
        from apps.families.models import FamilyMember
        from apps.shifts.models import Photo

        FamilyMember.objects.create(
            family=self.host, name="Host Kid", relationship="child",
            is_minor_override=True)
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=7),
            meals_needed=40)
        assign_family(shift, self.host, "cook_delivery", notify=False)
        auth(self.client, self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.status_code, 200)
        names = [c["name"] for c in resp.data["contributors"]]
        self.assertIn("Host Family Parent", names)
        self.assertNotIn("Host Kid", names)
        self.assertEqual(resp.data["contributor_count"], len(names))
        # No uploaded pics: empty strip, app shows nothing.
        self.assertEqual(resp.data["photo_thumbnails"], [])
        Photo.objects.create(
            shift=shift, image_url="https://example.org/cooking.jpg")
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.data["photo_thumbnails"],
                         ["https://example.org/cooking.jpg"])
