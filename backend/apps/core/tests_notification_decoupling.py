"""Central notification decoupling matrix (WhatsApp Task B).

Inbox+push always (except OTP / channel test / minor); WhatsApp
only for an eligible adult with a configured template. Fictional
data only; cloud sends are mocked, never real.
"""
import io
import json
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.communications.models import (
    AppNotification,
    NotificationLog,
    WhatsAppOptIn,
    WhatsAppPhoneSuppression,
)
from apps.communications.providers import send_whatsapp
from apps.families.models import FamilyJoinRequest, FamilyMember
from apps.shifts import services
from apps.shifts.models import (
    DeliveryRun,
    ServiceRecord,
    Shift,
    ShiftOffer,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family
from .tests_shelter_grouping import ShelterGroupingBase

CLOUD = override_settings(
    WHATSAPP_PROVIDER="cloud", WHATSAPP_ACCESS_TOKEN="test-token",
    WHATSAPP_PHONE_NUMBER_ID="12345")


def fake_meta():
    fake = io.BytesIO(json.dumps(
        {"messages": [{"id": "wamid.1"}]}).encode())
    fake.__enter__ = lambda s: s
    fake.__exit__ = lambda s, *a: False
    return fake


class DecouplingBase(ShelterGroupingBase, AnnalakshmiAPITestCase):
    def make(self, name, phone, status="confirmed", login=True):
        user = (User.objects.create_user(phone=phone, name=name)
                if login else None)
        family, member = make_family(name, phone=phone, user=user)
        join_program(family, self.program)
        if status:
            WhatsAppOptIn.objects.create(
                program=self.program, family=family, status=status,
                basis="test", source="test")
        return user, family, member

    def inbox(self, family=None, kind=None):
        qs = AppNotification.objects.all()
        if family is not None:
            qs = qs.filter(family=family)
        if kind:
            qs = qs.filter(kind=kind)
        return qs


class WhatsAppEligibilityMatrixTests(DecouplingBase):
    def test_opted_out_gets_inbox_not_whatsapp(self):
        _u, fam, _m = self.make(
            "Opted Out Family", "+14255551201", status="opted_out")
        log = services._notify_family(
            fam, "sunday_confirmed", "Confirmed update",
            program=self.program, template_kind="confirmed",
            shift=self.shifts["Base Shelter"])
        self.assertEqual(log.status, "blocked")
        self.assertEqual(log.error, "opted_out")
        self.assertTrue(self.inbox(fam, "confirmed").exists())

    def test_stop_suppression_gets_inbox_not_whatsapp(self):
        _u, fam, _m = self.make("Stop Family", "+14255551202")
        WhatsAppPhoneSuppression.objects.create(
            phone="+14255551202", program=self.program,
            reason="inbound_stop")
        log = services.notify_family(
            fam, "Update body", program=self.program,
            shift=self.shifts["Base Shelter"])
        self.assertEqual(log.status, "blocked")
        self.assertTrue(self.inbox(fam, "signup_update").exists())

    def test_blocked_number_gets_inbox_not_whatsapp(self):
        _u, fam, _m = self.make("Blocked Family", "+14255551203")
        self.program.blocked_phone_numbers = ["+14255551203"]
        self.program.save(update_fields=["blocked_phone_numbers"])
        log = services._notify_family(
            fam, "sunday_confirmed", "Confirmed update",
            program=self.program, template_kind="confirmed",
            shift=self.shifts["Base Shelter"])
        self.assertEqual(log.error, "number_blocked")
        self.assertTrue(self.inbox(fam, "confirmed").exists())

    def test_unknown_optin_no_login_gets_inbox_not_whatsapp(self):
        _u, fam, _m = self.make(
            "Unknown Family", "+14255551204", status="unknown",
            login=False)
        log = services._notify_family(
            fam, "sunday_confirmed", "Confirmed update",
            program=self.program, template_kind="confirmed",
            shift=self.shifts["Base Shelter"])
        self.assertEqual(log.error, "opt_in_unknown")
        self.assertTrue(self.inbox(fam, "confirmed").exists())

    def test_manual_only_offer_inbox_not_whatsapp(self):
        _u, fam, _m = self.make("Manual Family", "+14255551205")
        WhatsAppOptIn.objects.filter(family=fam).update(
            auto_scheduling_enabled=False,
            auto_scheduling_opted_out=True)
        log = services._notify_family(
            fam, "sunday_cooking_slot", "Offer body",
            program=self.program, template_kind="offer",
            shift=self.shifts["Base Shelter"])
        self.assertEqual(log.error, "auto_scheduling_opt_out")
        self.assertTrue(self.inbox(fam, "offer").exists())

    def test_minor_gets_neither_channel(self):
        fam, _member = make_family("Minor Family", phone="")
        FamilyMember.objects.create(
            family=fam, name="Kid", relationship="child",
            phone="+14255551206", is_minor_override=True)
        join_program(fam, self.program)
        log = services.notify_family(
            fam, "Update body", program=self.program,
            shift=self.shifts["Base Shelter"])
        self.assertEqual(log.error, "minor_no_adult_contact")
        self.assertFalse(self.inbox(fam).exists())

    def test_otp_and_channel_test_never_inbox(self):
        _u, fam, _m = self.make("Otp Family", "+14255551207")
        send_whatsapp(
            "+14255551207", "annalakshmi_otp", body="code 123456",
            payload={"code": "123456"}, reference_type="otp",
            program=self.program, template_kind="otp")
        send_whatsapp(
            "+14255551207", "program_intro", body="test",
            payload={"template_params": ["Otp"],
                     "button_payloads": ["a", "b", "c"]},
            reference_type="channel_test", program=self.program,
            template_kind="intro")
        self.assertFalse(self.inbox(fam).exists())

    @CLOUD
    def test_555_never_real_whatsapp_but_inbox(self):
        _u, fam, _m = self.make("Testnum Family", "+14255550123")
        with patch(
                "apps.communications.providers.urllib.request.urlopen",
                return_value=fake_meta()) as mock:
            log = services._notify_family(
                fam, "sunday_confirmed", "Confirmed update",
                program=self.program, template_kind="confirmed",
                shift=self.shifts["Base Shelter"])
        self.assertEqual(mock.call_count, 0)
        self.assertEqual(log.error, "test_number")
        self.assertTrue(self.inbox(fam, "confirmed").exists())

    def test_config_gated_blank_is_inbox_only(self):
        _u, fam, _m = self.make("Gated Family", "+14255551208")
        log = services.notify_family(
            fam, "Your family is no longer assigned.",
            program=self.program, shift=self.shifts["Base Shelter"])
        self.assertEqual(log.status, "blocked")
        self.assertEqual(log.error, "template_not_configured")
        self.assertNotEqual(log.template, "sunday_confirmed")
        self.assertTrue(self.inbox(fam, "signup_update").exists())

    @CLOUD
    @override_settings(WHATSAPP_SIGNUP_UPDATE_TEMPLATE="signup_update")
    def test_config_gated_configured_sends_cloud(self):
        _u, fam, _m = self.make("Gated Send Family", "+14255551209")
        with patch(
                "apps.communications.providers.urllib.request.urlopen",
                return_value=fake_meta()) as mock:
            log = services.notify_family(
                fam, "Your family is no longer assigned.",
                program=self.program,
                shift=self.shifts["Base Shelter"])
        self.assertEqual(log.status, "sent")
        sent = json.loads(mock.call_args[0][0].data.decode())
        self.assertEqual(sent["template"]["name"], "signup_update")
        params = sent["template"]["components"][0]["parameters"]
        self.assertEqual(len(params), 4)
        self.assertTrue(self.inbox(fam, "signup_update").exists())

    def test_dedupe_key_sends_once(self):
        _u, fam, _m = self.make("Dedupe Family", "+14255551210")
        first = services.notify_family(
            fam, "Update", program=self.program,
            shift=self.shifts["Base Shelter"],
            dedupe_key="event:1:family")
        second = services.notify_family(
            fam, "Update", program=self.program,
            shift=self.shifts["Base Shelter"],
            dedupe_key="event:1:family")
        self.assertEqual(first.id, second.id)
        self.assertEqual(
            self.inbox(fam, "signup_update").count(), 1)


class InviteFallbackTests(DecouplingBase):
    @CLOUD
    def test_invite_fallback_offer_arity_inbox_three_actions(self):
        _u, fam, _m = self.make("Invite Family", "+14255551211")
        offer = ShiftOffer.objects.create(
            shift=self.shifts["Base Shelter"], family=fam)
        with patch(
                "apps.communications.providers.urllib.request.urlopen",
                return_value=fake_meta()) as mock:
            log = services.send_invite_notification(offer)
        self.assertEqual(log.status, "sent")
        sent = json.loads(mock.call_args[0][0].data.decode())
        self.assertEqual(sent["template"]["name"],
                         "sunday_cooking_slot")
        components = sent["template"]["components"]
        self.assertEqual(
            len(components[0]["parameters"]), 3)  # offer arity
        self.assertEqual(len(components), 3)  # body + 2 buttons
        note = self.inbox(fam, "signup_invite").get()
        self.assertEqual(
            [a["action"] for a in note.actions],
            ["accept", "other_date", "skip"])

    @CLOUD
    @override_settings(WHATSAPP_SIGNUP_INVITE_TEMPLATE="signup_invite")
    def test_invite_configured_signup_invite_arity(self):
        _u, fam, _m = self.make("Invite Two Family", "+14255551212")
        ServiceRecord.objects.create(
            family=fam, shelter=self.shifts["Base Shelter"].shelter,
            service_date=timezone.localdate() - timedelta(days=182),
            meals_served=50, verified=True)
        offer = ShiftOffer.objects.create(
            shift=self.shifts["Base Shelter"], family=fam)
        with patch(
                "apps.communications.providers.urllib.request.urlopen",
                return_value=fake_meta()) as mock:
            log = services.send_invite_notification(offer)
        self.assertEqual(log.status, "sent")
        sent = json.loads(mock.call_args[0][0].data.decode())
        self.assertEqual(sent["template"]["name"], "signup_invite")
        components = sent["template"]["components"]
        params = [p["text"] for p in components[0]["parameters"]]
        self.assertEqual(len(params), 5)
        self.assertTrue(params[1].isdigit())  # meals before shelter/date
        self.assertIn("Base Shelter", params[2])
        self.assertEqual(params[4],
                         "You have not volunteered in 6 months, which "
                         "is 182 days since your last service.")
        self.assertEqual(len(components), 1)  # static URL button only

    def test_elapsed_service_phrase_neutral_and_capped(self):
        _u, fam, _m = self.make("Elapsed Family", "+14255551213")
        phrase = services.signup_invite_elapsed_service_phrase
        self.assertEqual(
            phrase(self.program, fam),
            "No recent service is recorded on your account.")
        ServiceRecord.objects.create(
            family=fam, shelter=self.shifts["Base Shelter"].shelter,
            service_date=timezone.localdate() - timedelta(days=800),
            meals_served=50, verified=True)
        self.assertEqual(
            phrase(self.program, fam),
            "You have not volunteered in 12+ months, which is "
            "800 days since your last service.")


class EventWiringTests(DecouplingBase):
    def team_shift(self):
        shift = self.shifts["Base Shelter"]
        ShiftOffer.objects.create(
            shift=shift, family=self.host, role="cook",
            status=ShiftOffer.Status.ACCEPTED)
        ShiftOffer.objects.create(
            shift=shift, family=self.other, role="contributor",
            status=ShiftOffer.Status.ACCEPTED)
        for fam in (self.host, self.other):
            WhatsAppOptIn.objects.get_or_create(
                program=self.program, family=fam,
                defaults={"status": "confirmed", "basis": "t",
                          "source": "t"})
        return shift

    def test_menu_supply_photo_notify_team_actor_excluded(self):
        shift = self.team_shift()
        services.notify_menu_changed(
            shift, self.host_user, "menu is Rajma, Rice.")
        self.assertTrue(self.inbox(self.other, "signup_update")
                        .filter(body__contains="Menu update").exists())
        self.assertFalse(self.inbox(self.host, "signup_update")
                         .filter(body__contains="Menu update").exists())
        services.notify_supply_changed(
            shift, self.other_user, "Other Family claimed trays.")
        self.assertTrue(self.inbox(self.host, "signup_update")
                        .filter(body__contains="Supplies").exists())
        services.notify_photo_uploaded(shift, self.other_user)
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=self.organizer,
            kind="organizer_alert").exists())
        self.assertTrue(self.inbox(self.host, "signup_update")
                        .filter(body__contains="Pictures").exists())
        # Same-day repeat photo notice dedupes.
        count = AppNotification.objects.filter(
            recipient_user=self.organizer,
            kind="organizer_alert").count()
        services.notify_photo_uploaded(shift, self.other_user)
        self.assertEqual(AppNotification.objects.filter(
            recipient_user=self.organizer,
            kind="organizer_alert").count(), count)

    def test_delivery_complete_pics_and_organizer(self):
        shift = self.team_shift()
        shift.date = timezone.localdate()
        shift.save(update_fields=["date"])
        run = DeliveryRun.objects.create(
            shift=shift, family=self.other)
        services.complete_delivery(run, meals=40,
                                   actor=self.other_user)
        self.assertTrue(self.inbox(self.host, "signup_pics_needed")
                        .exists())
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=self.organizer,
            kind="organizer_alert",
            body__contains="Delivery is complete").exists())

    def test_host_submit_notifies_organizers(self):
        shift = self.team_shift()
        shift.status = Shift.Status.WAITING_FOR_PICS
        shift.date = timezone.localdate()
        shift.save(update_fields=["status", "date"])
        from apps.shifts.models import Photo

        Photo.objects.create(
            shift=shift, uploaded_by=self.host_user,
            consent_confirmed=True, image_url="https://x.test/p.jpg")
        services.submit_host_details(
            shift, self.host_user, attendees="Host Family",
            meal="Rajma", meals_count=40)
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=self.organizer, kind="organizer_alert",
            body__contains="ready for the thank-you").exists())

    def test_invite_decline_notifies_organizers(self):
        _u, fam, _m = self.make("Decline Family", "+14255551213")
        offer = ShiftOffer.objects.create(
            shift=self.shifts["Base Shelter"], family=fam)
        services.decline_offer(offer, "skip")
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=self.organizer, kind="organizer_alert",
            body__contains="skipped the invite").exists())

    def test_organizer_alert_actor_excluded(self):
        services.notify_organizers(
            self.program, "Something happened.",
            actor=self.organizer, shelters=[self.base])
        self.assertFalse(AppNotification.objects.filter(
            recipient_user=self.organizer,
            body__contains="Something happened").exists())

    def test_family_join_decline_notifies_requester(self):
        from apps.families.join_requests import decide_join_request

        requester = User.objects.create_user(
            phone="+14255551214", name="Requester Person")
        req_family, _ = make_family(
            "Requester Family", phone=requester.phone, user=requester)
        join_program(req_family, self.program)
        approver_member = self.host.members.first()
        join_request = FamilyJoinRequest.objects.create(
            requester_user=requester, requester_family=req_family,
            target_family=self.host,
            requester_name="Requester Person",
            expires_at=timezone.now() + timedelta(days=14))
        with self.captureOnCommitCallbacks(execute=True):
            decide_join_request(join_request, approver_member,
                                approve=False, via="app")
        self.assertTrue(AppNotification.objects.filter(
            recipient_user=requester,
            kind="family_join_decision").exists())
        log = NotificationLog.objects.filter(
            phone=requester.phone).latest("created_at")
        self.assertNotEqual(log.template, "family_invite")
