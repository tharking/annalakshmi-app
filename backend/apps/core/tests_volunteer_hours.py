from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.communications.models import AppNotification
from apps.families.models import FamilyMember, VolunteerHours
from apps.programs.models import ProgramSupervisor
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer

from .tests import join_program, make_family

BASE = "/api/v1/volunteer-hours/"


@override_settings(SECURE_SSL_REDIRECT=False)
class VolunteerHoursTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(phone="+14255550101")
        self.family, self.me = make_family(
            "Maple", phone="+14255550101", user=self.user)
        join_program(self.family)
        self.program = self.family.program_memberships.first().program
        self.child = FamilyMember.objects.create(
            family=self.family, name="Kid", is_minor_override=True)
        self.staff = User.objects.create_user(
            phone="+14255550102", is_staff=True)
        self.other = User.objects.create_user(phone="+14255550103")
        make_family("Cedar", phone="+14255550103", user=self.other)
        self.today = timezone.localdate()

    def post(self, user, path, data=None):
        self.client.force_authenticate(user)
        return self.client.post(BASE + path, data or {}, format="json")

    def get(self, user, path):
        self.client.force_authenticate(user)
        return self.client.get(BASE + path)

    def submit(self, user=None, member=None, **extra):
        data = {"member": str((member or self.me).pk), "date": str(self.today),
                "hours": "2.0", "description": "Cooking", **extra}
        return self.post(user or self.user, "", data)

    def signup(self):
        shelter = Shelter.objects.create(program=self.program, name="Test")
        shift = Shift.objects.create(shelter=shelter, date=self.today)
        ServiceRecord.objects.create(
            family=self.family, shelter=shelter, service_date=self.today,
            shift=shift)
        return shift

    def test_who_can_submit(self):
        self.assertEqual(self.submit().status_code, 201)
        self.assertEqual(self.submit(member=self.child).status_code, 201)
        self.assertEqual(self.submit(self.other).status_code, 403)

    def test_duplicates_and_text_cleanup(self):
        response = self.submit(description="  <b>Food\u202e  run ")
        self.assertEqual(response.data["description"], "b Food run")
        self.assertEqual(self.submit(description="<b>Food run").status_code, 400)

    def test_review_once_by_coordinator(self):
        entry = self.submit().data["id"]
        path = f"{entry}/approve/"
        self.assertEqual(self.post(self.user, path).status_code, 403)
        self.assertEqual(self.post(self.other, path).status_code, 403)
        self.assertEqual(self.post(self.staff, path).status_code, 200)
        self.assertEqual(self.post(self.staff, path).status_code, 400)

    def test_edit_and_withdraw_pending_only(self):
        url = f"{BASE}{self.submit().data['id']}/"
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.client.force_authenticate(self.user)
        self.assertEqual(
            self.client.patch(url, {"hours": "3.0"}).status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_coordinator_is_notified_and_child_name_hidden(self):
        boss = get_user_model().objects.create_user(phone="+14255550104")
        ProgramSupervisor.objects.create(program=self.program, user=boss)
        self.submit(member=self.child)
        note = AppNotification.objects.get(kind="volunteer_hours")
        self.assertEqual(note.recipient_user, boss)
        row = self.get(boss, "pending/").data["results"][0]
        self.assertNotIn("Kid", row["member_name"])

    def test_signup_counts_all_and_replaces_manual(self):
        manual = self.submit().data["id"]
        shift = self.signup()
        rows = VolunteerHours.objects.filter(shift=shift)
        self.assertEqual([r.hours for r in rows], [3, 3])
        self.assertEqual(
            VolunteerHours.objects.get(pk=manual).status, "rejected")
        self.assertEqual(self.submit().status_code, 400)
        ServiceRecord.objects.get(shift=shift).save()
        self.assertEqual(rows.count(), 2)

    def test_only_own_family_unchecks(self):
        shift = self.signup()
        entry = VolunteerHours.objects.get(shift=shift, member=self.child)
        path = f"{entry.pk}/attendance/"
        off = {"attended": False}
        self.assertEqual(
            self.post(self.other, path, off).status_code, 403)
        self.assertEqual(self.post(self.user, path, off).status_code, 200)
        ServiceRecord.objects.get(shift=shift).save()
        entry.refresh_from_db()
        self.assertEqual(entry.status, "rejected")
        self.assertEqual(entry.changes.count(), 1)
        report = self.get(self.user, "report/").data
        totals = {p["name"]: p["total"] for p in report["people"]}
        self.assertEqual(totals["Kid"], 0)

    def test_adjust_needs_reason_and_is_audited(self):
        shift = self.signup()
        entry = VolunteerHours.objects.get(shift=shift, member=self.me)
        path = f"{entry.pk}/adjust/"
        self.assertEqual(
            self.post(self.staff, path, {"hours": "2"}).status_code, 400)
        data = {"hours": "2", "reason": "Left early"}
        self.assertEqual(self.post(self.user, path, data).status_code, 403)
        self.assertEqual(self.post(self.staff, path, data).status_code, 200)
        change = entry.changes.get()
        self.assertEqual((change.old_hours, change.new_hours), (3, 2))
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=self.user, title="Volunteer hours changed").exists())

    def test_blocked_family_cannot_add(self):
        self.program.blocked_phone_numbers = ["+14255550101"]
        self.program.save()
        self.assertEqual(self.submit().status_code, 403)

    def test_signup_attendance_list(self):
        shift = self.signup()
        rows = self.get(self.user, f"signups/?shift={shift.pk}").data["results"]
        self.assertEqual(len(rows[0]["people"]), 2)
        self.assertEqual(
            self.get(self.other, f"signups/?shift={shift.pk}").data["results"],
            [])
        self.assertEqual(
            self.get(self.user, "signups/?shift=abc").data["results"], [])

    def test_host_can_uncheck_other_families_without_child_names(self):
        shift = self.signup()
        host = get_user_model().objects.create_user(phone="+14255550105")
        family, _ = make_family("Birch", phone="+14255550105", user=host)
        ShiftOffer.objects.create(
            shift=shift, family=family, role="cook",
            status=ShiftOffer.Status.ACCEPTED)
        ServiceRecord.objects.create(
            family=family, shelter=shift.shelter, service_date=self.today,
            shift=shift)
        people = self.get(host, f"signups/?shift={shift.pk}").data[
            "results"][0]["people"]
        self.assertNotIn("Kid", [p["name"] for p in people])
        entry = VolunteerHours.objects.get(shift=shift, member=self.child)
        response = self.post(
            host, f"{entry.pk}/attendance/", {"attended": False})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn("Kid", response.data["member_name"])
        report = self.get(self.user, "report/").data
        self.assertEqual(report["family_total"], 3)



    def test_imported_past_service_counts_once_and_unchecks(self):
        shelter = Shelter.objects.create(program=self.program, name="Old")
        record = ServiceRecord.objects.create(
            family=self.family, shelter=shelter, service_date=self.today,
            kind=ServiceRecord.Kind.IMPORTED)
        ServiceRecord.objects.create(
            family=self.family, shelter=shelter, service_date=self.today,
            kind=ServiceRecord.Kind.COOK_DELIVERY)
        rows = VolunteerHours.objects.filter(service_record=record)
        self.assertEqual(rows.count(), 2)
        self.assertEqual([r.hours for r in rows], [3, 3])
        self.assertEqual(self.submit().status_code, 400)
        entry = rows.get(member=self.child)
        path = f"{entry.pk}/attendance/"
        self.assertEqual(self.post(self.other, path, {"attended": False}).status_code, 403)
        self.assertEqual(self.post(self.user, path, {"attended": False}).status_code, 200)
        record.save()
        entry.refresh_from_db()
        self.assertEqual(entry.status, "rejected")
        self.assertEqual(self.post(self.user, path, {"attended": True}).status_code, 200)
        report = self.get(self.user, "report/").data
        self.assertEqual(report["family_total"], 6)
        attendance = self.get(self.user, "signups/").data["results"]
        self.assertEqual(attendance[0]["shelter"], "Old")
        self.assertEqual(len(attendance[0]["people"]), 2)
