"""Batch A regressions (issues #138, #140, #142).

#138 two families accepting the host role at once: first keeps the
spot, second is told the role is filled (never silently displaced).
#140 a confirmed contributor swap releases the original family,
including when the Signup is already at the contributor cap.
#142 accepting a past Signup is refused on every path, and the
WhatsApp handler reports it distinctly from a blocked number.

Fictional data only.
"""
import threading
from datetime import timedelta

from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from apps.accounts.models import User
from apps.communications.inbound import handle_button_payload
from apps.communications.models import NotificationLog
from apps.communications.providers import button_payload
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import ReplacementRequest, Shift, ShiftOffer
from apps.shifts.services import (
    accept_offer,
    assign_family,
    confirm_replacement,
    contributor_count,
    contributor_families,
    create_invite,
    request_replacement,
    slot_family,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class BatchABase:
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Batch Shelter", program=self.program, meals_needed=30)
        self.date = timezone.localdate() + timedelta(days=14)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.date, meals_needed=30)
        self._phone_seq = 0

    def make(self, name):
        self._phone_seq += 1
        phone = f"+142555507{self._phone_seq:02d}"
        user = User.objects.create_user(phone=phone, name=name)
        family, _member = make_family(name, phone=phone, user=user)
        join_program(family, self.program)
        return user, family


class AcceptOfferFixTests(BatchABase, AnnalakshmiAPITestCase):
    def test_second_host_accept_is_refused_and_first_keeps_spot(self):
        _u, first_family = self.make("First Host Family")
        _u, second_family = self.make("Second Host Family")
        first = create_invite(self.shift, first_family)
        second = create_invite(self.shift, second_family)
        accept_offer(first, role="cook", group_nearby=False)
        with self.assertRaises(ValueError) as ctx:
            accept_offer(second, role="cook", group_nearby=False)
        self.assertEqual(getattr(ctx.exception, "code", ""), "role_filled")
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, ShiftOffer.Status.ACCEPTED)
        self.assertEqual(second.status, ShiftOffer.Status.OFFERED)
        self.assertEqual(slot_family(self.shift, "cook"), first_family)

    def test_accept_past_signup_refused_in_service(self):
        _u, family = self.make("Past Family")
        past = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() - timedelta(days=7),
            meals_needed=30)
        offer = ShiftOffer.objects.create(
            shift=past, family=family, role="cook")
        with self.assertRaises(ValueError) as ctx:
            accept_offer(offer, group_nearby=False)
        self.assertEqual(getattr(ctx.exception, "code", ""), "signup_passed")
        offer.refresh_from_db()
        past.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.OFFERED)
        self.assertNotEqual(past.status, Shift.Status.ASSIGNED)

    def test_whatsapp_accept_past_signup_distinct_reply(self):
        user, family = self.make("WhatsApp Past Family")
        past = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() - timedelta(days=7),
            meals_needed=30)
        offer = ShiftOffer.objects.create(
            shift=past, family=family, role="cook")
        result = handle_button_payload(
            user.phone, button_payload("offer", "accept", offer.id))
        self.assertEqual(result["action"], "offer_signup_passed")
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.OFFERED)
        # The family is told why, not silently confirmed or blocked.
        bodies = list(NotificationLog.objects.filter(
            phone=user.phone).values_list("body", flat=True))
        self.assertTrue(
            any("has passed" in body for body in bodies), bodies)
        self.assertFalse(
            any("is confirmed" in body for body in bodies), bodies)

    def test_whatsapp_accept_filled_role_distinct_reply(self):
        _u, host_family = self.make("Filled Host Family")
        user, family = self.make("Late Family")
        assign_family(self.shift, host_family, "cook", notify=False,
                      group_nearby=False)
        offer = ShiftOffer.objects.create(
            shift=self.shift, family=family, role="cook")
        result = handle_button_payload(
            user.phone, button_payload("offer", "accept", offer.id))
        self.assertEqual(result["action"], "offer_role_filled")
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.OFFERED)
        self.assertEqual(slot_family(self.shift, "cook"), host_family)
        bodies = list(NotificationLog.objects.filter(
            phone=user.phone).values_list("body", flat=True))
        self.assertTrue(
            any("already filled" in body for body in bodies), bodies)


class ContributorSwapFixTests(BatchABase, AnnalakshmiAPITestCase):
    def _claimed_contributor_swap(self, original, claimant):
        offer = ShiftOffer.objects.get(
            shift=self.shift, family=original, status="accepted",
            role="contributor")
        req = request_replacement(offer)
        req.claimed_by_family = claimant
        req.claimed_at = timezone.now()
        req.status = ReplacementRequest.Status.CLAIMED
        req.save(update_fields=["claimed_by_family", "claimed_at",
                                "status", "updated_at"])
        return req

    def test_contributor_swap_releases_original(self):
        _u, host = self.make("Swap Host Family")
        _u, original = self.make("Original Contributor Family")
        _u, claimant = self.make("Claimant Family")
        assign_family(self.shift, host, "cook", notify=False,
                      group_nearby=False)
        assign_family(self.shift, original, "contributor", notify=False,
                      group_nearby=False)
        req = self._claimed_contributor_swap(original, claimant)
        confirm_replacement(req)
        self.assertEqual(contributor_families(self.shift), [claimant])
        self.assertEqual(contributor_count(self.shift), 1)
        self.assertFalse(ShiftOffer.objects.filter(
            shift=self.shift, family=original,
            status="accepted").exists())

    def test_contributor_swap_at_cap_releases_before_adding(self):
        _u, host = self.make("Cap Host Family")
        assign_family(self.shift, host, "cook", notify=False,
                      group_nearby=False)
        contributors = []
        for letter in "ABCDEFGH":
            _u, fam = self.make(f"Cap Helper {letter} Family")
            assign_family(self.shift, fam, "contributor", notify=False,
                          group_nearby=False)
            contributors.append(fam)
        self.assertEqual(contributor_count(self.shift), 8)
        _u, claimant = self.make("Cap Claimant Family")
        original = contributors[0]
        req = self._claimed_contributor_swap(original, claimant)
        confirm_replacement(req)
        families = contributor_families(self.shift)
        self.assertEqual(len(families), 8)
        self.assertIn(claimant, families)
        self.assertNotIn(original, families)


@skipUnlessDBFeature("has_select_for_update")
class AcceptOfferRaceTests(BatchABase, TransactionTestCase):
    """Real parallel accepts (Postgres CI): exactly one host wins."""

    def test_parallel_host_accepts_only_one_confirmed(self):
        if connection.vendor != "postgresql":
            self.skipTest("row locks need Postgres")
        _u, family_a = self.make("Race Family A")
        _u, family_b = self.make("Race Family B")
        offer_a = create_invite(self.shift, family_a)
        offer_b = create_invite(self.shift, family_b)
        barrier = threading.Barrier(2)
        outcomes = {}

        def attempt(key, offer_id):
            try:
                barrier.wait(timeout=10)
                offer = ShiftOffer.objects.get(pk=offer_id)
                accept_offer(offer, role="cook", group_nearby=False)
                outcomes[key] = "accepted"
            except ValueError as exc:
                outcomes[key] = getattr(exc, "code", "error")
            finally:
                connection.close()

        threads = [
            threading.Thread(target=attempt, args=("a", offer_a.id)),
            threading.Thread(target=attempt, args=("b", offer_b.id)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(sorted(outcomes.values()),
                         ["accepted", "role_filled"], outcomes)
        accepted = ShiftOffer.objects.filter(
            shift=self.shift, status="accepted", role="cook")
        self.assertEqual(accepted.count(), 1)
        loser = ShiftOffer.objects.exclude(
            pk=accepted.get().pk).get(
                shift=self.shift, family__in=[family_a, family_b])
        self.assertEqual(loser.status, ShiftOffer.Status.OFFERED)
