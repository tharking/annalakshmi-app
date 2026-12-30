"""Batch B regressions (issues #139, #141, #144).

#141 a delivery cannot be marked delivered before its Signup date,
and the meal count must be a positive whole number within twice
the planned total (an organizer may override the cap).
#139 joining a Signup inside 7 days sends only the 1-week
reminder, never both reminders at once.
#144 sign-in never claims "Code sent" when the WhatsApp provider
is unresolved: production/beta fail loudly, and staging shows a
code only with WHATSAPP_PROVIDER=console set explicitly.

Fictional data only.
"""
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import OTPChallenge, User
from apps.communications.models import NotificationLog
from apps.communications.resolution import resolve_whatsapp
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import DeliveryRun, ServiceRecord, Shift, ShiftOffer
from apps.shifts.services import assign_family, send_due_reminders

from .tests import AnnalakshmiAPITestCase, join_program, make_family
from .tests_roles import auth


class BatchBBase:
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Batch B Shelter", program=self.program,
            meals_needed=50)
        self.today = timezone.localdate()
        self._phone_seq = 0

    def make(self, name):
        self._phone_seq += 1
        phone = f"+142555508{self._phone_seq:02d}"
        user = User.objects.create_user(phone=phone, name=name)
        family, _member = make_family(name, phone=phone, user=user)
        join_program(family, self.program)
        return user, family

    def shift_in(self, days, meals_needed=50):
        return Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=days),
            meals_needed=meals_needed)

    def assigned_run(self, shift, family):
        assign_family(shift, family, "cook_delivery", notify=False,
                      group_nearby=False)
        return DeliveryRun.objects.get(shift=shift)

    def patch_status(self, user, run, **data):
        auth(self.client, user)
        return self.client.patch(
            f"/api/v1/delivery-runs/{run.id}/status/", data,
            format="json")


class DeliveryIntegrityTests(BatchBBase, AnnalakshmiAPITestCase):
    def test_future_delivery_refused_no_credit(self):
        user, family = self.make("Future Delivery Family")
        shift = self.shift_in(60)
        run = self.assigned_run(shift, family)
        resp = self.patch_status(
            user, run, status="delivered", meals_delivered=5000)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "delivery_before_date")
        run.refresh_from_db()
        shift.refresh_from_db()
        self.assertNotEqual(run.status, DeliveryRun.Status.DELIVERED)
        self.assertNotEqual(shift.status, Shift.Status.WAITING_FOR_PICS)
        self.assertFalse(
            ServiceRecord.objects.filter(family=family).exists())

    def test_invalid_and_over_limit_meals_refused_then_cap_ok(self):
        user, family = self.make("Meal Count Family")
        shift = self.shift_in(0)  # planned 50, cap 100
        run = self.assigned_run(shift, family)
        for meals in (0, -1, 50.5, "50", "abc", True, 101, 5000, 2**31):
            resp = self.patch_status(
                user, run, status="delivered", meals_delivered=meals)
            self.assertEqual(resp.status_code, 400, (meals, resp.data))
            self.assertIn(resp.data["code"], (
                "invalid_meals_delivered", "meals_over_limit"))
        self.assertFalse(
            ServiceRecord.objects.filter(family=family).exists())
        resp = self.patch_status(
            user, run, status="delivered", meals_delivered=100)
        self.assertEqual(resp.status_code, 200, resp.data)
        record = ServiceRecord.objects.get(family=family)
        self.assertEqual(record.meals_served, 100)
        self.assertTrue(record.verified)

    def test_preset_meals_validated_before_delivery(self):
        user, family = self.make("Preset Meals Family")
        shift = self.shift_in(0)
        run = self.assigned_run(shift, family)
        resp = self.patch_status(
            user, run, status="en_route", meals_delivered=5000)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "meals_over_limit")
        run.refresh_from_db()
        self.assertIsNone(run.meals_delivered)
        resp = self.patch_status(
            user, run, status="en_route", meals_delivered=80)
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.patch_status(user, run, status="delivered")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            ServiceRecord.objects.get(family=family).meals_served, 80)

    def test_organizer_overrides_cap_but_not_date(self):
        _user, family = self.make("Organizer Override Family")
        organizer = User.objects.create_user(
            phone="+14255550890", name="Batch B Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=organizer)
        # Over the cap on the day: organizer confirmation works.
        shift = self.shift_in(0)
        run = self.assigned_run(shift, family)
        resp = self.patch_status(
            organizer, run, status="delivered", meals_delivered=150)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            ServiceRecord.objects.get(family=family).meals_served, 150)
        # Before the date: refused even for an organizer.
        future = self.shift_in(7)
        _user2, family2 = self.make("Organizer Future Family")
        run2 = self.assigned_run(future, family2)
        resp = self.patch_status(
            organizer, run2, status="delivered", meals_delivered=50)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "delivery_before_date")
        self.assertFalse(
            ServiceRecord.objects.filter(family=family2).exists())


class ReminderWindowTests(BatchBBase, AnnalakshmiAPITestCase):
    def reminder_logs(self, user):
        return NotificationLog.objects.filter(
            phone=user.phone, template__contains="reminder")

    def test_joining_inside_a_week_sends_only_1week(self):
        user, family = self.make("Near Reminder Family")
        shift = self.shift_in(3)
        assign_family(shift, family, "cook_delivery", notify=False,
                      group_nearby=False)
        self.assertEqual(send_due_reminders(today=self.today), 1)
        logs = list(self.reminder_logs(user))
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].template, "reminder_1week")
        self.assertNotIn("month away", logs[0].body)
        offer = ShiftOffer.objects.get(shift=shift, family=family)
        self.assertIsNotNone(offer.reminder_1week_sent_at)
        self.assertIsNone(offer.reminder_1month_sent_at)
        # A second run sends nothing more.
        self.assertEqual(send_due_reminders(today=self.today), 0)
        self.assertEqual(self.reminder_logs(user).count(), 1)

    def test_eight_to_thirty_days_sends_only_1month(self):
        user, family = self.make("Far Reminder Family")
        shift = self.shift_in(10)
        assign_family(shift, family, "cook_delivery", notify=False,
                      group_nearby=False)
        self.assertEqual(send_due_reminders(today=self.today), 1)
        logs = list(self.reminder_logs(user))
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].template, "reminder_1month")
        # 10 days out is not "about a month away".
        self.assertNotIn("month away", logs[0].body)
        offer = ShiftOffer.objects.get(shift=shift, family=family)
        self.assertIsNotNone(offer.reminder_1month_sent_at)
        self.assertIsNone(offer.reminder_1week_sent_at)


class OTPProviderResolutionTests(BatchBBase, AnnalakshmiAPITestCase):
    def request_code(self, phone):
        self.client.credentials()
        return self.client.post(
            "/api/v1/auth/otp/request/", {"phone": phone},
            format="json")

    def assert_no_code_issued(self, resp, phone):
        self.assertEqual(resp.status_code, 502, resp.data)
        self.assertEqual(resp.data["code"], "whatsapp_send_failed")
        self.assertNotIn("Code sent", resp.data["detail"])
        for field in ("staging_demo_code", "dev_code", "test_code"):
            self.assertNotIn(field, resp.data)
        self.assertFalse(
            OTPChallenge.objects.filter(phone=phone).exists())
        log = NotificationLog.objects.filter(phone=phone).latest(
            "created_at")
        self.assertEqual(log.status, NotificationLog.Status.FAILED)
        self.assertIn("not configured", log.error)

    @override_settings(APP_ENVIRONMENT="production", DEBUG=False,
                       WHATSAPP_PROVIDER="program",
                       WHATSAPP_ACCESS_TOKEN="",
                       WHATSAPP_PHONE_NUMBER_ID="")
    def test_production_program_provider_no_context_fails_loudly(self):
        # Normal sign-in carries no program_slug; with only
        # per-program WhatsApp configured there is no sender.
        phone = "+14255550841"
        self.assert_no_code_issued(self.request_code(phone), phone)

    @override_settings(APP_ENVIRONMENT="production", DEBUG=False,
                       WHATSAPP_PROVIDER="console")
    def test_production_console_fails_loudly(self):
        phone = "+14255550842"
        self.assert_no_code_issued(self.request_code(phone), phone)

    @override_settings(APP_ENVIRONMENT="beta", DEBUG=False,
                       WHATSAPP_PROVIDER="program",
                       WHATSAPP_ACCESS_TOKEN="",
                       WHATSAPP_PHONE_NUMBER_ID="",
                       BETA_ALLOWLIST_PHONES=["+14255550843"])
    def test_beta_program_provider_no_context_fails_loudly(self):
        phone = "+14255550843"
        self.assert_no_code_issued(self.request_code(phone), phone)

    @override_settings(APP_ENVIRONMENT="staging", DEBUG=False,
                       WHATSAPP_PROVIDER="program",
                       WHATSAPP_ACCESS_TOKEN="",
                       WHATSAPP_PHONE_NUMBER_ID="")
    def test_staging_unresolved_provider_fails_not_shown(self):
        phone = "+14255550844"
        self.assert_no_code_issued(self.request_code(phone), phone)

    @override_settings(APP_ENVIRONMENT="staging", DEBUG=False,
                       WHATSAPP_PROVIDER="console")
    def test_staging_explicit_console_still_shows_code(self):
        phone = "+14255550845"
        resp = self.request_code(phone)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("staging_demo_code", resp.data)
        self.assertIn("Staging only", resp.data["detail"])
        self.assertTrue(
            OTPChallenge.objects.filter(phone=phone).exists())

    def test_resolve_whatsapp_console_rules(self):
        with override_settings(APP_ENVIRONMENT="local",
                               WHATSAPP_PROVIDER="program"):
            self.assertEqual(resolve_whatsapp().source, "console")
        with override_settings(APP_ENVIRONMENT="staging",
                               WHATSAPP_PROVIDER="console"):
            self.assertEqual(resolve_whatsapp().source, "console")
        with override_settings(APP_ENVIRONMENT="staging",
                               WHATSAPP_PROVIDER="program",
                               WHATSAPP_ACCESS_TOKEN="",
                               WHATSAPP_PHONE_NUMBER_ID=""):
            self.assertEqual(resolve_whatsapp().source, "unresolved")
        with override_settings(APP_ENVIRONMENT="production",
                               WHATSAPP_PROVIDER="console"):
            self.assertEqual(resolve_whatsapp().source, "unresolved")
