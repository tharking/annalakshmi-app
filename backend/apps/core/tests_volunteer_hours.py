from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.communications.models import AppNotification
from apps.families.models import FamilyMember, VolunteerHours
from apps.programs.models import ProgramSupervisor
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord, Shift

from .tests import join_program, make_family


@override_settings(SECURE_SSL_REDIRECT=False)
class VolunteerHoursTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(phone="+14255550101")
        self.family, self.me = make_family("Maple", phone="+14255550101", user=self.user)
        join_program(self.family)
        self.child = FamilyMember.objects.create(
            family=self.family, name="Kid", is_minor_override=True)
        self.staff = User.objects.create_user(
            phone="+14255550102", is_staff=True)
        other = User.objects.create_user(phone="+14255550103")
        make_family("Cedar", phone="+14255550103", user=other)
        self.other = other

    def submit(self, user, member):
        self.client.force_authenticate(user)
        return self.client.post("/api/v1/volunteer-hours/", {
            "member": str(member.pk), "date": "2026-01-04",
            "hours": "2.0", "description": "Cooking"})

    def review(self, user, entry_id):
        self.client.force_authenticate(user)
        return self.client.post(
            f"/api/v1/volunteer-hours/{entry_id}/approve/")

    def test_submit_for_self_and_own_child(self):
        self.assertEqual(self.submit(self.user, self.me).status_code, 201)
        self.assertEqual(self.submit(self.user, self.child).status_code, 201)

    def test_cannot_submit_for_another_family(self):
        self.assertEqual(self.submit(self.other, self.me).status_code, 403)

    def test_only_coordinator_approves_once(self):
        entry = self.submit(self.user, self.me).data["id"]
        self.assertEqual(self.review(self.user, entry).status_code, 403)
        self.assertEqual(self.review(self.other, entry).status_code, 403)
        self.assertEqual(self.review(self.staff, entry).status_code, 200)
        self.assertEqual(self.review(self.staff, entry).status_code, 400)
        self.assertEqual(VolunteerHours.objects.get().status, "approved")

    def test_duplicate_is_blocked(self):
        self.assertEqual(self.submit(self.user, self.me).status_code, 201)
        self.assertEqual(self.submit(self.user, self.me).status_code, 400)
        self.assertEqual(VolunteerHours.objects.count(), 1)

    def test_edit_and_withdraw_pending_only(self):
        entry = self.submit(self.user, self.me).data["id"]
        url = f"/api/v1/volunteer-hours/{entry}/"
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.client.force_authenticate(self.user)
        response = self.client.patch(url, {"hours": "3.0"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.client.delete(url).status_code, 204)
        entry = self.submit(self.user, self.me).data["id"]
        self.review(self.staff, entry)
        self.client.force_authenticate(self.user)
        url = f"/api/v1/volunteer-hours/{entry}/"
        self.assertEqual(self.client.delete(url).status_code, 400)

    def test_coordinator_is_notified(self):
        program = self.family.program_memberships.first().program
        boss = get_user_model().objects.create_user(phone="+14255550104")
        ProgramSupervisor.objects.create(program=program, user=boss)
        self.submit(self.user, self.me)
        note = AppNotification.objects.get(kind="volunteer_hours")
        self.assertEqual(note.recipient_user, boss)

    def test_signup_hours_per_person(self):
        program = self.family.program_memberships.first().program
        shelter = Shelter.objects.create(program=program, name="Test Shelter")
        today = timezone.localdate()
        shift = Shift.objects.create(shelter=shelter, date=today)
        ServiceRecord.objects.create(
            family=self.family, shelter=shelter, service_date=today, shift=shift)
        url = f"/api/v1/volunteer-hours/signups/{shift.pk}/"
        self.client.force_authenticate(self.other)
        response = self.client.post(url, {"member": str(self.me.pk)})
        self.assertEqual(response.status_code, 403)
        self.client.force_authenticate(self.user)
        for member in [self.me, self.child, self.me]:
            self.client.post(url, {"member": str(member.pk)})
        rows = VolunteerHours.objects.filter(shift=shift, status="approved")
        self.assertEqual([r.hours for r in rows], [3, 3])
        entry = rows.get(member=self.me)
        adjust = f"/api/v1/volunteer-hours/{entry.pk}/adjust/"
        self.assertEqual(
            self.client.post(adjust, {"hours": "5"}).status_code, 403)
        self.client.force_authenticate(self.staff)
        self.assertEqual(
            self.client.post(adjust, {"hours": "2"}).status_code, 200)
        self.client.force_authenticate(self.user)
        response = self.client.delete(f"/api/v1/volunteer-hours/{entry.pk}/")
        self.assertEqual(response.status_code, 400)

