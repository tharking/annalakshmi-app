"""3-ring privacy role matrix (Kamal, Dec 31 2026).

Spec: docs/privacy.md (3-ring contract). Rings: 1 Volunteers (signed in, not on
the Signup), 2 Signup team & family, 3 Organizers; before
sign-in only a nameless invite teaser. Fictional data only.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.families.models import Consent, FamilyMember
from apps.programs.models import Program, ProgramSupervisor
from apps.shelters.models import Shelter, ShelterVolunteer
from apps.shifts import invite_links
from apps.shifts.models import Photo, Shift, ShiftOffer
from apps.shifts.services import assign_family, sunday_post_caption

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class PrivacyRingsMatrixTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Privacy Program", slug="privacy-program",
            brand_name="Annalakshmi")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", slug="porchlight",
            city="Bellevue", area="Bellevue", meals_needed=30,
            address="1 Shelter Way", notes="Volunteer note",
            dropoff_instructions="Ring 2 drop-off secret",
            contact_name="Shelter Contact",
            contact_phone="+14255550999")
        self.organizer = make_user("+14255550901", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)

        def person(name, phone):
            user = make_user(phone, name)
            fam, member = make_family(
                f"{name} Family", phone=phone, user=user)
            join_program(fam, self.program)
            ShelterVolunteer.objects.create(
                shelter=self.shelter, family=fam)
            return user, fam, member

        self.host_user, self.host, self.host_member = person(
            "Host", "+14255550902")
        self.host.zelle_handle = "host-pay@example.org"
        self.host.save(update_fields=["zelle_handle"])
        FamilyMember.objects.create(
            family=self.host, name="Host Kid", relationship="child",
            is_minor_override=True)
        self.team_user, self.team, _ = person("Team", "+14255550903")
        self.browse_user, self.browse, _ = person(
            "Browse", "+14255550904")

        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=7),
            meals_needed=30,
            host_attendees="Host Parent, Host Kid")
        assign_family(self.shift, self.host, "cook", notify=False)
        assign_family(self.shift, self.team, "contributor",
                      notify=False)
        invited = person("Invited", "+14255550905")[1]
        ShiftOffer.objects.create(
            shift=self.shift, family=invited,
            status=ShiftOffer.Status.OFFERED,
            source=ShiftOffer.Source.ORGANIZER)
        Photo.objects.create(
            shift=self.shift, consent_confirmed=True,
            image_url="https://example.org/consented.jpg")
        Photo.objects.create(
            shift=self.shift, consent_confirmed=False,
            image_url="https://example.org/withdrawn.jpg")

    def shift_payload(self, user):
        auth(self.client, user)
        resp = self.client.get(f"/api/v1/shifts/{self.shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def test_ring1_browsing_volunteer(self):
        data = self.shift_payload(self.browse_user)
        # Identity for choosing + shelter facility + count: yes.
        self.assertEqual(data["cook_family"]["name"], "Host Family")
        self.assertEqual(data["shelter"]["notes"], "Volunteer note")
        self.assertEqual(data["pending_invite_count"], 1)
        names = [c["name"] for c in data["contributors"]]
        self.assertIn("Host Family Parent", names)
        self.assertNotIn("Host Kid", names)
        # Ring 2/3 data: never.
        self.assertEqual(data["host_attendees"], "")
        self.assertIsNone(data["delivery_details"])
        self.assertIsNone(data["payment_handles"])
        self.assertNotIn("Ring 2 drop-off secret", str(data))
        self.assertNotIn("+14255550902", str(data))
        self.assertNotIn("host-pay@example.org", str(data))
        # Thumbnails: consented only.
        self.assertEqual(
            data["photo_thumbnails"],
            ["https://example.org/consented.jpg"])

    def test_ring2_team_member(self):
        data = self.shift_payload(self.team_user)
        self.assertEqual(
            data["host_attendees"], "Host Parent, Host Kid")
        self.assertEqual(data["pending_invite_count"], 1)
        details = data["delivery_details"]
        self.assertIsNotNone(details)
        self.assertEqual(
            details["pickup"]["host_contact"]["phone"],
            "+14255550902")
        self.assertEqual(
            details["dropoffs"][0]["dropoff_instructions"],
            "Ring 2 drop-off secret")
        self.assertIsNotNone(data["payment_handles"])

    def test_ring3_organizer(self):
        data = self.shift_payload(self.organizer)
        self.assertEqual(
            data["host_attendees"], "Host Parent, Host Kid")
        self.assertIsNotNone(data["delivery_details"])
        self.assertIsNotNone(data["payment_handles"])

    def test_teaser_has_no_personal_data(self):
        link, _raw = invite_links.create_invite_link(
            self.shift, created_by=self.organizer)
        payload = invite_links.public_landing_payload(link)
        self.assertIsNone(payload["host_family_name"])
        self.assertNotIn("Host", str(payload))
        self.assertEqual(payload["shelters"][0]["name"], "Porchlight")

    def test_caption_never_auto_publishes_attendees(self):
        caption = sunday_post_caption(self.shift)
        self.assertNotIn("Host Kid", caption)
        self.assertNotIn("Cooking together", caption)

    def test_privacy_preview_rings_and_choices(self):
        auth(self.client, self.host_user)
        resp = self.client.get("/api/v1/families/me/privacy-preview/")
        self.assertEqual(resp.status_code, 200, resp.data)
        rings = resp.data["rings"]
        self.assertIsNone(rings["volunteers"]["phone"])
        self.assertIsNone(rings["volunteers"]["attendees"])
        self.assertEqual(
            rings["team_and_family"]["phone"], "+14255550902")
        self.assertEqual(
            rings["organizers"]["phone"], "+14255550902")
        # Hide-phone choice: team loses it, organizers keep it.
        Consent.objects.create(
            member=self.host_member, kind=Consent.Kind.HIDE_PHONE,
            granted=True)
        resp = self.client.get("/api/v1/families/me/privacy-preview/")
        rings = resp.data["rings"]
        self.assertIsNone(rings["team_and_family"]["phone"])
        self.assertEqual(
            rings["organizers"]["phone"], "+14255550902")

    def test_hide_profile_picture_choice(self):
        from apps.core.utils import adult_avatar_url

        self.host_user.profile_picture = "profiles/host.jpg"
        self.host_user.save(update_fields=["profile_picture"])
        self.assertIsNotNone(adult_avatar_url(self.host_user))
        Consent.objects.create(
            member=self.host_member,
            kind=Consent.Kind.HIDE_PROFILE_PICTURE, granted=True)
        self.assertIsNone(adult_avatar_url(self.host_user))
