"""Role-first home summary: sections per role, totals, isolation, privacy."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.core.tests import AnnalakshmiAPITestCase, make_family, make_user
from apps.recognition.models import RecognitionPost
from apps.shelters.models import CoordinatorAssignment, Shelter, ShelterVolunteer
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    ServiceRecord,
    Shift,
    ShiftApplication,
    ShiftOffer,
    WaitlistEntry,
)

from .models import Program, ProgramMembership, ProgramSupervisor, get_default_program


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class HomeSummaryTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", city="Bellevue",
            meals_needed=120)
        self.other_shelter = Shelter.objects.create(
            program=self.program, name="Helen's Place", city="Kirkland")
        # Volunteer with next shift + history.
        self.vol_user = make_user("+14255550701", "Vol One")
        self.family, _ = make_family("Vol Family", phone="+14255550701",
                                     user=self.vol_user)
        ProgramMembership.objects.create(program=self.program,
                                         family=self.family)
        ShelterVolunteer.objects.create(shelter=self.shelter,
                                        family=self.family)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=120)
        ShiftOffer.objects.create(shift=self.shift, family=self.family,
                                  role="cook", status="accepted")
        self.open_shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=14))
        ServiceRecord.objects.create(
            family=self.family, shelter=self.shelter,
            service_date=self.today - timedelta(days=30),
            meals_served=110)
        WaitlistEntry.objects.create(family=self.family, program=self.program,
                                     shelter=self.other_shelter)
        # Coordinator of Porchlight only.
        self.coord_user = make_user("+14255550702", "Coord One")
        CoordinatorAssignment.objects.create(user=self.coord_user,
                                             shelter=self.shelter)
        ShiftApplication.objects.create(
            shift=self.open_shift, family=self.family, role="delivery")
        party = CookingParty.objects.create(
            host_family=self.family, program=self.program, shift=self.shift,
            title="Vol party", date=self.shift.date)
        guest, _ = make_family("Guest Family", phone="+14255550703")
        JoinRequest.objects.create(party=party, family=guest)
        RecognitionPost.objects.create(
            title="Thank you", body="Thanks", program=self.program,
            shelter=self.shelter, status="draft")
        # Supervisor, no family.
        self.sup_user = make_user("+14255550704", "Sup One")
        ProgramSupervisor.objects.create(program=self.program,
                                         user=self.sup_user)

    def url(self, slug=None):
        return f"/api/v1/programs/{slug or self.program.slug}/home-summary/"

    def test_volunteer_section_next_history_signups(self):
        auth(self.client, self.vol_user)
        resp = self.client.get(self.url())
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.data["coordinator"])
        self.assertIsNone(resp.data["supervisor"])
        vol = resp.data["volunteer"]
        self.assertEqual(vol["next_shift"]["shelter"]["name"], "Porchlight")
        self.assertEqual(vol["next_shift"]["role"], "cook")
        self.assertEqual(vol["history"]["total_services"], 1)
        self.assertEqual(vol["history"]["meals_served"], 110)
        self.assertEqual(vol["history"]["award_tier"], "platinum")
        self.assertNotIn("waitlist", vol["future_signups"])
        self.assertTrue(vol["future_signups"]["open_shifts"])
        # Cook-together folded: no host join-request queue, but
        # cached pre-#203 bundles read these unguarded (Radha
        # crash Dec 28), so compat keys stay present and empty.
        self.assertEqual(
            vol["party_actions"]["join_requests_pending"], 0)
        self.assertEqual(vol["future_signups"]["applications"], [])
        self.assertEqual(
            vol["future_signups"]["applications_pending"], [])
        self.assertTrue(vol["next_shift"]["contributor_open"])
        # Home cleanup: WhatsApp state + next-3 help list present.
        self.assertIn("whatsapp_messages_enabled", vol)
        self.assertLessEqual(len(vol["help_signups"]), 3)
        self.assertLessEqual(len(vol["joinable_signups"]), 3)

    def _hosted_menu_only_shift(self, days, menu_mode):
        label = "Outside" if menu_mode == "outside_app" else "Unset"
        phone = "+14255550710" if menu_mode == "outside_app" \
            else "+14255550711"
        host, _ = make_family(f"Host {label} Family", phone=phone)
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=days),
            meals_needed=120, menu_mode=menu_mode)
        ShiftOffer.objects.create(shift=shift, family=host, role="cook",
                                  status="accepted")
        ShiftOffer.objects.create(shift=shift, family=host,
                                  role="delivery", status="accepted")
        CookingParty.objects.create(
            host_family=host, program=self.program, shift=shift,
            title="Hosted party", date=shift.date)
        return shift

    def test_help_signups_exclude_menu_only_and_outside_app(self):
        # Fully staffed Signups whose only gap is the host's menu
        # (unset or handled outside the app) must not ask other
        # families for help; the open-role Signup still does.
        outside = self._hosted_menu_only_shift(10, "outside_app")
        unset = self._hosted_menu_only_shift(11, "unset")
        # Issue #79: needing-help shows only with no next Signup
        # and no pending action, so clear the setup family's.
        ShiftApplication.objects.filter(family=self.family).delete()
        CookingParty.objects.filter(host_family=self.family).delete()
        self.shift.delete()
        auth(self.client, self.vol_user)
        vol = self.client.get(self.url()).data["volunteer"]
        help_ids = [s["shift_id"] for s in vol["help_signups"]]
        self.assertIn(str(self.open_shift.id), help_ids)
        self.assertNotIn(str(outside.id), help_ids)
        self.assertNotIn(str(unset.id), help_ids)
        self.assertTrue(all(s["open_roles"]
                            for s in vol["help_signups"]))

    def test_outside_app_menu_is_never_needs_menu(self):
        # Issue #79: with no open host/delivery roles, Home shows
        # no needing-help or joinable rows at all; menu is the
        # host's own business.
        self.open_shift.delete()
        self._hosted_menu_only_shift(10, "outside_app")
        self._hosted_menu_only_shift(11, "unset")
        auth(self.client, self.vol_user)
        vol = self.client.get(self.url()).data["volunteer"]
        self.assertEqual(vol["help_signups"], [])
        self.assertEqual(vol["joinable_signups"], [])
        # Organizer Signup pending likewise ignores outside_app:
        # only the setup hosted Signup + unset count, not outside.
        auth(self.client, self.coord_user)
        coord = self.client.get(self.url()).data["coordinator"]
        row = coord["shelters"][0]
        self.assertEqual(
            row["signup_pending"]["signups_needing_menu"], 2)

    def test_coordinator_section_queue_and_pending(self):
        auth(self.client, self.coord_user)
        resp = self.client.get(self.url())
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.data["volunteer"])
        self.assertIsNone(resp.data["supervisor"])
        coord = resp.data["coordinator"]
        self.assertEqual(len(coord["shelters"]), 1)
        row = coord["shelters"][0]
        self.assertEqual(row["queue"]["applications_pending"], [])
        self.assertEqual(row["queue"]["mapped_volunteers"], 1)
        self.assertEqual(row["served"]["families_served_last_12m"], 1)
        self.assertEqual(row["next_available_slot"]["date"],
                         self.shift.date.isoformat())
        self.assertEqual(row["next_available_slot"]["open_roles"],
                         ["delivery", "contributor"])
        self.assertEqual(
            row["party_host_pending"]["join_requests_pending"], 0)
        self.assertEqual(coord["totals"]["party_join_pending"], 0)
        self.assertEqual(coord["totals"]["applications_pending"], 0)
        self.assertEqual(row["recognition_pending_count"], 1)
        self.assertGreaterEqual(coord["totals"]["pending_actions"], 1)

    def test_supervisor_totals_and_shelter_cards(self):
        auth(self.client, self.sup_user)
        resp = self.client.get(self.url())
        self.assertEqual(resp.status_code, 200)
        sup = resp.data["supervisor"]
        self.assertEqual(sup["totals"]["engaged_volunteers"], 1)
        self.assertEqual(sup["totals"]["meals_served_last_12m"], 110)
        self.assertEqual(sup["totals"]["meals_served_all_time"], 110)
        self.assertEqual(sup["totals"]["services_last_12m"], 1)
        self.assertEqual(len(sup["shelters"]), 2)
        porch = [s for s in sup["shelters"]
                 if s["shelter"]["name"] == "Porchlight"][0]
        self.assertTrue(porch["has_coordinator"])
        self.assertEqual(porch["meals_all_time"], 110)
        helen = [s for s in sup["shelters"]
                 if s["shelter"]["name"] == "Helen's Place"][0]
        self.assertIn("No organizer yet", helen["attention"])
        self.assertEqual(sup["pending"]["recognition_drafts"], 1)
        self.assertEqual(len(sup["recent_service"]), 1)

    def test_past_shifts_excluded_from_open_and_next_service(self):
        # A past open shift must never appear as an open Sunday or as
        # a shelter's next service.
        Shift.objects.create(shelter=self.shelter,
                             date=self.today - timedelta(days=1))
        Shift.objects.create(shelter=self.other_shelter,
                             date=self.today - timedelta(days=2))
        auth(self.client, self.vol_user)
        vol = self.client.get(self.url()).data["volunteer"]
        open_dates = [s["date"]
                      for s in vol["future_signups"]["open_shifts"]]
        self.assertTrue(open_dates)
        self.assertTrue(all(d >= self.today.isoformat()
                            for d in open_dates))
        auth(self.client, self.sup_user)
        sup = self.client.get(self.url()).data["supervisor"]
        for row in sup["shelters"]:
            if row["next_service_date"]:
                self.assertGreaterEqual(row["next_service_date"],
                                        self.today.isoformat())

    def test_cross_program_404_and_privacy(self):
        other = Program.objects.create(name="Austin", slug="austin-home")
        auth(self.client, self.vol_user)
        self.assertEqual(self.client.get(self.url(other.slug)).status_code, 404)
        resp = self.client.get(self.url())
        text = str(resp.data)
        self.assertNotIn("+14255550701", text)
        self.assertNotIn("1 Private Ln", text)
