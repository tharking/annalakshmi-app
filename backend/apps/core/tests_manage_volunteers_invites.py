"""Manage volunteers: invitations filters data, bulk turn-on with
attestation, bulk soft remove, pending invites cancelled on
remove. Fictional 555 numbers only."""

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.models import WhatsAppOptIn, WhatsAppOptInEvent
from apps.programs.models import Program, ProgramMembership, ProgramSupervisor
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shifts.models import Shift, ShiftOffer
from apps.shifts.services import next_sundays

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class ManageVolunteersInvitesTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Manage Program", slug="manage-program",
            brand_name="Annalakshmi")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", slug="porchlight",
            city="Bellevue", area="Bellevue", meals_needed=30)
        self.organizer = make_user("+14255550801", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        auth(self.client, self.organizer)
        self.sunday = next_sundays(timezone.localdate(), 2)[1]
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.sunday, meals_needed=30)
        self._n = 810

    def family(self, name, mapped=True, optin=None):
        self._n += 1
        phone = f"+14255550{self._n}"
        fam, _ = make_family(name, phone=phone)
        join_program(fam, self.program)
        if mapped:
            ShelterVolunteer.objects.create(
                shelter=self.shelter, family=fam, eligible=True,
                source=ShelterVolunteer.Source.COORDINATOR)
        if optin:
            WhatsAppOptIn.objects.create(
                program=self.program, family=fam, **optin)
        return fam

    def bulk_on(self, fams, attested=True):
        return self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/"
            "bulk-invitations/",
            {"family_ids": [str(f.id) for f in fams],
             "attested": attested}, format="json")

    def test_members_list_pending_invite_count_and_blocked(self):
        invited = self.family("Invited Family")
        ShiftOffer.objects.create(
            shift=self.shift, family=invited,
            status=ShiftOffer.Status.OFFERED,
            source=ShiftOffer.Source.ORGANIZER)
        plain = self.family("Plain Family")
        self.program.blocked_phone_numbers = [
            plain.members.first().phone]
        self.program.save(update_fields=["blocked_phone_numbers"])
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/members/")
        self.assertEqual(resp.status_code, 200, resp.data)
        rows = {r["family_name"]: r for r in resp.data}
        self.assertEqual(rows["Invited Family"]["pending_invite_count"], 1)
        self.assertEqual(rows["Plain Family"]["pending_invite_count"], 0)
        self.assertTrue(rows["Plain Family"]["is_blocked"])
        self.assertFalse(rows["Invited Family"]["is_blocked"])
        self.assertFalse(rows["Plain Family"]["auto_scheduling_on"])

    def test_bulk_turn_on_requires_attestation(self):
        fam = self.family("Agreed Family")
        resp = self.bulk_on([fam], attested=False)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "attestation_required")
        self.assertFalse(WhatsAppOptIn.objects.filter(
            family=fam, auto_scheduling_enabled=True).exists())

    def test_bulk_turn_on_skips_with_reasons_never_fails_batch(self):
        agreed = self.family("Agreed Family")
        already = self.family("Already Family", optin={
            "status": WhatsAppOptIn.Status.CONFIRMED,
            "auto_scheduling_enabled": True})
        stop = self.family("Stop Family", optin={
            "status": WhatsAppOptIn.Status.OPTED_OUT,
            "source": "inbound_stop"})
        no_shelter = self.family("Unmapped Family", mapped=False)
        blocked = self.family("Blocked Family")
        self.program.blocked_phone_numbers = [
            blocked.members.first().phone]
        self.program.save(update_fields=["blocked_phone_numbers"])
        resp = self.bulk_on(
            [agreed, already, stop, no_shelter, blocked])
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["turned_on_count"], 1)
        self.assertEqual(
            resp.data["turned_on"][0]["family_name"], "Agreed Family")
        reasons = {s["family_name"]: s["reason"]
                   for s in resp.data["skipped"]}
        self.assertEqual(reasons, {
            "Already Family": "already_on",
            "Stop Family": "stop",
            "Unmapped Family": "no_shelter",
            "Blocked Family": "blocked"})
        record = WhatsAppOptIn.objects.get(
            program=self.program, family=agreed)
        self.assertTrue(record.auto_scheduling_enabled)
        event = WhatsAppOptInEvent.objects.filter(
            opt_in=record, to_status="auto").latest("created_at")
        self.assertIn("attested", event.basis)
        # STOP family untouched.
        self.assertFalse(WhatsAppOptIn.objects.get(
            program=self.program, family=stop).auto_scheduling_enabled)

    def test_single_turn_on_stop_family_gets_no_offer(self):
        stop = self.family("Stop Family", optin={
            "status": WhatsAppOptIn.Status.OPTED_OUT,
            "source": "inbound_stop"})
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{stop.id}/whatsapp-opt-in/",
            {"status": "auto", "basis": "Organizer recorded"},
            format="json")
        # Existing single contract: mode recorded, offer suppressed
        # while opted out. Bulk turn-on skips STOP families outright.
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["offer_reason"], "opted_out")
        self.assertFalse(ShiftOffer.objects.filter(
            family=stop).exists())

    def test_bulk_remove_skips_upcoming_and_cancels_invites(self):
        upcoming = self.family("Upcoming Family")
        ShiftOffer.objects.create(
            shift=self.shift, family=upcoming,
            status=ShiftOffer.Status.ACCEPTED)
        invited = self.family("Invited Family")
        offer = ShiftOffer.objects.create(
            shift=self.shift, family=invited,
            status=ShiftOffer.Status.OFFERED,
            source=ShiftOffer.Source.ORGANIZER)
        plain = self.family("Plain Family")
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/bulk-remove/",
            {"family_ids": [str(f.id) for f in
                            (upcoming, invited, plain)]},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["removed_count"], 2)
        self.assertEqual(resp.data["invites_cancelled"], 1)
        self.assertEqual(resp.data["skipped"][0]["reason"],
                         "upcoming_signup")
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.CANCELLED)
        statuses = dict(ProgramMembership.objects.filter(
            program=self.program).values_list("family_id", "status"))
        self.assertEqual(statuses[upcoming.id],
                         ProgramMembership.Status.ACTIVE)
        self.assertEqual(statuses[invited.id],
                         ProgramMembership.Status.REMOVED)

    def test_single_soft_remove_cancels_pending_invites(self):
        fam = self.family("Invited Family")
        offer = ShiftOffer.objects.create(
            shift=self.shift, family=fam,
            status=ShiftOffer.Status.OFFERED,
            source=ShiftOffer.Source.AUTO)
        resp = self.client.delete(
            f"/api/v1/programs/{self.program.slug}/members/{fam.id}/")
        self.assertEqual(resp.status_code, 204, resp.data)
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.CANCELLED)

    def test_bulk_validation(self):
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/bulk-remove/",
            {"family_ids": []}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post(
            f"/api/v1/programs/{self.program.slug}/members/bulk-remove/",
            {"family_ids": ["not-a-uuid"]}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "invalid_family_id")
