"""Auto-scheduling with nearby-shelter mapping (no main shelter):
auto needs at least one mapped shelter, selecting a nearby
shelter maps its direct 10-mile neighbors too, the earliest open
Signup across all mapped shelters is offered, accept groups
nearby shelters. Signup shelter slug creates no mapping.
Fictional 555 numbers only."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.models import NotificationLog, WhatsAppOptIn
from apps.programs.models import Program, ProgramMembership, ProgramSupervisor
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    ServiceRecord,
    Shift,
    ShiftOffer,
)
from apps.shifts.services import (
    last_successful_cooking_party_date,
    next_sundays,
    offer_shift_with_report,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class AutoSchedulingTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.sundays = next_sundays(self.today, 6)
        self.program = Program.objects.create(
            name="Auto Program", slug="auto-program",
            brand_name="Annalakshmi")
        self.main = Shelter.objects.create(
            program=self.program, name="Main Shelter", slug="main-shelter",
            city="Bellevue", area="Bellevue", meals_needed=30,
            latitude=47.6101, longitude=-122.2007)
        self.nearby = Shelter.objects.create(
            program=self.program, name="Nearby Shelter",
            slug="nearby-shelter", city="Bellevue", area="Bellevue",
            meals_needed=20, latitude=47.6200, longitude=-122.2100)
        self.other_shelter = Shelter.objects.create(
            program=self.program, name="Other Shelter",
            slug="other-shelter", city="Auburn", area="Auburn",
            meals_needed=10, latitude=47.3239, longitude=-122.2270)
        self.organizer = make_user("+14255550701", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.family_user = make_user("+14255550702", "Auto Parent")
        self.family, _ = make_family(
            "Auto Family", phone="+14255550702", user=self.family_user)
        join_program(self.family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=self.family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed on WhatsApp", source="inbound_yes")
        auth(self.client, self.organizer)

    def set_mode(self, family, status, nearby_shelter_id=None,
                 basis="Organizer recorded the family's choice"):
        body = {"status": status, "basis": basis}
        if nearby_shelter_id is not None:
            body["nearby_shelter_id"] = str(nearby_shelter_id)
        return self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{family.id}/whatsapp-opt-in/", body, format="json")

    def test_auto_requires_mapped_or_nearby_shelter_in_program(self):
        resp = self.set_mode(self.family, "auto")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "nearby_shelter_required")
        self.assertFalse(ShelterVolunteer.objects.filter(
            family=self.family).exists())
        self.assertFalse(ShiftOffer.objects.filter(
            family=self.family).exists())

        other_program = Program.objects.create(
            name="Elsewhere", slug="elsewhere", brand_name="Annalakshmi")
        foreign = Shelter.objects.create(
            program=other_program, name="Foreign Shelter")
        resp = self.set_mode(self.family, "auto", foreign.id)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "invalid_nearby_shelter")
        self.assertFalse(ShelterVolunteer.objects.filter(
            family=self.family).exists())

    def test_auto_pick_maps_nearby_and_offers_next_open_sunday(self):
        # An earlier mapping elsewhere stays; its retired
        # preferred flag is cleared, the mapping is not deleted.
        old_mapping = ShelterVolunteer.objects.create(
            shelter=self.other_shelter, family=self.family,
            eligible=True, preferred=True,
            source=ShelterVolunteer.Source.COORDINATOR)
        self.family.preferred_shelter = self.other_shelter
        self.family.save(update_fields=["preferred_shelter"])
        # Earlier Sundays that are not open are skipped.
        Shift.objects.create(shelter=self.main, date=self.sundays[0],
                             status=Shift.Status.ASSIGNED)
        Shift.objects.create(shelter=self.main, date=self.sundays[1],
                             status=Shift.Status.OFFERED)
        target = Shift.objects.create(
            shelter=self.main, date=self.sundays[2],
            meals_needed=self.main.meals_needed)
        nearby_shift = Shift.objects.create(
            shelter=self.nearby, date=self.sundays[2],
            meals_needed=self.nearby.meals_needed)

        resp = self.set_mode(self.family, "auto", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        # Picked shelter + direct neighbor + pre-existing mapping.
        self.assertEqual(
            set(resp.data["mapped_shelter_ids"]),
            {str(self.main.id), str(self.nearby.id),
             str(self.other_shelter.id)})
        self.assertEqual(resp.data["added_shelter_names"],
                         ["Nearby Shelter"])
        # Deprecated main-shelter fields are nulls.
        self.assertIsNone(resp.data["main_shelter_id"])
        self.assertIsNone(resp.data["main_shelter_name"])
        self.assertTrue(resp.data["offer_created"])
        self.assertEqual(resp.data["offer_reason"], "offered")
        self.assertEqual(resp.data["offered_sunday"]["shift_id"],
                         str(target.id))
        self.assertEqual(resp.data["offered_sunday"]["date"],
                         self.sundays[2].isoformat())
        self.assertIsNone(
            resp.data["last_successful_cooking_party_date"])
        self.assertIsNone(resp.data["auto_scheduling_eligible_from"])

        self.family.refresh_from_db()
        self.assertIsNone(self.family.preferred_shelter)
        mapping = ShelterVolunteer.objects.get(
            shelter=self.main, family=self.family)
        self.assertTrue(mapping.is_active)
        self.assertTrue(mapping.eligible)
        self.assertFalse(mapping.preferred)
        self.assertEqual(mapping.source,
                         ShelterVolunteer.Source.SUPERVISOR)
        neighbor = ShelterVolunteer.objects.get(
            shelter=self.nearby, family=self.family)
        self.assertTrue(neighbor.is_active)
        self.assertTrue(neighbor.eligible)
        self.assertEqual(neighbor.source,
                         ShelterVolunteer.Source.NEARBY)
        old_mapping.refresh_from_db()
        self.assertFalse(old_mapping.preferred)
        self.assertTrue(old_mapping.is_active)

        offer = ShiftOffer.objects.get(family=self.family, shift=target)
        self.assertEqual(offer.status, ShiftOffer.Status.OFFERED)
        target.refresh_from_db()
        self.assertEqual(target.status, Shift.Status.OFFERED)
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255550702", reference_id=str(offer.id),
            body__contains="Main Shelter").exists())

        # Re-choosing auto is idempotent: same live offer, no second.
        resp = self.set_mode(self.family, "auto", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["offer_created"])
        self.assertEqual(resp.data["offer_reason"], "already_offered")
        self.assertEqual(ShiftOffer.objects.filter(
            family=self.family, shift=target,
            status=ShiftOffer.Status.OFFERED).count(), 1)

        # Accepting groups the nearby unassigned shelter that Sunday
        # through the existing accept path.
        auth(self.client, self.family_user)
        resp = self.client.post(f"/api/v1/offers/{offer.id}/accept/",
                                {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        nearby_shift.refresh_from_db()
        self.assertEqual(nearby_shift.primary_shift_id, target.id)
        self.assertEqual(ShiftOffer.objects.filter(
            family=self.family, status=ShiftOffer.Status.ACCEPTED,
            shift__date=self.sundays[2]).count(), 2)
        party = CookingParty.objects.get(shift=target)
        self.assertEqual(party.total_meals, 50)

    def test_manual_only_with_pick_maps_nearby_without_offer(self):
        Shift.objects.create(shelter=self.main, date=self.sundays[1])
        resp = self.set_mode(self.family, "manual_only", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            resp.data["auto_scheduling"]["scheduling_mode"], "manual_only")
        self.assertEqual(
            set(resp.data["mapped_shelter_ids"]),
            {str(self.main.id), str(self.nearby.id)})
        self.assertIsNone(resp.data["main_shelter_id"])
        self.assertIsNone(resp.data["offered_sunday"])
        self.assertFalse(ShiftOffer.objects.filter(
            family=self.family).exists())
        mapping = ShelterVolunteer.objects.get(
            shelter=self.main, family=self.family)
        self.assertFalse(mapping.preferred)

    def test_default_off_no_offer_until_organizer_enables(self):
        # Confirmed opt-in + mapped shelter, but organizer never
        # enabled auto-scheduling: payload says off, general offer
        # path skips, and no offer/notification is created.
        ShelterVolunteer.objects.create(
            shelter=self.main, family=self.family, eligible=True,
            preferred=True, source=ShelterVolunteer.Source.SUPERVISOR)
        shift = Shift.objects.create(shelter=self.main,
                                     date=self.sundays[1])
        offer, report = offer_shift_with_report(shift)
        self.assertIsNone(offer)
        self.assertEqual(report["skipped_counts"].get("auto_scheduling_off"), 1)
        self.assertFalse(ShiftOffer.objects.filter(
            family=self.family).exists())
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/")
        row = [r for r in listing.data
               if r["family_id"] == str(self.family.id)][0]
        self.assertEqual(row["whatsapp_scheduling_mode"], "manual_only")
        self.assertFalse(
            row["auto_scheduling"]["auto_scheduling_enabled"])
        self.assertTrue(
            row["auto_scheduling"]["auto_scheduling_opted_out"])
        # Organizer explicitly enables with a nearby pick:
        # now on, and the next open Sunday is offered.
        resp = self.set_mode(self.family, "auto", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(
            resp.data["auto_scheduling"]["auto_scheduling_enabled"])
        self.assertEqual(
            resp.data["auto_scheduling"]["scheduling_mode"], "auto")
        self.assertTrue(resp.data["offer_created"])
        record = WhatsAppOptIn.objects.get(
            program=self.program, family=self.family)
        self.assertTrue(record.auto_scheduling_enabled)
        # Organizer turns it back off.
        resp = self.set_mode(self.family, "manual_only", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(
            resp.data["auto_scheduling"]["auto_scheduling_enabled"])
        record.refresh_from_db()
        self.assertFalse(record.auto_scheduling_enabled)

    def test_yes_reply_does_not_enable_auto_scheduling(self):
        from apps.communications.optin import handle_inbound_keyword

        handle_inbound_keyword("+14255550702", "YES",
                               program=self.program)
        record = WhatsAppOptIn.objects.get(
            program=self.program, family=self.family)
        self.assertEqual(record.status, "confirmed")
        self.assertFalse(record.auto_scheduling_enabled)
        self.assertFalse(record.auto_scheduling_opted_out)

    def test_auto_offer_checks_whatsapp_opt_in(self):
        Shift.objects.create(shelter=self.main, date=self.sundays[1])
        # Phone-only family, opt-in unknown: pick/mode are recorded,
        # but no unreachable Sunday is offered.
        unknown_family, _ = make_family(
            "Unknown Family", phone="+14255550703")
        join_program(unknown_family, self.program)
        resp = self.set_mode(unknown_family, "auto", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["offer_reason"], "unknown")
        self.assertIsNone(resp.data["offered_sunday"])
        self.assertFalse(ShiftOffer.objects.filter(
            family=unknown_family).exists())
        self.assertTrue(ShelterVolunteer.objects.filter(
            shelter=self.main, family=unknown_family,
            is_active=True, eligible=True).exists())
        self.assertTrue(ShelterVolunteer.objects.filter(
            shelter=self.nearby, family=unknown_family,
            source=ShelterVolunteer.Source.NEARBY).exists())

        # Once attested, choosing auto again offers the Sunday.
        resp = self.set_mode(unknown_family, "attested")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.set_mode(unknown_family, "auto", self.main.id)
        self.assertEqual(resp.data["offer_reason"], "offered")
        self.assertTrue(ShiftOffer.objects.filter(
            family=unknown_family,
            status=ShiftOffer.Status.OFFERED).exists())

        # Opted out: never offered.
        opted_family, _ = make_family(
            "Opted Family", phone="+14255550704")
        join_program(opted_family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=opted_family,
            status=WhatsAppOptIn.Status.OPTED_OUT,
            basis="Replied STOP", source="inbound_stop")
        resp = self.set_mode(opted_family, "auto", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["offer_reason"], "opted_out")
        self.assertFalse(ShiftOffer.objects.filter(
            family=opted_family).exists())

    def test_recent_cooking_party_blocks_auto_offer(self):
        # Anti-nagging: last party yesterday, so switching auto on
        # does not immediately invite the family again.
        # eligible_from stays null for old clients.
        last_party = self.today - timedelta(days=1)
        CookingParty.objects.create(
            host_family=self.family, program=self.program,
            title="Last party", date=last_party,
            status=CookingParty.Status.COMPLETED)
        for sunday in self.sundays[:3]:
            Shift.objects.create(shelter=self.main, date=sunday)
        resp = self.set_mode(self.family, "auto", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            resp.data["last_successful_cooking_party_date"],
            last_party.isoformat())
        self.assertIsNone(resp.data["auto_scheduling_eligible_from"])
        self.assertIsNone(resp.data["eligible_from"])
        self.assertEqual(resp.data["offer_reason"], "recent_service")
        self.assertIsNone(resp.data["offered_sunday"])

    def test_recent_service_one_week_ago_blocks_auto_offer(self):
        sunday = self.sundays[0]
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=sunday - timedelta(days=7),
            kind=ServiceRecord.Kind.COOK_DELIVERY, meals_served=30)
        Shift.objects.create(shelter=self.main, date=sunday)
        resp = self.set_mode(self.family, "auto", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIsNone(resp.data["auto_scheduling_eligible_from"])
        self.assertEqual(resp.data["offer_reason"], "recent_service")
        self.assertIsNone(resp.data["offered_sunday"])

    def test_recent_party_blocks_auto_offer(self):
        sunday = self.sundays[0]
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=self.today,
            kind=ServiceRecord.Kind.COOKING_PARTY_HOST, meals_served=30)
        Shift.objects.create(shelter=self.main, date=sunday)
        resp = self.set_mode(self.family, "auto", self.main.id)
        self.assertEqual(resp.data["offer_reason"], "recent_service")
        self.assertIsNone(resp.data["offered_sunday"])

    def test_general_auto_offer_skips_recent_cooking_family(self):
        sunday = self.sundays[0]
        last_party = (sunday - timedelta(days=3)
                      if sunday <= self.today + timedelta(days=3)
                      else self.today)
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=last_party,
            kind=ServiceRecord.Kind.COOK_DELIVERY, meals_served=30)
        ShelterVolunteer.objects.create(
            shelter=self.main, family=self.family, eligible=True,
            preferred=True, source=ShelterVolunteer.Source.SUPERVISOR)
        # Organizer had explicitly enabled auto-scheduling for both.
        WhatsAppOptIn.objects.filter(
            program=self.program, family=self.family).update(
                auto_scheduling_enabled=True)
        other_user = make_user("+14255550705", "Other Parent")
        other_family, _ = make_family(
            "Other Family", phone="+14255550705", user=other_user)
        join_program(other_family, self.program)
        WhatsAppOptIn.objects.create(
            program=self.program, family=other_family,
            status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Confirmed", source="inbound_yes",
            auto_scheduling_enabled=True)
        shift = Shift.objects.create(shelter=self.main, date=sunday)

        offer, report = offer_shift_with_report(shift)
        self.assertIsNotNone(offer)
        # Never-served other family is invited; the recent cook
        # is passed over by the recent-service guard (strict pool
        # filled the slot, so no urgency relax).
        self.assertEqual(offer.family, other_family)
        self.assertEqual(
            report["skipped_counts"].get("recent_service"), 1)

    def test_eligibility_sources_delivery_only_and_future_join(self):
        # Delivery-only service does not start the one-week wait.
        past_shift = Shift.objects.create(
            shelter=self.main, date=self.today - timedelta(days=2),
            status=Shift.Status.COMPLETED)
        ShiftOffer.objects.create(
            shift=past_shift, family=self.family,
            role=ShiftOffer.Role.DELIVERY,
            status=ShiftOffer.Status.COMPLETED)
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main, shift=past_shift,
            service_date=past_shift.date,
            kind=ServiceRecord.Kind.COOK_DELIVERY, meals_served=30)
        self.assertIsNone(last_successful_cooking_party_date(
            self.program, self.family))

        # A completed party the family was accepted into counts; a
        # future party-join record does not count until its date.
        host, _ = make_family("Host Family", phone="+14255550706")
        party = CookingParty.objects.create(
            host_family=host, program=self.program, title="Done party",
            date=self.today - timedelta(days=1),
            status=CookingParty.Status.COMPLETED)
        JoinRequest.objects.create(
            party=party, family=self.family,
            status=JoinRequest.Status.ACCEPTED)
        future_family, _ = make_family(
            "Future Family", phone="+14255550707")
        ServiceRecord.objects.create(
            family=future_family, shelter=self.main,
            service_date=self.today + timedelta(days=3),
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN, meals_served=30)
        self.assertEqual(
            last_successful_cooking_party_date(
                self.program, self.family),
            self.today - timedelta(days=1))
        self.assertIsNone(last_successful_cooking_party_date(
            self.program, future_family))

    def test_eligibility_exposed_to_organizer_and_volunteer(self):
        last_party = self.today - timedelta(days=2)
        ServiceRecord.objects.create(
            family=self.family, shelter=self.main,
            service_date=last_party,
            kind=ServiceRecord.Kind.COOK_DELIVERY, meals_served=30)
        self.set_mode(self.family, "manual_only", self.main.id)

        # Organizer list + detail.
        listing = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/")
        row = [r for r in listing.data
               if r["family_id"] == str(self.family.id)][0]
        self.assertEqual(set(row["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.assertIsNone(row["main_shelter_id"])
        self.assertEqual(
            row["last_successful_cooking_party_date"],
            last_party.isoformat())
        self.assertIsNone(row["auto_scheduling_eligible_from"])
        self.assertIsNone(row["auto_scheduling"]["eligible_from"])
        mapping = [m for m in row["shelter_mappings"]
                   if m["shelter_id"] == str(self.main.id)][0]
        self.assertFalse(mapping["is_main_shelter"])
        self.assertFalse(mapping["preferred"])

        detail = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.family.id}/")
        self.assertEqual(set(detail.data["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.assertIsNone(detail.data["main_shelter_id"])
        self.assertIsNone(detail.data["auto_scheduling_eligible_from"])
        self.assertIsNone(
            detail.data["whatsapp_opt_in"]
            ["auto_scheduling_eligible_from"])

        # Volunteer home summary + own family.
        auth(self.client, self.family_user)
        home = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        auto = home.data["volunteer"]["auto_scheduling"]
        self.assertEqual(auto["scheduling_mode"], "manual_only")
        self.assertEqual(set(auto["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.assertIsNone(auto["main_shelter_id"])
        self.assertEqual(auto["last_successful_cooking_party_date"],
                         last_party.isoformat())
        self.assertIsNone(auto["auto_scheduling_eligible_from"])

        mine = self.client.get("/api/v1/families/me/")
        self.assertEqual(set(mine.data["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.assertIsNone(mine.data["main_shelter_id"])
        self.assertIsNone(mine.data["preferred_shelter"])
        self.assertEqual(
            mine.data["auto_scheduling"]
            ["auto_scheduling_eligible_from"],
            None)

    def test_signup_join_shelter_slug_ignored_no_mapping(self):
        user = make_user("+14255550708", "Joiner")
        family, _ = make_family(
            "Joiner Family", phone="+14255550708", user=user)
        auth(self.client, user)
        # Even an unknown legacy slug does not break signup.
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/join/",
            {"shelter_slug": "no-such-shelter"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family,
            status=ProgramMembership.Status.ACTIVE).exists())
        self.assertFalse(ShelterVolunteer.objects.filter(
            family=family).exists())
        family.refresh_from_db()
        self.assertIsNone(family.preferred_shelter)
        self.assertIsNone(resp.data["main_shelter_id"])
        self.assertEqual(resp.data["mapped_shelter_ids"], [])
        # Off by default: signup never enables auto-scheduling.
        self.assertEqual(
            resp.data["auto_scheduling"]["scheduling_mode"],
            "manual_only")
        self.assertFalse(
            resp.data["auto_scheduling"]["auto_scheduling_enabled"])


class SelfJoinLeaveNearbyTests(AutoSchedulingTests):
    """Joining selects a nearby shelter (mapped to it plus direct
    10-mile neighbors); leaving is per-shelter and sticky. There
    is no main shelter to set or clear."""

    def join(self, shelter):
        return self.client.post(
            f"/api/v1/shelters/{shelter.id}/join/", {}, format="json")

    def leave(self, shelter):
        return self.client.post(
            f"/api/v1/shelters/{shelter.id}/leave/", {}, format="json")

    def test_self_join_maps_nearby_neighbors_no_main_shelter(self):
        auth(self.client, self.family_user)
        resp = self.join(self.main)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertFalse(resp.data["preferred"])
        self.assertFalse(resp.data["is_main_shelter"])
        # Direct neighbor auto-mapped; far shelter not.
        self.assertEqual(resp.data["added_shelter_names"],
                         ["Nearby Shelter"])
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        resp = self.join(self.other_shelter)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertFalse(resp.data["is_main_shelter"])
        self.assertEqual(resp.data["added_shelter_names"], [])
        self.family.refresh_from_db()
        self.assertIsNone(self.family.preferred_shelter)
        mine = self.client.get("/api/v1/families/me/")
        self.assertIsNone(mine.data["main_shelter_id"])
        self.assertEqual(len(mine.data["mapped_shelter_ids"]), 3)
        mappings = self.client.get(
            f"/api/v1/me/shelter-mappings/?program={self.program.slug}")
        self.assertEqual(len(mappings.data), 3)
        self.assertFalse(any(m["is_main_shelter"] for m in mappings.data))
        # Profile patch cannot set a main/preferred shelter.
        resp = self.client.patch(
            "/api/v1/families/me/",
            {"preferred_shelter": str(self.main.id)}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIsNone(resp.data["main_shelter_id"])
        self.assertIsNone(resp.data["preferred_shelter"])
        self.family.refresh_from_db()
        self.assertIsNone(self.family.preferred_shelter)

    def test_join_other_and_rejoin_preserve_organizer_mapping(self):
        resp = self.set_mode(self.family, "manual_only", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        auth(self.client, self.family_user)
        resp = self.join(self.other_shelter)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertFalse(resp.data["is_main_shelter"])
        # Joining an already-mapped shelter is a no-op for that
        # row: the organizer mapping (source) is preserved.
        resp = self.join(self.main)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["is_main_shelter"])
        self.assertFalse(resp.data["preferred"])
        self.assertEqual(resp.data["source"],
                         ShelterVolunteer.Source.SUPERVISOR)
        self.assertEqual(len(resp.data["mapped_shelter_ids"]), 3)
        self.family.refresh_from_db()
        self.assertIsNone(self.family.preferred_shelter)

    def test_leave_is_per_shelter_and_sticky(self):
        resp = self.set_mode(self.family, "manual_only", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        auth(self.client, self.family_user)
        self.join(self.other_shelter)
        # Leaving one shelter: the rest stay mapped.
        resp = self.leave(self.other_shelter)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.assertIsNone(resp.data["main_shelter_id"])
        resp = self.leave(self.main)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["mapped_shelter_ids"],
                         [str(self.nearby.id)])
        self.assertIn("rejoin any time", resp.data["detail"])
        mapping = ShelterVolunteer.objects.get(
            shelter=self.main, family=self.family)
        self.assertFalse(mapping.is_active)
        self.assertFalse(mapping.preferred)
        # Leaving the last mapped shelter: offers stop until the
        # family picks a nearby shelter again (plain copy, no
        # main-shelter warning).
        resp = self.leave(self.nearby)
        self.assertEqual(resp.data["mapped_shelter_ids"], [])
        self.assertIn("pick a nearby shelter again",
                      resp.data["detail"])
        mine = self.client.get("/api/v1/families/me/")
        self.assertEqual(mine.data["mapped_shelter_ids"], [])
        # Rejoining the picked shelter does not resurrect the
        # neighbor the family left (sticky leave).
        resp = self.join(self.main)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["mapped_shelter_ids"],
                         [str(self.main.id)])
        self.assertEqual(resp.data["added_shelter_names"], [])
        neighbor = ShelterVolunteer.objects.get(
            shelter=self.nearby, family=self.family)
        self.assertFalse(neighbor.is_active)

    def test_leave_legacy_preferred_mapping_row(self):
        # Legacy stored form: active preferred mapping.
        ShelterVolunteer.objects.create(
            shelter=self.main, family=self.family, is_active=True,
            eligible=True, preferred=True,
            source=ShelterVolunteer.Source.SUPERVISOR)
        auth(self.client, self.family_user)
        resp = self.leave(self.main)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["mapped_shelter_ids"], [])
        self.assertIsNone(resp.data["main_shelter_id"])
        mapping = ShelterVolunteer.objects.get(
            shelter=self.main, family=self.family)
        self.assertFalse(mapping.is_active)
        self.assertFalse(mapping.preferred)

    def test_rejoin_stale_preferred_mapping_clears_retired_storage(self):
        ShelterVolunteer.objects.create(
            shelter=self.main, family=self.family, is_active=False,
            eligible=True, preferred=True,
            source=ShelterVolunteer.Source.SUPERVISOR)
        self.family.preferred_shelter = self.main
        self.family.save(update_fields=["preferred_shelter"])
        auth(self.client, self.family_user)
        resp = self.join(self.main)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["is_main_shelter"])
        self.assertFalse(resp.data["preferred"])
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.family.refresh_from_db()
        self.assertIsNone(self.family.preferred_shelter)

    def test_organizer_removing_mapping_is_per_shelter(self):
        resp = self.set_mode(self.family, "manual_only", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        ShelterVolunteer.objects.create(
            shelter=self.other_shelter, family=self.family,
            is_active=True, eligible=True)
        resp = self.client.delete(
            f"/api/v1/shelters/{self.other_shelter.id}/volunteers/"
            f"{self.family.id}/")
        self.assertEqual(resp.status_code, 204, resp.data)
        self.assertEqual(
            set(ShelterVolunteer.objects.filter(
                family=self.family, is_active=True,
                eligible=True).values_list("shelter_id", flat=True)),
            {self.main.id, self.nearby.id})
        resp = self.client.delete(
            f"/api/v1/shelters/{self.main.id}/volunteers/"
            f"{self.family.id}/")
        self.assertEqual(resp.status_code, 204, resp.data)
        self.assertEqual(
            set(ShelterVolunteer.objects.filter(
                family=self.family, is_active=True,
                eligible=True).values_list("shelter_id", flat=True)),
            {self.nearby.id})
        self.family.refresh_from_db()
        self.assertIsNone(self.family.preferred_shelter)


class FamilyAutoSchedulingToggleTests(AutoSchedulingTests):
    """Family turns its own volunteer invitations on/off, no organizer
    approval; needs a mapped shelter, picking a nearby shelter
    in-flow when it has none."""

    def toggle(self, enabled):
        auth(self.client, self.family_user)
        return self.client.post(
            f"/api/v1/programs/{self.program.slug}/me/auto-scheduling/",
            {"enabled": enabled}, format="json")

    def test_family_on_with_mapped_shelters_offers_then_off(self):
        # Organizer picks a nearby shelter while leaving it off.
        resp = self.set_mode(self.family, "manual_only", self.main.id)
        self.assertEqual(resp.status_code, 200, resp.data)
        target = Shift.objects.create(shelter=self.main,
                                      date=self.sundays[1])

        resp = self.toggle(True)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(
            resp.data["auto_scheduling"]["auto_scheduling_enabled"])
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.assertIsNone(resp.data["main_shelter_name"])
        self.assertTrue(resp.data["offer_created"])
        self.assertEqual(resp.data["offered_sunday"]["shift_id"],
                         str(target.id))
        record = WhatsAppOptIn.objects.get(
            program=self.program, family=self.family)
        self.assertTrue(record.auto_scheduling_enabled)
        self.assertEqual(record.auto_scheduling_source, "family_self")
        self.assertIsNone(record.auto_scheduling_requested_at)

        resp = self.toggle(False)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(
            resp.data["auto_scheduling"]["auto_scheduling_enabled"])
        self.assertEqual(
            resp.data["auto_scheduling"]["scheduling_mode"],
            "manual_only")
        record.refresh_from_db()
        self.assertFalse(record.auto_scheduling_enabled)
        self.assertTrue(record.auto_scheduling_opted_out)

    def test_family_on_with_existing_mapping_only(self):
        # Already mapped (no pick in this flow): turning on works.
        ShelterVolunteer.objects.create(
            family=self.family, shelter=self.main, is_active=True,
            eligible=True)
        resp = self.toggle(True)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["mapped_shelter_ids"],
                         [str(self.main.id)])
        # Legacy preferred_shelter alone is not a mapping (the
        # backfill migration converts it); no mapped shelter and
        # no pick is a clear 400.
        ShelterVolunteer.objects.filter(family=self.family).delete()
        self.family.preferred_shelter = self.main
        self.family.save(update_fields=["preferred_shelter"])
        resp = self.toggle(True)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "nearby_shelter_required")

    def test_family_on_without_mapping_picks_nearby_in_flow(self):
        target = Shift.objects.create(shelter=self.main,
                                      date=self.sundays[1])
        resp = self.toggle(True)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "nearby_shelter_required")
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/me/auto-scheduling/",
            {"enabled": True, "nearby_shelter_id": str(self.main.id)},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["request_pending"])
        self.assertTrue(
            resp.data["auto_scheduling"]["auto_scheduling_enabled"])
        self.assertEqual(set(resp.data["mapped_shelter_ids"]),
                         {str(self.main.id), str(self.nearby.id)})
        self.assertEqual(resp.data["added_shelter_names"],
                         ["Nearby Shelter"])
        self.assertTrue(resp.data["offer_created"])
        self.assertEqual(resp.data["offered_sunday"]["shift_id"],
                         str(target.id))
        mapping = ShelterVolunteer.objects.get(
            family=self.family, shelter=self.main)
        self.assertFalse(mapping.preferred)
        self.assertEqual(mapping.source,
                         ShelterVolunteer.Source.SELF)
        record = WhatsAppOptIn.objects.get(
            program=self.program, family=self.family)
        self.assertIsNone(record.auto_scheduling_requested_at)

    def test_family_blocked_cannot_self_enable(self):
        from apps.programs.access import block_number
        block_number(self.program, self.organizer, "+14255550702")
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/me/auto-scheduling/",
            {"enabled": True, "nearby_shelter_id": str(self.main.id)},
            format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")
        self.assertFalse(ShiftOffer.objects.filter(
            family=self.family).exists())

    def test_family_toggle_permissions_and_opted_out(self):
        # Organizer with no volunteer family cannot use family route.
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/me/auto-scheduling/",
            {"enabled": True}, format="json")
        self.assertEqual(resp.status_code, 404, resp.data)
        # Invalid body.
        auth(self.client, self.family_user)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/me/auto-scheduling/",
            {}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "enabled_required")
        # WhatsApp opt-out blocks turning on, not turning off.
        WhatsAppOptIn.objects.filter(
            program=self.program, family=self.family).update(
                status=WhatsAppOptIn.Status.OPTED_OUT)
        resp = self.toggle(True)
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "whatsapp_opted_out")
        resp = self.toggle(False)
        self.assertEqual(resp.status_code, 200, resp.data)
