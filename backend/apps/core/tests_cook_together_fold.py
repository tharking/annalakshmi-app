"""Cook-together fold regressions (Kamal, Dec 28 2026).

Joining a hosted Signup is instant Join as contributor: unlimited
contributors, no guest cap, no host approval. Legacy accepted
guests convert to contributors in migration 0022. Fictional data.
"""
import importlib
from datetime import timedelta

from django.apps import apps as django_apps
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.programs.models import get_default_program
from apps.shelters.models import Shelter
from apps.shifts import services
from apps.shifts.models import (
    CookingParty,
    FeedEvent,
    JoinRequest,
    MenuItem,
    Photo,
    Shift,
    ShiftOffer,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class CookTogetherFoldTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            program=self.program, name="Fold Shelter", city="Bellevue",
            meals_needed=40)
        self.host_user = make_user("+14255556001", "Host")
        self.host, _ = make_family(
            "Host Family", phone="+14255556001", user=self.host_user,
            address="42 Secret Street")
        self.host.paypal_handle = "host-paypal"
        self.host.venmo_handle = "host-venmo"
        self.host.save(update_fields=["paypal_handle", "venmo_handle"])
        join_program(self.host, self.program)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=40, menu_mode="in_app")
        menu = MenuItem.objects.create(
            program=self.program, name="Fold Dal", serves=40,
            ingredients="Lentils 2 kg", supplies="Trays 4")
        self.shift.menu_items.add(menu)
        services.assign_family(
            self.shift, self.host, "cook", actor=self.host_user,
            notify=False, group_nearby=False)

    def _family(self, n):
        phone = f"+142555561{n:02d}"
        label = chr(ord("A") + n % 26) + chr(ord("a") + n // 26)
        user = make_user(phone, f"Volunteer {label}")
        family, _ = make_family(
            f"{label} Family", phone=phone, user=user)
        join_program(family, self.program)
        return user, family

    def test_more_than_eight_contributors_join_instantly(self):
        # Old contributor cap was 8 families; Kamal removed it.
        for n in range(12):
            user, family = self._family(n)
            auth(self.client, user)
            resp = self.client.post(
                f"/api/v1/shifts/{self.shift.id}/apply/",
                {"role": "contributor"}, format="json")
            self.assertEqual(resp.status_code, 201, resp.data)
            self.assertTrue(ShiftOffer.objects.filter(
                shift=self.shift, family=family, role="contributor",
                status="accepted").exists())
        self.assertEqual(services.contributor_count(self.shift), 12)
        self.assertTrue(services.slot_open(self.shift, "contributor"))

    def test_instant_contributor_gets_team_access(self):
        user, family = self._family(20)
        auth(self.client, user)
        before = self.client.get(f"/api/v1/shifts/{self.shift.id}/")
        self.assertEqual(before.status_code, 200, before.data)
        self.assertIsNone(before.data["payment_handles"])
        self.assertIsNotNone(before.data["contribute_cta"])
        self.assertIsNone(before.data["delivery_details"])

        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/apply/",
            {"role": "contributor"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)

        after = self.client.get(f"/api/v1/shifts/{self.shift.id}/")
        self.assertTrue(after.data["is_team_member"])
        self.assertEqual(
            after.data["payment_handles"]["paypal"], "host-paypal")
        self.assertEqual(
            after.data["payment_handles"]["venmo"], "host-venmo")
        self.assertEqual(
            after.data["delivery_details"]["pickup"]["address"],
            "42 Secret Street")
        self.assertIn(str(family.id),
                      after.data["contributor_family_ids"])

        # Supply claim works for the instant contributor.
        lines = services.supplies_checklist(
            Shift.objects.get(pk=self.shift.pk))
        self.assertTrue(lines)
        claim = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/claims/",
            {"line_key": lines[0]["key"], "quantity": "all"},
            format="json")
        self.assertEqual(claim.status_code, 201, claim.data)

    def test_host_can_share_invitation_link(self):
        # Invite card replacement: host shares the shared link;
        # a non-host volunteer cannot.
        user, _family = self._family(40)
        auth(self.client, user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/invite-links/share/",
            {}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/invite-links/share/",
            {}, format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        self.assertTrue(resp.data["url"])

    def test_legacy_migration_converts_guests(self):
        party = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            shift=self.shift, title="Legacy", date=self.shift.date,
            status="full")
        _u1, accepted = self._family(30)
        _u2, pending = self._family(31)
        _u3, offered = self._family(32)
        JoinRequest.objects.create(
            party=party, family=accepted, status="accepted")
        JoinRequest.objects.create(party=party, family=pending)
        JoinRequest.objects.create(
            party=party, family=offered, status="accepted")
        ShiftOffer.objects.create(
            shift=self.shift, family=offered, role="delivery",
            status="offered")
        party_only = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            title="Party only", date=self.shift.date)
        _u4, orphan = self._family(33)
        JoinRequest.objects.create(
            party=party_only, family=orphan, status="accepted")
        photo = Photo.objects.create(
            party=party, caption="Legacy", consent_confirmed=True)
        feed = FeedEvent.objects.create(
            program=self.program, shift=self.shift,
            actor_family=accepted, kind="party_joined",
            headline="Legacy")

        module = importlib.import_module(
            "apps.shifts.migrations.0022_cook_together_fold_contributor")
        module.fold(django_apps, None)

        for family in (accepted, offered):
            self.assertTrue(ShiftOffer.objects.filter(
                shift=self.shift, family=family, role="contributor",
                status="accepted").exists(), family)
        self.assertFalse(ShiftOffer.objects.filter(
            shift=self.shift, family=pending).exists())
        self.assertFalse(ShiftOffer.objects.filter(family=orphan).exists())
        self.assertFalse(JoinRequest.objects.filter(
            status__in=["pending", "accepted"]).exists())
        photo.refresh_from_db()
        self.assertEqual(photo.shift_id, self.shift.id)
        feed.refresh_from_db()
        self.assertEqual(feed.kind, "contributor_joined")
        party.refresh_from_db()
        self.assertEqual(party.status, "open")
