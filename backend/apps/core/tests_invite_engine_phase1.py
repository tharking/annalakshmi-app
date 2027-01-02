"""Invite engine Phase 1: contributor role, invite record,
clubbing on first join, pending invites survive, never re-invite.
Fictional data only."""
from datetime import timedelta

from apps.accounts.models import User
from apps.shifts.models import Shift, ShiftOffer
from apps.shifts.services import (
    accept_offer,
    confirm_self_signup,
    contributor_count,
    create_invite,
    decline_offer,
    has_terminal_invite,
    slot_family,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family
from .tests_shelter_grouping import ShelterGroupingBase


class InviteEnginePhase1Tests(ShelterGroupingBase, AnnalakshmiAPITestCase):
    def make(self, name, phone):
        user = User.objects.create_user(phone=phone, name=name)
        family, _ = make_family(name, phone=phone, user=user)
        join_program(family, self.program)
        return user, family

    def test_host_first_join_clubs_and_contributor_can_still_join(self):
        base = self.shifts["Base Shelter"]
        confirm_self_signup(base, self.host, "cook")
        confirm_self_signup(base, self.other, "contributor")
        near = Shift.objects.get(pk=self.shifts["Near Shelter"].pk)
        self.assertEqual(near.primary_shift_id, base.id)
        self.assertEqual(contributor_count(base), 1)
        offer = ShiftOffer.objects.get(
            shift=base, family=self.other, status="accepted")
        self.assertEqual(offer.source, "manual")
        self.assertEqual(offer.accepted_role, "contributor")
        self.assertEqual(slot_family(base, "cook"), self.host)
        self.assertEqual(contributor_count(base), 1)

    def test_contributor_unlimited(self):
        base = self.shifts["Base Shelter"]
        confirm_self_signup(base, self.host, "cook")
        for i in range(8):
            _u, fam = self.make(f"Helper {chr(65+i)} Family",
                                f"+142555504{i:02d}")
            confirm_self_signup(base, fam, "contributor")
        _u, ninth = self.make("Helper Z Family", "+14255550499")
        confirm_self_signup(base, ninth, "contributor")
        self.assertEqual(contributor_count(base), 9)

    def test_pending_invite_survives_clubbing(self):
        near = self.shifts["Near Shelter"]
        invite = create_invite(near, self.other,
                               source=ShiftOffer.Source.ORGANIZER,
                               invited_by=self.organizer)
        self.assertIsNotNone(invite.expires_at)
        self.assertEqual(invite.source, "organizer")
        confirm_self_signup(self.shifts["Base Shelter"], self.host, "cook")
        invite.refresh_from_db()
        self.assertEqual(invite.status, ShiftOffer.Status.OFFERED)
        self.assertEqual(invite.shift_id, self.shifts["Base Shelter"].id)
        # Other invitee can still accept as contributor.
        accept_offer(invite, role="contributor")
        self.assertEqual(contributor_count(self.shifts["Base Shelter"]), 1)

    def test_never_reinvite_after_skip(self):
        base = self.shifts["Base Shelter"]
        invite = create_invite(base, self.other)
        decline_offer(invite, reason="skip")
        invite.refresh_from_db()
        self.assertEqual(invite.terminal_reason, "skipped")
        self.assertTrue(has_terminal_invite(self.other, base))
        self.assertIsNone(create_invite(base, self.other))
        # Manual self-signup remains the family's own choice
        # (host first: no contributor join before a host).
        confirm_self_signup(base, self.other, "cook_delivery")
        self.assertEqual(slot_family(base, "cook"), self.other)

    def test_invite_accept_role_picker_first_host_wins(self):
        base = self.shifts["Base Shelter"]
        first = create_invite(base, self.host)
        second = create_invite(base, self.other)
        accept_offer(first, role="cook")
        with self.assertRaises(ValueError):
            accept_offer(second, role="cook")
        accept_offer(second, role="delivery")
        self.assertEqual(slot_family(base, "delivery"), self.other)

    def test_alternate_date_terminal_and_instant(self):
        base = self.shifts["Base Shelter"]
        alt_date = self.date + timedelta(days=7)
        alt = Shift.objects.create(shelter=self.base, date=alt_date,
                                   meals_needed=40)
        invite = create_invite(base, self.other)
        self.auth(self.other_user)
        resp = self.client.post(
            f"/api/v1/offers/{invite.id}/choose-alternate/",
            {"shift_id": str(alt.id), "role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        invite.refresh_from_db()
        self.assertEqual(invite.terminal_reason, "alternate_taken")
        self.assertTrue(has_terminal_invite(self.other, base))
        self.assertEqual(slot_family(alt, "cook"), self.other)

    def test_apply_contributor_api(self):
        base = self.shifts["Base Shelter"]
        confirm_self_signup(base, self.host, "cook")
        self.auth(self.other_user)
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/apply/",
            {"role": "contributor"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(contributor_count(base), 1)
        # Second ask: already on team.
        resp = self.client.post(
            f"/api/v1/shifts/{base.id}/apply/",
            {"role": "delivery"}, format="json")
        self.assertEqual(resp.status_code, 409)
