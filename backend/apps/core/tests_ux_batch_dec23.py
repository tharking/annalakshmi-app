"""Dec 23 UX batch: privacy, signup program, delivery, attention,
grants, shelter auto-grant, photo delete, join withdraw, offers,
waitlist offer-next, mark ready without pics, menu serves.
Fictional data only; notifications are console/blocked in tests."""
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.communications.models import (
    WhatsAppOptIn,
    WhatsAppSendBatch,
    WhatsAppSendBatchItem,
)
from apps.families.models import Consent
from apps.programs.models import (
    Program,
    ProgramSupervisor,
    get_default_program,
)
from apps.recognition.models import RecognitionPost
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts.models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    Photo,
    Shift,
    ShiftApplication,
    ShiftOffer,
    WaitlistEntry,
)
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class Dec23Base(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Bellevue Shelter", program=self.program,
            city="Bellevue", area="Bellevue", meals_needed=40,
            address="100 Shelter Way", contact_name="Sam Shelter",
            contact_phone="+14255550999")
        self.organizer = User.objects.create_user(
            phone="+14255550401", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        CoordinatorAssignment.objects.create(
            user=self.organizer, shelter=self.shelter)
        self.host_user = User.objects.create_user(
            phone="+14255550402", name="Host")
        self.host, self.host_member = make_family(
            "Host Family", phone=self.host_user.phone,
            user=self.host_user, address="42 Secret Street")
        join_program(self.host, self.program)
        self.driver_user = User.objects.create_user(
            phone="+14255550403", name="Driver")
        self.driver, _ = make_family(
            "Driver Family", phone=self.driver_user.phone,
            user=self.driver_user)
        join_program(self.driver, self.program)
        self.guest_user = User.objects.create_user(
            phone="+14255550404", name="Guest")
        self.guest, _ = make_family(
            "Guest Family", phone=self.guest_user.phone,
            user=self.guest_user)
        join_program(self.guest, self.program)

    def sunday(self, days=7, **kw):
        return Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=days),
            meals_needed=40, **kw)


class SignupAlertTests(Dec23Base):
    def test_opt_in_is_personal_and_only_active_mappings_receive_one_notice(self):
        from apps.communications.models import AppNotification
        from apps.shelters.models import ShelterVolunteer
        from apps.shifts.signup_alerts import notify_open_signups

        prefs = "/api/v1/me/notifications/preferences/"
        auth(self.client, self.guest_user)
        self.assertFalse(self.client.get(prefs).data["signup_alerts"])
        resp = self.client.post(prefs, {"signup_alerts": "false"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.client.post(prefs, {"push_enabled": False}, format="json")
        saved = self.client.post(prefs, {"signup_alerts": True}, format="json")
        self.assertEqual(saved.data, {"push_enabled": False, "signup_alerts": True})
        mapping = ShelterVolunteer.objects.create(shelter=self.shelter, family=self.guest)
        ShelterVolunteer.objects.create(shelter=self.shelter, family=self.host)
        auth(self.client, self.organizer)
        resp = self.client.post("/api/v1/shifts/create/", {
            "shelter_id": str(self.shelter.id),
            "date": (self.today + timedelta(days=10)).isoformat(),
            "start_time": "14:30"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        shift = Shift.objects.get(pk=resp.data["id"])
        self.assertEqual(shift.start_time.strftime("%H:%M"), "14:30")
        notify_open_signups([shift])
        notices = AppNotification.objects.filter(kind="open_signup")
        row = notices.get()
        self.assertEqual(row.recipient_user, self.guest_user)
        self.assertEqual(row.deep_link["params"]["shift_id"], str(shift.id))
        self.assertEqual(row.recipient_phone, "")
        self.assertIsNone(row.notification_log_id)
        mapping.is_active = False
        mapping.save()
        notify_open_signups([self.sunday(14)])
        self.assertEqual(notices.count(), 1)


class PrivacyDeliveryTests(Dec23Base):
    def test_offer_acceptance_records_optional_cooking_estimates(self):
        shift = self.sunday()
        offer = ShiftOffer.objects.create(shift=shift, family=self.host,
                                          role="cook", status="offered")
        auth(self.client, self.host_user)
        url = f"/api/v1/offers/{offer.id}/accept/"
        resp = self.client.post(url, {"role": "delivery", "meals_pledged": 2},
                                format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        resp = self.client.post(url, {"role": "cook", "meals_pledged": 12,
                                      "people_attending": 3}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        offer.refresh_from_db()
        self.assertEqual((offer.meals_pledged, offer.people_attending), (12, 3))

    def test_optional_estimates_are_team_only_and_never_cap_signup(self):
        shift = self.sunday()
        path = f"/api/v1/shifts/{shift.pk}/"
        auth(self.client, self.host_user)
        for bad in (0, True, -1, "abc", 2.5):
            resp = self.client.post(path + "apply/", {
                "role": "cook", "meals_pledged": bad}, format="json")
            self.assertEqual(resp.status_code, 400, resp.data)
        resp = self.client.post(path + "apply/", {
            "role": "cook", "meals_pledged": 30, "people_attending": 2}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        auth(self.client, self.guest_user)
        self.assertIsNone(self.client.get(path).data["cooking_estimates"])
        resp = self.client.post(path + "apply/", {
            "role": "contributor", "meals_pledged": 20}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        card = self.client.get(path).data
        self.assertEqual(card["cooking_estimates"],
                         {"meals_pledged": 50, "people_attending": 2})
        self.assertEqual(card["meals_needed"], 40)


    def test_schedule_shows_family_name_but_hides_private_details(self):
        shift = self.sunday()
        assign_family(shift, self.host, "cook", notify=False)
        auth(self.client, self.guest_user)
        resp = self.client.get("/api/v1/shifts/", {"shelter": str(self.shelter.pk)})
        self.assertEqual(resp.status_code, 200)
        card = next(row for row in resp.data if str(row["id"]) == str(shift.pk))
        self.assertEqual(card["cook_family"]["name"], self.host.name)
        self.assertIsNone(card["delivery_details"])
        self.assertNotIn("42 Secret Street", str(card))
        self.assertNotIn(self.host_user.phone, str(card))


    def test_host_address_hidden_until_contributor_joins(self):
        shift = self.sunday()
        assign_family(shift, self.host, "cook")
        auth(self.client, self.guest_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIsNone(resp.data["delivery_details"])
        assign_family(shift, self.guest, "contributor", notify=False)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(
            resp.data["delivery_details"]["pickup"]["address"],
            "42 Secret Street")

    def test_delivery_details_host_contact_default_visible_hide_optout(self):
        shift = self.sunday()
        assign_family(shift, self.host, "cook")
        assign_family(shift, self.driver, "delivery")
        auth(self.client, self.driver_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        details = resp.data["delivery_details"]
        self.assertEqual(details["pickup"]["address"],
                         "42 Secret Street")
        self.assertNotIn("city", details["pickup"])
        self.assertNotIn("area", details["pickup"])
        # Default: host number visible to Signup team.
        self.assertEqual(details["pickup"]["host_contact"]["phone"],
                         self.host_user.phone)
        self.assertEqual(details["dropoffs"][0]["address"],
                         "100 Shelter Way")
        self.assertEqual(details["dropoffs"][0]["contact_name"],
                         "Sam Shelter")
        self.assertEqual(details["dropoffs"][0]["meals_needed"], 40)
        Consent.objects.create(
            member=self.host_member, kind="hide_phone",
            granted=True)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertIsNone(
            resp.data["delivery_details"]["pickup"]["host_contact"])
        # A bystander family sees no delivery details at all.
        auth(self.client, self.guest_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertIsNone(resp.data["delivery_details"])

    def test_delivery_run_status_by_delivery_slot_family(self):
        shift = self.sunday()
        assign_family(shift, self.host, "cook")
        assign_family(shift, self.driver, "delivery")
        run = DeliveryRun.objects.get(shift=shift)
        run.family = self.host  # run row names the cook
        run.save(update_fields=["family"])
        auth(self.client, self.driver_user)
        resp = self.client.get("/api/v1/delivery-runs/mine/")
        self.assertEqual([r["id"] for r in resp.data], [str(run.id)])
        resp = self.client.patch(
            f"/api/v1/delivery-runs/{run.id}/status/",
            {"status": "en_route"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "en_route")


class SignupProgramTests(Dec23Base):
    @override_settings(DEBUG=True)
    def test_otp_verify_program_slug_joins_that_program(self):
        other = Program.objects.create(
            name="Other Group", slug="other-group", is_active=True)
        resp = self.client.post(
            "/api/v1/auth/otp/request/",
            {"phone": "+14255550499", "program_slug": other.slug},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.post(
            "/api/v1/auth/otp/verify/",
            {"phone": "+14255550499", "code": resp.data["dev_code"],
             "program_slug": other.slug}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data.get("joined_program_slug"),
                         other.slug)


class AttentionTests(Dec23Base):
    def test_attention_counts(self):
        shift = self.sunday(days=7)
        ShiftApplication.objects.create(shift=shift, family=self.guest)
        WaitlistEntry.objects.create(
            family=self.guest, shelter=self.shelter,
            program=self.program, status=WaitlistEntry.Status.WAITING)
        RecognitionPost.objects.create(
            program=self.program, shelter=self.shelter,
            title="Thanks", status=RecognitionPost.Status.APPROVED)
        WhatsAppOptIn.objects.create(
            program=self.program, family=self.guest,
            auto_scheduling_requested_at=timezone.now())
        batch = WhatsAppSendBatch.objects.create(program=self.program)
        WhatsAppSendBatchItem.objects.create(
            batch=batch, family=self.guest, phone="+14255550460",
            status=WhatsAppSendBatchItem.Status.QUEUED)
        placeholder, _ = make_family("My family", phone="+14255550450")
        join_program(placeholder, self.program)
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
        att = resp.data["attention"]
        # Compat zeros for cached pre-#202 bundles (Dec 28 crash).
        self.assertEqual(att["applications_pending"], 0)
        self.assertEqual(att["party_join_pending"], 0)
        self.assertNotIn("waitlist_waiting", att)
        self.assertEqual(att["approved_unpublished"], 1)
        self.assertEqual(att["auto_scheduling_requests"], 1)
        self.assertEqual(att["welcome_waiting"], 1)
        self.assertGreaterEqual(att["needs_name"], 1)
        self.assertGreaterEqual(att["unfilled_14d"], 1)
        self.assertGreaterEqual(att["inactive"], 1)

    def test_volunteer_waiting_for_pics_items(self):
        shift = self.sunday(days=-7, status=Shift.Status.WAITING_FOR_PICS)
        ShiftOffer.objects.create(
            shift=shift, family=self.host,
            status=ShiftOffer.Status.ACCEPTED,
            role=ShiftOffer.Role.COOK_DELIVERY)
        auth(self.client, self.host_user)
        resp = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/")
        items = resp.data["volunteer"]["waiting_for_pics_items"]
        self.assertEqual([i["shift_id"] for i in items], [str(shift.id)])


class GrantsShelterTests(Dec23Base):
    def test_old_grant_endpoints_point_to_program_settings(self):
        second = User.objects.create_user(
            phone="+14255550410", name="Second Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=second)
        CoordinatorAssignment.objects.create(
            user=second, shelter=self.shelter)
        auth(self.client, self.organizer)
        for resp in (
                self.client.delete(
                    f"/api/v1/shelters/{self.shelter.id}/coordinators/"
                    f"{second.id}/"),
                self.client.post(
                    f"/api/v1/shelters/{self.shelter.id}/coordinators/",
                    {"phone": "+14255550414"}, format="json"),
                self.client.delete(
                    f"/api/v1/programs/{self.program.slug}/supervisors/"
                    f"{second.id}/"),
                self.client.post(
                    f"/api/v1/programs/{self.program.slug}/supervisors/",
                    {"phone": "+14255550414"}, format="json")):
            self.assertEqual(resp.status_code, 410, resp.data)
            self.assertEqual(resp.data["code"], "access_settings_only")
        # Nothing changed through the old paths.
        self.assertTrue(ProgramSupervisor.objects.get(
            program=self.program, user=second).is_active)

    def test_new_shelter_auto_grants_current_organizers(self):
        coord_only = User.objects.create_user(
            phone="+14255550413", name="Shelter Organizer")
        CoordinatorAssignment.objects.create(
            user=coord_only, shelter=self.shelter)
        auth(self.client, self.organizer)
        resp = self.client.post("/api/v1/shelters/", {
            "name": "New Shelter", "program_slug": self.program.slug,
            "city": "Kirkland", "area": "Kirkland",
            "address": "1 Main St, Kirkland",
            "meals_needed": 30}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        granted = set(CoordinatorAssignment.objects.filter(
            shelter_id=resp.data["id"], is_active=True
        ).values_list("user_id", flat=True))
        self.assertEqual(granted, {self.organizer.id, coord_only.id})

    def test_inactive_shelter_listed_for_organizer_only(self):
        closed = Shelter.objects.create(
            name="Closed Shelter", program=self.program,
            is_active=False)
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/shelters/?program={self.program.slug}"
            "&include_inactive=true")
        self.assertIn(str(closed.id), [r["id"] for r in resp.data])
        auth(self.client, self.guest_user)
        resp = self.client.get(
            f"/api/v1/shelters/?program={self.program.slug}"
            "&include_inactive=true")
        self.assertNotIn(str(closed.id), [r["id"] for r in resp.data])


class QueueOfferWaitlistTests(Dec23Base):
    def test_mark_ready_without_pics_needs_reason(self):
        shift = self.sunday(days=-7, status=Shift.Status.WAITING_FOR_PICS)
        ShiftOffer.objects.create(
            shift=shift, family=self.host,
            status=ShiftOffer.Status.ACCEPTED,
            role=ShiftOffer.Role.COOK_DELIVERY)
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/post/",
            {"action": "mark_ready_without_pics"}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/post/",
            {"action": "mark_ready_without_pics",
             "reason": "Host phone was lost"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.READY_FOR_POST)
        self.assertIn("Host phone was lost", shift.notes)

    def test_caption_regenerates_from_typed_name(self):
        shift = self.sunday(days=-7, status=Shift.Status.READY_FOR_POST)
        ShiftOffer.objects.create(
            shift=shift, family=self.host,
            status=ShiftOffer.Status.ACCEPTED,
            role=ShiftOffer.Role.COOK_DELIVERY)
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/shifts/{shift.id}/post/?family_name=Sharma+Family")
        self.assertIn("Sharma Family", resp.data["caption"])

    def test_organizer_offer_nudge_withdraw_and_expiry(self):
        shift = self.sunday()
        offer = ShiftOffer.objects.create(
            shift=shift, family=self.guest,
            status=ShiftOffer.Status.OFFERED)
        auth(self.client, self.organizer)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(len(resp.data["offers"]), 1)
        self.assertTrue(resp.data["offers"][0]["expires_at"])
        resp = self.client.post(f"/api/v1/offers/{offer.id}/nudge/",
                                {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.post(f"/api/v1/offers/{offer.id}/withdraw/",
                                {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        offer.refresh_from_db()
        self.assertEqual(offer.status, ShiftOffer.Status.CANCELLED)

    def test_waitlist_offer_next_removed(self):
        entry = WaitlistEntry.objects.create(
            family=self.guest, shelter=self.shelter,
            program=self.program, status=WaitlistEntry.Status.WAITING)
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/waitlist/{entry.id}/offer-next/", {}, format="json")
        self.assertEqual(resp.status_code, 410, resp.data)
        entry.refresh_from_db()
        self.assertEqual(entry.status, WaitlistEntry.Status.WAITING)


class PhotoJoinMenuTests(Dec23Base):
    def test_photo_delete_own_host_organizer_only(self):
        shift = self.sunday(days=-7)
        assign_family(shift, self.host, "cook")
        photo = Photo.objects.create(
            uploaded_by=self.guest_user, shift=shift,
            image_url="https://example.com/a.jpg",
            consent_confirmed=True)
        auth(self.client, self.driver_user)
        resp = self.client.delete(f"/api/v1/photos/{photo.id}/")
        self.assertEqual(resp.status_code, 403)
        auth(self.client, self.host_user)
        resp = self.client.delete(f"/api/v1/photos/{photo.id}/")
        self.assertEqual(resp.status_code, 204)

    def test_join_withdraw_removed(self):
        party = CookingParty.objects.create(
            host_family=self.host, program=self.program,
            date=self.today + timedelta(days=7))
        join = JoinRequest.objects.create(
            party=party, family=self.guest)
        auth(self.client, self.guest_user)
        resp = self.client.post(
            f"/api/v1/join-requests/{join.id}/withdraw/", {},
            format="json")
        self.assertEqual(resp.status_code, 410, resp.data)
        self.assertEqual(resp.data["code"], "cook_together_removed")

    def test_menu_item_serves_required(self):
        auth(self.client, self.organizer)
        resp = self.client.post("/api/v1/menus/", {
            "name": "Lemon Rice", "program": self.program.slug},
            format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        resp = self.client.post("/api/v1/menus/", {
            "name": "Lemon Rice", "program": self.program.slug,
            "serves": 25}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["serves"], 25)


class FamilyEditChildTests(Dec23Base):
    def test_family_save_refetch_shows_new_names(self):
        auth(self.client, self.host_user)
        resp = self.client.patch("/api/v1/families/me/", {
            "name": "Renamed Host Family"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.client.get("/api/v1/families/me/")
        self.assertEqual(resp.data["name"], "Renamed Host Family")

    def test_child_toggle_clears_phone_and_login(self):
        from apps.families.models import FamilyMember
        child = FamilyMember.objects.create(
            family=self.host, name="Young Host", relationship="child",
            phone="+14255550999")
        auth(self.client, self.host_user)
        resp = self.client.patch(
            f"/api/v1/families/me/members/{child.id}/",
            {"name": "Young Host", "is_minor_override": True},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        child.refresh_from_db()
        self.assertTrue(child.is_minor)
        self.assertFalse(child.phone)
        self.assertIsNone(child.user_id)

    def test_organizer_member_child_toggle(self):
        from apps.families.models import FamilyMember
        member = FamilyMember.objects.create(
            family=self.guest, name="Guest Teen", relationship="child",
            phone="+14255550998")
        auth(self.client, self.organizer)
        resp = self.client.patch(
            f"/api/v1/programs/{self.program.slug}/members/"
            f"{self.guest.id}/family-members/{member.id}/",
            {"name": "Guest Teen", "is_minor_override": True},
            format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        member.refresh_from_db()
        self.assertTrue(member.is_minor)
        self.assertFalse(member.phone)


class SundayStageDateTests(Dec23Base):
    """Actions are a strict function of stage + date: a future
    Sunday never reads as waiting/ready/completed."""

    def test_future_past_stages_read_confirmed(self):
        for i, status in enumerate((Shift.Status.WAITING_FOR_PICS,
                       Shift.Status.READY_FOR_POST,
                       Shift.Status.COMPLETED)):
            shift = self.sunday(days=7 + i, status=status)
            self.assertEqual(shift.lifecycle_stage, "confirmed", status)
            self.assertEqual(shift.lifecycle_label, "Confirmed")

    def test_past_stages_still_read_past(self):
        for i, (status, stage) in enumerate((
                (Shift.Status.WAITING_FOR_PICS, "waiting_for_pics"),
                (Shift.Status.READY_FOR_POST, "ready_for_post"),
                (Shift.Status.COMPLETED, "completed"))):
            shift = self.sunday(days=-7 - i, status=status)
            self.assertEqual(shift.lifecycle_stage, stage, status)

    def test_future_assigned_confirmed_past_assigned_waiting(self):
        self.assertEqual(
            self.sunday(days=7, status=Shift.Status.ASSIGNED)
            .lifecycle_stage, "confirmed")
        self.assertEqual(
            self.sunday(days=-7, status=Shift.Status.ASSIGNED)
            .lifecycle_stage, "waiting_for_pics")
        self.assertEqual(
            self.sunday(days=14).lifecycle_stage, "unassigned")


class DefaultMenuSuppliesTests(Dec23Base):
    def test_cook_confirmed_gets_default_menu_and_checklist(self):
        # Phase 3: default menu only after host picks in_app.
        from apps.shifts.models import MenuItem
        for name, cat in (("Rajma Masala", "main"),
                          ("Jeera Rice", "bread"),
                          ("Mixed Vegetable Sabzi", "side")):
            MenuItem.objects.update_or_create(
                name=name, program=None, defaults={
                    "category": cat, "serves": 50,
                    "ingredients": "Rajma (kidney beans, dry) 4 kg",
                    "supplies": "Large cooking pot 1"})
        shift = self.sunday(days=7)
        shift.meals_needed = 120
        shift.save(update_fields=["meals_needed"])
        assign_family(shift, self.host, "cook_delivery", notify=False)
        shift.refresh_from_db()
        self.assertEqual(shift.menu_mode, "unset")
        self.assertFalse(shift.menu_items.exists())
        auth(self.client, self.host_user)
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/menu/",
            {"menu_mode": "in_app"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        shift.refresh_from_db()
        self.assertEqual(
            {m.name for m in shift.menu_items.all()},
            {"Rajma Masala", "Jeera Rice", "Mixed Vegetable Sabzi"})
        auth(self.client, self.host_user)
        resp = self.client.get(f"/api/v1/shifts/{shift.id}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        lines = resp.data["supplies_checklist"]
        labels = [line["label"] for line in lines]
        # 120 meals / 50 per batch = 3 batches, quantities scale.
        self.assertIn("Rajma (kidney beans, dry) 12 kg", labels)
        # Packing scaled to meals.
        self.assertIn("Bento boxes 120", labels)
        self.assertIn("Foil trays 5", labels)
        self.assertIn("Foil tray covers 5", labels)
        self.assertIn("Napkins 120 (if shelter needs)", labels)
        # Checkoff persists.
        key = next(line["key"] for line in lines
                   if line["label"] == "Bento boxes 120")
        resp = self.client.post(
            f"/api/v1/shifts/{shift.id}/supplies/",
            {"key": key, "checked": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        checked = {line["key"]: line["checked"]
                   for line in resp.data["supplies_checklist"]}
        self.assertTrue(checked[key])

    def test_default_menu_never_overwrites_host_choice(self):
        from apps.shifts.models import MenuItem
        pizza, _ = MenuItem.objects.get_or_create(
            name="Pizza (restaurant order)", program=None,
            defaults={"category": "main", "serves": 50})
        shift = self.sunday(days=7)
        shift.menu_items.set([pizza])
        assign_family(shift, self.host, "cook", notify=False)
        self.assertEqual([m.name for m in shift.menu_items.all()],
                         ["Pizza (restaurant order)"])
