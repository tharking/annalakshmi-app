"""Organizer manually records a Signup (Jan 1 2027).
Fictional data only."""
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.families.models import VolunteerHours
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import Photo, ServiceRecord, Shift, ShiftOffer
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family


class ManualSignupRecordTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Manual Shelter", program=self.program,
            city="Fictional", meals_needed=40)
        self.shelter2 = Shelter.objects.create(
            name="Manual Shelter Two", program=self.program,
            city="Fictional", meals_needed=30)
        self.organizer = User.objects.create_user(
            phone="+14255550901", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.host, _ = make_family(
            "Manual Host Family", phone="+14255550902")
        join_program(self.host, self.program)
        self.helper, _ = make_family(
            "Manual Helper Family", phone="+14255550903")
        join_program(self.helper, self.program)
        self.url = f"/api/v1/programs/{self.program.slug}/signups/manual/"

    def auth(self, user):
        from rest_framework.authtoken.models import Token
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")

    def payload(self, days, **extra):
        body = {
            "date": (self.today + timedelta(days=days)).isoformat(),
            "shelters": [{"id": str(self.shelter.id),
                          "meals_needed": 40}],
            "host_family_id": str(self.host.id),
            "notify": False,
        }
        body.update(extra)
        return body

    def test_volunteer_cannot_record(self):
        user = User.objects.create_user(
            phone="+14255550904", name="Volunteer")
        family, _ = make_family(
            "Manual Volunteer Family", phone=user.phone, user=user)
        join_program(family, self.program)
        self.auth(user)
        resp = self.client.post(self.url, self.payload(7), format="json")
        self.assertEqual(resp.status_code, 403, resp.data)

    def test_past_no_pics_pics_needed_credit_hours(self):
        self.auth(self.organizer)
        resp = self.client.post(
            self.url,
            self.payload(-3, contributor_family_ids=[str(self.helper.id)]),
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"],
                         "waiting_for_pics")
        self.assertEqual(resp.data["derived_status"], "Pics needed")
        shift = Shift.objects.get(pk=resp.data["shift_id"])
        self.assertEqual(ServiceRecord.objects.filter(
            shift=shift).count(), 2)
        self.assertTrue(VolunteerHours.objects.filter(
            shift=shift).exists())
        self.assertIn("Recorded manually by organizer", shift.notes)
        self.assertNotIn("555", shift.notes)

    def test_past_with_consented_pic_ready_and_idempotent(self):
        photo = Photo.objects.create(
            image_url="https://example.com/manual.jpg",
            consent_confirmed=True, uploaded_by=self.organizer)
        self.auth(self.organizer)
        body = self.payload(-2, photo_ids=[str(photo.id)])
        resp = self.client.post(self.url, body, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"], "ready_for_post")
        again = self.client.post(self.url, body, format="json")
        self.assertEqual(again.status_code, 201, again.data)
        self.assertEqual(again.data["shift_id"], resp.data["shift_id"])
        self.assertTrue(again.data["reused_existing"])
        self.assertEqual(ServiceRecord.objects.filter(
            family=self.host).count(), 1)
        self.assertEqual(Shift.objects.filter(
            shelter=self.shelter).count(), 1)

    def test_past_no_host_refused(self):
        self.auth(self.organizer)
        body = self.payload(-1)
        del body["host_family_id"]
        resp = self.client.post(self.url, body, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("Pick the host", resp.data["detail"])

    def test_future_confirmed_grouped_and_needs_family(self):
        self.auth(self.organizer)
        resp = self.client.post(
            self.url,
            self.payload(7, shelters=[
                {"id": str(self.shelter.id), "meals_needed": 40},
                {"id": str(self.shelter2.id), "meals_needed": 30}],
                delivery_family_id=str(self.host.id)),
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"], "confirmed")
        self.assertEqual(resp.data["total_meals"], 70)
        primary = Shift.objects.get(pk=resp.data["shift_id"])
        self.assertEqual(primary.linked_shifts.count(), 1)

        body = self.payload(14)
        del body["host_family_id"]
        resp = self.client.post(self.url, body, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"], "unassigned")

    def test_existing_host_conflict(self):
        shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=40)
        assign_family(shift, self.helper, "cook", notify=False)
        self.auth(self.organizer)
        resp = self.client.post(self.url, self.payload(7), format="json")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertIn("Manual Helper Family", resp.data["detail"])

    def test_test_family_hidden_unless_debug(self):
        test_family, _ = make_family(
            "Manual Test Family", phone="+14255550199")
        test_family.is_demo = True
        test_family.save(update_fields=["is_demo"])
        join_program(test_family, self.program)
        self.auth(self.organizer)
        resp = self.client.post(
            self.url,
            self.payload(7, host_family_id=str(test_family.id)),
            format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.organizer.show_test_families = True
        self.organizer.save(update_fields=["show_test_families"])
        resp = self.client.post(
            self.url,
            self.payload(7, host_family_id=str(test_family.id)),
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)

    def test_new_family_inline_and_validation(self):
        self.auth(self.organizer)
        body = self.payload(7)
        del body["host_family_id"]
        body["new_host_family"] = {"name": "Manual New Family"}
        resp = self.client.post(self.url, body, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertTrue(ShiftOffer.objects.filter(
            shift_id=resp.data["shift_id"],
            family__name="Manual New Family",
            status="accepted").exists())
        bad = self.payload(8, shelters=[
            {"id": str(self.shelter.id), "meals_needed": 0}])
        resp = self.client.post(self.url, bad, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
