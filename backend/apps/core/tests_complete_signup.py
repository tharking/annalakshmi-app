"""Complete Signup one-action + day-8 auto-complete (Dec 30 2026).
Fictional data only."""
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.families.models import FamilyMember, VolunteerHours
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import (
    DeliveryRun,
    Photo,
    ServiceRecord,
    Shift,
    ShiftOffer,
    SupplyClaim,
)
from apps.shifts.services import (
    assign_family,
    auto_cancel_past_unfilled,
    auto_complete_past_signups,
    complete_signup,
    sunday_post_caption,
    undo_auto_completion,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class CompleteSignupTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Complete Shelter", program=self.program,
            city="Fictional", meals_needed=50)
        self.organizer = User.objects.create_user(
            phone="+14255550801", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.host_user = User.objects.create_user(
            phone="+14255550802", name="Host")
        self.host, self.host_member = make_family(
            "Complete Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.extra_member = FamilyMember.objects.create(
            family=self.host, name="Complete Host Partner",
            relationship="spouse")

    def auth(self, user):
        from rest_framework.authtoken.models import Token
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")

    def past(self, days=3, shelter=None):
        shift = Shift.objects.create(
            shelter=shelter or self.shelter,
            date=self.today - timedelta(days=days),
            meals_needed=50)
        assign_family(shift, self.host, "cook", notify=False)
        return shift

    def test_host_complete_defaults_ready_for_post(self):
        shift = self.past()
        Photo.objects.create(
            shift=shift, image_url="https://example.com/p.jpg",
            consent_confirmed=True, uploaded_by=self.host_user)
        SupplyClaim.objects.create(
            shift=shift, line_key="trays", family=self.host,
            status=SupplyClaim.Status.CLAIMED)
        pending = ShiftOffer.objects.create(
            shift=shift, family=self.host,
            status=ShiftOffer.Status.OFFERED, role="delivery")
        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/complete/",
            {"absent_member_ids": [str(self.extra_member.id)]},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"],
                         "ready_for_post")
        self.assertEqual(resp.data["completion_source"], "host")
        self.assertEqual(resp.data["completion_label"],
                         "Completed by host")
        shift.refresh_from_db()
        self.assertEqual(shift.menu_mode, "outside_app")
        self.assertEqual(shift.host_meals_count, 50)
        self.assertEqual(
            SupplyClaim.objects.get(shift=shift).status,
            "closed_host_provided")
        pending.refresh_from_db()
        self.assertEqual(pending.status, ShiftOffer.Status.EXPIRED)
        run = DeliveryRun.objects.get(shift=shift)
        self.assertEqual(run.family, self.host)
        self.assertEqual(ServiceRecord.objects.filter(
            shift=shift, family=self.host).count(), 1)
        self.assertEqual(VolunteerHours.objects.get(
            member=self.extra_member, shift=shift).status,
            VolunteerHours.Status.REJECTED)
        self.assertEqual(VolunteerHours.objects.get(
            member=self.host_member, shift=shift).status,
            VolunteerHours.Status.APPROVED)
        again = complete_signup(shift, actor=self.organizer,
                                source="organizer")
        self.assertEqual(again.completion_source, "host")
        self.assertEqual(ServiceRecord.objects.filter(
            shift=shift, family=self.host).count(), 1)

    def test_host_complete_without_consented_pics_not_blocked(self):
        shift = self.past()
        Photo.objects.create(
            shift=shift, image_url="https://example.com/p.jpg",
            consent_confirmed=False, uploaded_by=self.host_user)
        self.auth(self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/complete/", {},
            format="json")
        # Pics never block: closes Completed, no thank-you queue.
        self.assertEqual(resp.status_code, 200, resp.data)
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.COMPLETED)

    def test_contributor_cannot_complete(self):
        shift = self.past()
        other_user = User.objects.create_user(
            phone="+14255550803", name="Other")
        other, _ = make_family(
            "Other Family", phone=other_user.phone, user=other_user)
        join_program(other, self.program)
        assign_family(shift, other, "contributor", notify=False)
        self.auth(other_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/complete/", {},
            format="json")
        self.assertEqual(resp.status_code, 403)

    def test_auto_close_no_pics_completed_no_queue(self):
        shift = self.past(days=8)
        dry = auto_complete_past_signups(
            today=self.today, dry_run=True)
        self.assertEqual(dry["completed"], [str(shift.id)])
        shift.refresh_from_db()
        self.assertNotEqual(shift.status, Shift.Status.READY_FOR_POST)
        result = auto_complete_past_signups(today=self.today)
        self.assertEqual(result["completed"], [str(shift.id)])
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.COMPLETED)
        self.assertEqual(shift.completion_source, "app")
        self.assertIn("Auto-completed by app",
                      shift.completion_label)
        self.assertTrue(ServiceRecord.objects.filter(
            shift=shift, family=self.host).exists())
        caption = sunday_post_caption(shift)
        self.assertIn("Complete Host Family", caption)
        self.assertIn("Complete Shelter", caption)
        self.assertNotIn("a fresh meal", caption)
        self.assertEqual(auto_complete_past_signups(
            today=self.today)["completed"], [])
        self.auth(self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertFalse(resp.data["thank_you_no_pics"])
        self.assertIn("Auto-completed by app",
                      resp.data["completion_label"])

    def test_day8_no_host_auto_cancels_not_completes(self):
        shift = Shift.objects.create(
            shelter=self.shelter,
            date=self.today - timedelta(days=9), meals_needed=50)
        self.assertEqual(auto_complete_past_signups(
            today=self.today)["completed"], [])
        result = auto_cancel_past_unfilled(today=self.today)
        self.assertEqual(result["cancelled"], [str(shift.id)])
        shift.refresh_from_db()
        self.assertEqual(shift.cancellation_source, "app")
        self.assertIn("Auto-cancelled by app",
                      shift.cancellation_label)
        self.assertIn("No family signed up",
                      shift.cancellation_label)

    def test_host_only_never_auto_cancels(self):
        shift = self.past(days=9)
        result = auto_cancel_past_unfilled(today=self.today)
        self.assertEqual(result["cancelled"], [])
        shift.refresh_from_db()
        self.assertNotEqual(shift.status, Shift.Status.CANCELLED)

    def test_undo_auto_completion_reverses_credit_hours(self):
        shift = self.past(days=9)
        auto_complete_past_signups(today=self.today)
        self.assertTrue(VolunteerHours.objects.filter(
            shift=shift).exists())
        undo_auto_completion(shift, actor=self.organizer)
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.WAITING_FOR_PICS)
        self.assertEqual(shift.completion_source, "")
        self.assertFalse(ServiceRecord.objects.filter(
            shift=shift).exists())
        self.assertFalse(VolunteerHours.objects.filter(
            shift=shift,
            status=VolunteerHours.Status.APPROVED).exists())
        self.assertIn("undo_auto_completion", shift.notes)

    def test_future_signup_cannot_complete(self):
        shift = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=7), meals_needed=50)
        assign_family(shift, self.host, "cook", notify=False)
        with self.assertRaises(ValueError):
            complete_signup(shift, actor=self.host_user,
                            source="host")
