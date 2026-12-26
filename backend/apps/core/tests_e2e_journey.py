"""Phase 1 chained API journey (issue #2).

One fictional chain, console WhatsApp only: seed -> OTP sign-in ->
instant confirmation -> menu -> delivery family -> pics -> host
submit -> organizer post -> completed + service credit + history.
Also proves a blocked number cannot take a second open Signup.
No staging data, no real WhatsApp sends.
"""
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.communications.models import AppNotification, NotificationLog
from apps.families.models import Family
from apps.programs.models import get_default_program
from apps.shifts.models import DeliveryRun, MenuItem, Photo, ServiceRecord, Shift

from .tests import AnnalakshmiAPITestCase


@override_settings(WHATSAPP_PROVIDER="console", DEBUG=True)
class ChainedJourneyTests(AnnalakshmiAPITestCase):
    def sign_in(self, phone, program=None):
        extra = {"program_slug": program.slug} if program else {}
        resp = self.client.post(
            "/api/v1/auth/otp/request/", {"phone": phone, **extra},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        code = resp.data.get("test_code") or resp.data.get("dev_code")
        self.assertTrue(code, resp.data)
        resp = self.client.post(
            "/api/v1/auth/otp/verify/",
            {"phone": phone, "code": code, **extra}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {resp.data['token']}")
        return resp.data

    def use_token(self, data):
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {data['token']}")

    def test_seed_to_completed_credit_chain(self):
        call_command("seed_demo", stdout=StringIO())
        program = get_default_program()
        # Fictional seed only: five shelters, generated future Signups.
        self.assertEqual(program.shelters.filter(is_active=True).count(), 5)
        shift = (Shift.objects.filter(
            shelter__program=program,
            date__gt=timezone.localdate())
            .order_by("date").first())
        self.assertIsNotNone(shift)

        # Organizer signs in with the fictional test number.
        organizer_data = self.sign_in("+15555555555")
        self.assertTrue(organizer_data["user"]["is_organizer"])

        # New volunteer signs in and instantly confirms cooking.
        host_phone = "+14255550190"
        host_data = self.sign_in(host_phone, program)
        self.assertTrue(host_data["family_id"])
        host_user = User.objects.get(phone=host_phone)
        Family.objects.filter(members__user=host_user).update(
            name="Journey Host Family")
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/apply/",
            {"role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "approved")
        # Confirmation went through console WhatsApp + organizer inbox.
        self.assertTrue(NotificationLog.objects.filter(
            phone=host_phone).exists())
        self.assertTrue(AppNotification.objects.filter(
            kind="signup_confirmed").exists())

        # Menu selection is visible on the party invite card.
        dal = MenuItem.objects.get(name="Dal Tadka")
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/menu/",
            {"menu_item_ids": [str(dal.id)]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        party_id = resp.data["party_id"]
        resp = self.client.get(f"/api/v1/parties/{party_id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn(
            "Dal Tadka",
            [m["name"] for m in resp.data["invite_card"]["menu"]])

        # A second family instantly confirms delivery for same Signup.
        delivery_phone = "+14255550191"
        delivery_data = self.sign_in(delivery_phone, program)
        delivery_user = User.objects.get(phone=delivery_phone)
        Family.objects.filter(members__user=delivery_user).update(
            name="Journey Delivery Family")
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/apply/",
            {"role": "delivery"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "approved")

        # Day passes: pics, host submit, organizer post, completed.
        Shift.objects.filter(pk=shift.pk).update(
            date=timezone.localdate() - timedelta(days=1))
        # Delivery family marks delivered: credit lands here.
        delivery_family = Family.objects.get(members__user=delivery_user)
        run = (DeliveryRun.objects.filter(family=delivery_family)
               .order_by("-created_at").first()
               or DeliveryRun.objects.filter(
                   shift__offers__family=delivery_family,
                   shift__offers__status="accepted")
               .order_by("-created_at").first())
        self.assertIsNotNone(run)
        self.use_token(delivery_data)
        resp = self.client.patch(
            f"/api/v1/delivery-runs/{run.id}/status/",
            {"status": "delivered"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.use_token(host_data)
        Photo.objects.create(
            shift_id=shift.id,
            image_url="https://example.com/journey.jpg",
            consent_confirmed=True, uploaded_by=host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/host-submit/",
            {"attendees": "Journey Host Family",
             "meal": "Dal Tadka and rice",
             "meals_count": shift.meals_needed}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"], "ready_for_post")

        self.use_token(organizer_data)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/post/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["lifecycle_stage"], "completed")

        # Credit lands once for host and once for delivery family.
        host_family = Family.objects.get(members__user=host_user)
        delivery_family = Family.objects.get(members__user=delivery_user)
        for family in (host_family, delivery_family):
            # Grouped Signups credit per shelter shift in the group;
            # exactly one credit row per shelter served that date.
            records = ServiceRecord.objects.filter(
                family=family,
                service_date=timezone.localdate() - timedelta(days=1))
            self.assertGreaterEqual(records.count(), 1)
            self.assertEqual(
                records.values("shelter_id").distinct().count(),
                records.count())
            self.assertGreater(
                sum(r.meals_served for r in records), 0)

        # History API shows the completed service to the host.
        self.use_token(host_data)
        resp = self.client.get("/api/v1/me/history/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn(shift.shelter.name, str(resp.data))

    def test_blocked_number_cannot_take_open_signup_in_chain(self):
        call_command("seed_demo", stdout=StringIO())
        program = get_default_program()
        shift = (Shift.objects.filter(
            shelter__program=program,
            date__gt=timezone.localdate())
            .order_by("date").first())
        blocked_phone = "+14255550192"
        program.blocked_phone_numbers = [blocked_phone]
        program.save(update_fields=["blocked_phone_numbers"])
        self.sign_in(blocked_phone, program)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/apply/",
            {"role": "cook"}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")
