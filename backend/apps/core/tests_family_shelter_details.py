"""Family + Shelter detail landings: server-gated visibility.

Fictional data only. The public family payload must never carry
phone/address/handles/ZIP/pending/minors; shelter contact is
team + organizers only; notifications/privacy are own-family only.
"""
import json
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.families.models import Consent, FamilyMember
from apps.programs.models import (
    Program,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shifts.models import Photo, ServiceRecord, Shift, ShiftOffer

from .tests import AnnalakshmiAPITestCase, join_program, make_family

_counter = [100]


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


def make_person(program, family_name, join=True):
    _counter[0] += 1
    phone = f"+1425555{_counter[0]:04d}"
    user = User.objects.create_user(phone=phone, name="Detail Tester")
    family, member = make_family(family_name, phone=phone, user=user)
    if join:
        join_program(family, program)
    return user, family, member


class DetailBase(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Detail Shelter", program=self.program,
            meals_needed=40, city="Bothell", area="North",
            address="9 Shelter Way", notes="Ring the bell",
            contact_name="Shelter Contact",
            contact_phone="+14255550199",
            latitude=47.7, longitude=-122.2)
        self.user, self.family, self.member = make_person(
            self.program, "River Family")
        self.family.home_zip = "98012"
        self.family.zelle_handle = "river-zelle"
        self.family.venmo_handle = "river-venmo"
        self.family.paypal_handle = "river-paypal"
        self.family.save()
        self.spouse = FamilyMember.objects.create(
            family=self.family, name="Robin River",
            relationship="spouse", phone="+14255550191")
        self.hidden = FamilyMember.objects.create(
            family=self.family, name="Hidden River",
            relationship="other", phone="+14255550192")
        Consent.objects.create(
            member=self.hidden, kind=Consent.Kind.HIDE_PHONE,
            granted=True)
        self.untagged = FamilyMember.objects.create(
            family=self.family, name="Untagged River",
            relationship="other", phone="+14255550193")
        Consent.objects.create(
            member=self.untagged, kind=Consent.Kind.NO_TAGGING,
            granted=True)
        self.child = FamilyMember.objects.create(
            family=self.family, name="Child River",
            relationship="child", is_minor_override=True)
        ShelterVolunteer.objects.create(
            shelter=self.shelter, family=self.family, is_active=True)
        self.other_user, self.other_family, _ = make_person(
            self.program, "Meadow Family")
        self.organizer = User.objects.create_user(
            phone="+14255550190", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        today = timezone.localdate()
        self.past = Shift.objects.create(
            shelter=self.shelter, date=today - timedelta(days=7),
            status=Shift.Status.COMPLETED)
        ShiftOffer.objects.create(
            shift=self.past, family=self.family, role="cook",
            status="completed")
        ServiceRecord.objects.create(
            family=self.family, shelter=self.shelter, shift=self.past,
            service_date=self.past.date, meals_served=40)
        Photo.objects.create(
            shift=self.past, image_url="https://example.test/p.jpg",
            consent_confirmed=True, caption="Consented")
        Photo.objects.create(
            shift=self.past, image_url="https://example.test/q.jpg",
            consent_confirmed=False, caption="Not consented")
        self.upcoming = Shift.objects.create(
            shelter=self.shelter, date=today + timedelta(days=7))
        ShiftOffer.objects.create(
            shift=self.upcoming, family=self.family, role="cook",
            status="accepted")
        self.pending_shift = Shift.objects.create(
            shelter=self.shelter, date=today + timedelta(days=14))
        ShiftOffer.objects.create(
            shift=self.pending_shift, family=self.family, role="cook",
            status="offered", source="auto")
        self.family_url = (
            f"/api/v1/families/{self.family.id}/detail/"
            f"?program={self.program.slug}")
        self.shelter_url = f"/api/v1/shelters/{self.shelter.id}/detail/"


class FamilyDetailTests(DetailBase):
    def test_self_sees_everything_including_privacy(self):
        auth(self.client, self.user)
        resp = self.client.get(self.family_url)
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertEqual(data["viewer"], "self")
        self.assertEqual(data["details"]["home_zip"], "98012")
        self.assertEqual(data["details"]["zelle_handle"], "river-zelle")
        self.assertIn("notifications_privacy", data)
        self.assertIn("auto_scheduling", data)
        self.assertEqual(data["invites"]["pending_count"], 1)
        self.assertTrue(data["permissions"]["can_edit_members"])
        names = [m["name"] for m in data["members"]]
        self.assertIn("Child River", names)

    def test_organizer_edits_but_no_privacy(self):
        auth(self.client, self.organizer)
        resp = self.client.get(self.family_url)
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertEqual(data["viewer"], "organizer")
        self.assertNotIn("notifications_privacy", data)
        self.assertEqual(data["details"]["home_address"],
                         "1 Private Ln")
        self.assertTrue(
            data["permissions"]["can_merge_remove_delete"])
        self.assertFalse(
            data["permissions"]["can_view_notifications_privacy"])
        # Organizer PATCH details works; privacy fields refused.
        resp = self.client.patch(
            self.family_url, {"home_zip": "98011"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["details"]["home_zip"], "98011")
        resp = self.client.patch(
            self.family_url, {"hide_phone": True}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_other_volunteer_public_payload_is_gated(self):
        auth(self.client, self.other_user)
        resp = self.client.get(self.family_url)
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertEqual(data["viewer"], "volunteer")
        for key in ("details", "auto_scheduling", "invites",
                    "notifications_privacy"):
            self.assertNotIn(key, data)
        blob = json.dumps(data, default=str)
        for secret in ("98012", "river-zelle", "river-venmo",
                       "river-paypal", "1 Private Ln", "+1425555",
                       "Child River", "Hidden River",
                       "Untagged River", "Not consented",
                       "example.test/q.jpg"):
            self.assertNotIn(secret, blob)
        names = [m["name"] for m in data["members"]]
        self.assertIn("Robin River", names)
        self.assertEqual(data["stats"]["meals_credited"], 40)
        self.assertEqual(len(data["history"]["upcoming"]), 1)
        self.assertEqual(len(data["history"]["photos"]), 1)
        self.assertFalse(data["permissions"]["can_edit_details"])
        # Read-only: PATCH refused.
        resp = self.client.patch(
            self.family_url, {"name": "Nope Family"}, format="json")
        self.assertEqual(resp.status_code, 403)

    def test_cross_program_and_anonymous_are_invisible(self):
        self.assertEqual(self.client.get(self.family_url).status_code,
                         401)
        other_program = Program.objects.create(
            name="Far Program", slug="far-program")
        far_user, _fam, _m = make_person(other_program, "Far Family")
        auth(self.client, far_user)
        self.assertEqual(self.client.get(self.family_url).status_code,
                         404)
        self.assertEqual(self.client.get(self.shelter_url).status_code,
                         404)


class ShelterDetailTests(DetailBase):
    def test_volunteer_sees_landing_without_contact_or_issues(self):
        auth(self.client, self.other_user)
        resp = self.client.get(self.shelter_url)
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertEqual(data["name"], "Detail Shelter")
        self.assertEqual(data["address"], "9 Shelter Way")
        self.assertNotIn("contact", data)
        self.assertNotIn("issues", data)
        self.assertNotIn("+14255550199",
                         json.dumps(data, default=str))
        self.assertEqual(len(data["upcoming"]), 2)
        self.assertEqual(data["upcoming"][0]["needs"], ["delivery"])
        self.assertEqual(
            data["upcoming"][0]["host_family"]["id"],
            str(self.family.id))
        rotation_names = [r["name"] for r in data["rotation"]]
        self.assertIn("River Family", rotation_names)
        self.assertNotIn("primary_phone", data["rotation"][0])
        self.assertEqual(len(data["photos"]), 1)
        self.assertFalse(data["joined"])

    def test_team_and_organizer_see_contact(self):
        auth(self.client, self.user)
        resp = self.client.get(self.shelter_url)
        self.assertEqual(resp.data["viewer"], "team")
        self.assertEqual(resp.data["contact"]["phone"],
                         "+14255550199")
        self.assertTrue(resp.data["joined"])
        auth(self.client, self.organizer)
        resp = self.client.get(self.shelter_url)
        self.assertEqual(resp.data["viewer"], "organizer")
        self.assertIn("contact", resp.data)
        self.assertIn("issues", resp.data)
        self.assertTrue(resp.data["permissions"]["can_edit"])
        self.assertIn("primary_phone", resp.data["rotation"][0])

    def test_closed_shelter_status_and_no_asks(self):
        self.shelter.is_active = False
        self.shelter.save(update_fields=["is_active"])
        auth(self.client, self.organizer)
        resp = self.client.get(self.shelter_url)
        self.assertEqual(resp.data["status_label"], "Closed")
        self.assertEqual(resp.data["issues"][0]["section"], "closure")
        blob = json.dumps(resp.data, default=str).lower()
        self.assertNotIn("asks to serve", blob)
        self.assertNotIn("ask_to_serve", blob)
