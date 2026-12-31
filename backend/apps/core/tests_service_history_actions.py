"""Service history row actions (Kamal, Dec 31 2026).

Every history row carries server-decided next_action + auto
labels: Complete Signup for host/organizer waiting rows, Review
thank-you for organizer Ready rows, nothing for anyone else.
Attribution labels never reach another family's public history.
Fictional data only.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import Shift, ShiftOffer

from .tests import AnnalakshmiAPITestCase, join_program, make_family

_counter = [300]


def make_person(program, family_name):
    _counter[0] += 1
    phone = f"+1425555{_counter[0]:04d}"
    user = User.objects.create_user(phone=phone, name="History Tester")
    family, _member = make_family(family_name, phone=phone, user=user)
    join_program(family, program)
    return user, family


class ServiceHistoryActionTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="History Shelter", program=self.program,
            city="Fictional", meals_needed=50)
        self.organizer = User.objects.create_user(
            phone="+14255550399", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.host_user, self.host = make_person(
            self.program, "History Host Family")
        self.delivery_user, self.delivery = make_person(
            self.program, "History Delivery Family")
        self.contributor_user, self.contributor = make_person(
            self.program, "History Contributor Family")
        self.other_user, self.other = make_person(
            self.program, "History Other Family")

        # Waiting: past, host + delivery assigned, no pics yet.
        self.waiting = self._shift(
            days=3, status=Shift.Status.ASSIGNED)
        self._offer(self.waiting, self.host, "cook")
        self._offer(self.waiting, self.delivery, "delivery")
        self._offer(self.waiting, self.contributor, "contributor")

        # Ready, auto-completed by app, no pics (text thank-you).
        self.ready = self._shift(
            days=10, status=Shift.Status.READY_FOR_POST,
            completion_source="app",
            completion_at=timezone.now())
        self._offer(self.ready, self.host, "cook",
                    status="completed")
        self._offer(self.ready, self.delivery, "delivery",
                    status="completed")

        # Auto-cancelled: no family signed up.
        self.auto_cancelled = self._shift(
            days=17, status=Shift.Status.CANCELLED,
            cancel_reason="no_host_found",
            cancellation_source="app", cancelled_at=timezone.now())

        # Completed by host.
        self.completed = self._shift(
            days=24, status=Shift.Status.COMPLETED,
            completion_source="host",
            completion_at=timezone.now())
        self._offer(self.completed, self.host, "cook",
                    status="completed")

        self.family_url = (
            f"/api/v1/families/{self.host.id}/detail/"
            f"?program={self.program.slug}")
        self.shelter_url = (
            f"/api/v1/shelters/{self.shelter.id}/detail/")

    def _shift(self, days, **kwargs):
        return Shift.objects.create(
            shelter=self.shelter,
            date=self.today - timedelta(days=days),
            meals_needed=50, **kwargs)

    def _offer(self, shift, family, role, status="accepted"):
        return ShiftOffer.objects.create(
            shift=shift, family=family, role=role, status=status)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")

    def family_row(self, shift):
        resp = self.client.get(self.family_url)
        self.assertEqual(resp.status_code, 200, resp.data)
        rows = (resp.data["history"]["past"]
                + resp.data["history"]["upcoming"])
        return next(r for r in rows
                    if r["shift_id"] == str(shift.id))

    def shelter_row(self, shift):
        resp = self.client.get(self.shelter_url)
        self.assertEqual(resp.status_code, 200, resp.data)
        rows = resp.data["past"] + resp.data["upcoming"]
        return next(r for r in rows
                    if r["shift_id"] == str(shift.id))

    def test_host_family_history_complete_and_labels(self):
        self.auth(self.host_user)
        waiting = self.family_row(self.waiting)
        self.assertEqual(waiting["next_action"], "complete_signup")
        self.assertEqual(waiting["lifecycle_label"], "Pics needed")
        self.assertEqual(waiting["consented_photo_count"], 0)
        ready = self.family_row(self.ready)
        # Host waits for the organizer thank-you; no button.
        self.assertIsNone(ready["next_action"])
        self.assertIn("Auto-completed by app",
                      ready["completion_label"])
        self.assertTrue(ready["thank_you_no_pics"])
        completed = self.family_row(self.completed)
        self.assertIsNone(completed["next_action"])
        self.assertEqual(completed["completion_label"],
                         "Completed by host")

    def test_organizer_family_history_review_thank_you(self):
        self.auth(self.organizer)
        self.assertEqual(
            self.family_row(self.waiting)["next_action"],
            "complete_signup")
        ready = self.family_row(self.ready)
        self.assertEqual(ready["next_action"], "review_thank_you")
        self.assertTrue(ready["thank_you_no_pics"])

    def test_contributor_never_gets_complete(self):
        self.auth(self.contributor_user)
        url = (f"/api/v1/families/{self.contributor.id}/detail/"
               f"?program={self.program.slug}")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, resp.data)
        row = next(r for r in resp.data["history"]["past"]
                   if r["shift_id"] == str(self.waiting.id))
        self.assertIsNone(row["next_action"])

    def test_public_family_history_no_attribution_no_action(self):
        self.auth(self.other_user)
        ready = self.family_row(self.ready)
        self.assertIsNone(ready["next_action"])
        self.assertIsNone(ready["completion_label"])
        completed = self.family_row(self.completed)
        self.assertIsNone(completed["completion_label"])

    def test_shelter_history_actions_and_auto_cancelled(self):
        self.auth(self.organizer)
        self.assertEqual(
            self.shelter_row(self.ready)["next_action"],
            "review_thank_you")
        cancelled = self.shelter_row(self.auto_cancelled)
        self.assertIsNone(cancelled["next_action"])
        self.assertIn("Auto-cancelled by app",
                      cancelled["cancellation_label"])
        self.assertIn("No family signed up",
                      cancelled["cancellation_label"])

        self.auth(self.host_user)
        self.assertEqual(
            self.shelter_row(self.waiting)["next_action"],
            "complete_signup")

        # Another volunteer: plain chip, no attribution/action.
        self.auth(self.other_user)
        ready = self.shelter_row(self.ready)
        self.assertIsNone(ready["next_action"])
        self.assertIsNone(ready["completion_label"])
        cancelled = self.shelter_row(self.auto_cancelled)
        self.assertIsNone(cancelled["cancellation_label"])

    def test_my_history_next_action_host_only(self):
        self.auth(self.host_user)
        resp = self.client.get("/api/v1/me/history/")
        self.assertEqual(resp.status_code, 200, resp.data)
        offers = resp.data["programs"][0]["past_shifts"]
        waiting = next(o for o in offers
                       if o["shift"]["id"] == str(self.waiting.id))
        self.assertEqual(waiting["shift"]["next_action"],
                         "complete_signup")
        ready = next(o for o in offers
                     if o["shift"]["id"] == str(self.ready.id))
        self.assertIsNone(ready["shift"]["next_action"])
        self.assertIn("Auto-completed by app",
                      ready["shift"]["completion_label"])

        self.auth(self.contributor_user)
        resp = self.client.get("/api/v1/me/history/")
        offers = resp.data["programs"][0]["past_shifts"]
        waiting = next(o for o in offers
                       if o["shift"]["id"] == str(self.waiting.id))
        self.assertIsNone(waiting["shift"]["next_action"])

    def test_organizer_volunteer_history_review(self):
        self.auth(self.organizer)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}"
            f"/members/{self.host.id}/history/")
        self.assertEqual(resp.status_code, 200, resp.data)
        offers = resp.data["past_shifts"]
        ready = next(o for o in offers
                     if o["shift"]["id"] == str(self.ready.id))
        self.assertEqual(ready["shift"]["next_action"],
                         "review_thank_you")
        waiting = next(o for o in offers
                       if o["shift"]["id"] == str(self.waiting.id))
        self.assertEqual(waiting["shift"]["next_action"],
                         "complete_signup")
