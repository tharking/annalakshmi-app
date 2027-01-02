"""Host workspace PR2-5 (Kamal, Jan 1 2027). Fictional data only."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.core.tests import AnnalakshmiAPITestCase, join_program, make_family
from apps.programs.models import get_default_program
from apps.shelters.models import Shelter

from .models import Shift, ShiftOffer
from .serializers import ShiftSerializer
from .services import assign_family, slot_open


class HostPlanTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Plan Shelter", program=self.program, meals_needed=30)
        self.today = timezone.localdate()
        self.host_user = User.objects.create_user(
            phone="+14255550901", name="Plan Host")
        self.host, _ = make_family(
            "Plan Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.host.zelle_handle = "family-default-zelle"
        self.host.save()
        self.other_user = User.objects.create_user(
            phone="+14255550902", name="Plan Other")
        self.other, _ = make_family(
            "Plan Other Family", phone=self.other_user.phone,
            user=self.other_user)
        join_program(self.other, self.program)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=30, supply_list=["Foil trays"])
        assign_family(self.shift, self.host, "cook",
                      notify=False, group_nearby=False)
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_host_plan_ring_scoping_and_signup_payment(self):
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/", {
                "cooking_location_type": "other",
                "cooking_location_text": "Community hall kitchen",
                "pickup_time": "10:30",
                "pickup_place": "Hall side door",
                "pickup_note": "Ring the bell",
                "payment_scope": "signup_only",
                "signup_paypal_handle": "signup-only-paypal",
                "contributor_cap": 1,
            }, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        plan = resp.data["host_plan"]
        self.assertEqual(plan["pickup_place"], "Hall side door")
        self.assertEqual(plan["shelters"][0]["meals_needed"], 30)
        self.assertEqual(
            resp.data["payment_handles"]["paypal"],
            "signup-only-paypal")
        self.assertEqual(
            resp.data["payment_handles"]["scope"], "signup_only")
        # Ring 1 browsing: toggles/cap only, no pickup/payment.
        self.shift.refresh_from_db()
        browsing = ShiftSerializer(
            self.shift, context={"user": self.other_user}).data
        self.assertEqual(browsing["host_plan"]["pickup_place"], "")
        self.assertIsNone(browsing["host_plan"]["pickup_time"])
        self.assertIsNone(browsing["payment_handles"])
        self.assertEqual(browsing["host_plan"]["contributor_cap"], 1)

    def test_cap_and_toggles_enforced_on_instant_join(self):
        self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributor_cap": 1}, format="json")
        assign_family(self.shift, self.other, "contributor",
                      notify=False, group_nearby=False)
        self.shift.refresh_from_db()
        self.assertFalse(slot_open(self.shift, "contributor"))
        third_user = User.objects.create_user(
            phone="+14255550903", name="Plan Third")
        third, _ = make_family(
            "Plan Third Family", phone=third_user.phone,
            user=third_user)
        join_program(third, self.program)
        token, _ = Token.objects.get_or_create(user=third_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/apply/",
            {"role": "contributor"}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("full", resp.data["detail"])
        # Cap below current contributors is refused.
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributor_cap": 0}, format="json")
        self.assertEqual(resp.status_code, 400)
        # Closing delivery blocks delivery join, not host+delivery.
        self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"delivery_help_needed": False}, format="json")
        self.shift.refresh_from_db()
        self.assertFalse(self.shift.delivery_open)
        self.assertFalse(slot_open(self.shift, "delivery"))

    def test_only_host_or_organizer_edits_and_handed_over(self):
        token, _ = Token.objects.get_or_create(user=self.other_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributors_open": False}, format="json")
        self.assertEqual(resp.status_code, 403)
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/handed-over/", {},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["host_plan"]["handed_over"])
        self.assertTrue(ShiftOffer.objects.filter(
            shift=self.shift, family=self.host,
            status="accepted").exists())


class TeamInviteTests(HostPlanTests):
    def _family(self, name, phone):
        user = User.objects.create_user(phone=phone, name=name)
        fam, _ = make_family(name + " Family", phone=phone, user=user)
        join_program(fam, self.program)
        return user, fam

    def test_host_invites_contributor_pending_count_only(self):
        _u, friend = self._family("Team Friend", "+14255550911")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/team-invites/",
            {"family_ids": [str(friend.id)], "role": "contributor"},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["created_count"], 1)
        self.assertEqual(resp.data["pending_invite_count"], 1)
        self.assertNotIn("invites", resp.data)
        self.assertNotIn("invite_history", resp.data)
        offer = ShiftOffer.objects.get(
            shift=self.shift, family=friend)
        self.assertEqual(offer.source, "host")
        self.assertEqual(offer.status, "offered")
        # Nobody auto-added.
        self.assertFalse(ShiftOffer.objects.filter(
            shift=self.shift, family=friend,
            status="accepted").exists())
        # Non-host cannot invite.
        token, _ = Token.objects.get_or_create(user=self.other_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/team-invites/",
            {"family_ids": [str(friend.id)], "role": "delivery"},
            format="json")
        self.assertEqual(resp.status_code, 403)

    def test_closed_role_and_test_family_skipped(self):
        _u, friend = self._family("Team Closed", "+14255550912")
        self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributors_open": False}, format="json")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/team-invites/",
            {"family_ids": [str(friend.id)], "role": "contributor"},
            format="json")
        self.assertEqual(resp.status_code, 400)
        self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"contributors_open": True}, format="json")
        _u2, demo = self._family("Team Demo", "+14255550913")
        demo.is_demo = True
        demo.save(update_fields=["is_demo"])
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/team-invites/",
            {"family_ids": [str(demo.id)], "role": "contributor"},
            format="json")
        self.assertEqual(resp.data["created_count"], 0)
        self.assertEqual(resp.data["skipped"][0]["reason"],
                         "test_family_hidden")

    def test_host_accept_notifies_pending_not_auto_adds(self):
        from apps.communications.models import AppNotification

        from .services import accept_offer, create_invite

        shift2 = Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=14), meals_needed=30)
        _u1, first = self._family("Auto First", "+14255550914")
        _u2, second = self._family("Auto Second", "+14255550915")
        offer1 = create_invite(shift2, first, role="cook",
                               source="auto")
        offer2 = create_invite(shift2, second, role="cook",
                               source="auto")
        accept_offer(offer1, group_nearby=False, role="cook")
        offer2.refresh_from_db()
        self.assertEqual(offer2.status, "offered")
        self.assertFalse(ShiftOffer.objects.filter(
            shift=shift2, family=second,
            status="accepted").exists())
        bodies = " ".join(AppNotification.objects.filter(
            family=second).values_list("body", flat=True))
        self.assertIn("may choose", bodies)
        self.assertIn("Nothing is assigned unless you accept",
                      bodies)


class MessageTeamTests(HostPlanTests):
    def test_free_text_team_message_and_ring(self):
        from apps.communications.models import AppNotification

        assign_family(self.shift, self.other, "contributor",
                      notify=False, group_nearby=False)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/message-team/",
            {"text": "Running 15 min late, pickup at 11:30"},
            format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["messages_remaining_today"], 9)
        self.assertNotIn("message_presets", resp.data)
        # Text lands in team inbox; activity summary is
        # content-free.
        bodies = " ".join(AppNotification.objects.filter(
            family=self.other).values_list("body", flat=True))
        self.assertIn("Running 15 min late", bodies)
        self.assertTrue(all(
            "Running 15" not in a["summary"]
            for a in resp.data["activity"]))
        # Contributor can send too; browsing cannot.
        token, _ = Token.objects.get_or_create(user=self.other_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/message-team/",
            {"text": "I will bring extra trays"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/activity/")
        self.assertTrue(resp.data["can_message_team"])
        # Empty / overlong refused.
        for bad in ("", "x" * 501):
            resp = self.client.post(
                f"/api/v1/shifts/{self.shift.id}/message-team/",
                {"text": bad}, format="json")
            self.assertEqual(resp.status_code, 400)
        third_user = User.objects.create_user(
            phone="+14255550921", name="Msg Third")
        third, _ = make_family(
            "Msg Third Family", phone=third_user.phone,
            user=third_user)
        join_program(third, self.program)
        token, _ = Token.objects.get_or_create(user=third_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/message-team/",
            {"text": "Hello team"}, format="json")
        self.assertEqual(resp.status_code, 403)
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/activity/")
        self.assertEqual(resp.status_code, 403)

    def test_host_plan_change_logged(self):
        self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/host-plan/",
            {"pickup_note": "Side door"}, format="json")
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/activity/")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(any(
            a["kind"] == "host_plan" for a in resp.data["activity"]))


class WrapUpTests(HostPlanTests):
    def _organizer(self):
        user = User.objects.create_user(
            phone="+14255550931", name="Wrap Organizer")
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        token, _ = Token.objects.get_or_create(user=user)
        return user, token.key

    def test_thank_you_preview_and_flag_pic(self):
        from .models import Photo

        photo = Photo.objects.create(
            shift=self.shift, image_url="https://example.org/p.jpg",
            consent_confirmed=True, selected_for_post=True)
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/thank-you-preview/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["organizer_posts"])
        self.assertTrue(resp.data["can_flag_pic"])
        self.assertEqual(len(resp.data["photos"]), 1)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}"
            "/thank-you-preview/flag-pic/",
            {"photo_id": str(photo.id), "reason": "Blurry"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(
            resp.data["photos"][0]["flagged_for_removal"])
        photo.refresh_from_db()
        # Flagging does not deselect: organizer decides.
        self.assertTrue(photo.selected_for_post)
        token, _ = Token.objects.get_or_create(user=self.other_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/thank-you-preview/")
        self.assertEqual(resp.status_code, 403)

    def test_organizer_direct_edits_no_change_requests(self):
        assign_family(self.shift, self.other, "contributor",
                      notify=False, group_nearby=False)
        # Change requests are gone.
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/change-requests/",
            {"kind": "meals", "proposed_meals": 40}, format="json")
        self.assertEqual(resp.status_code, 404)
        # Host cannot organizer-edit; organizer can, directly.
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/organizer-edit/",
            {"meals_needed": 40}, format="json")
        self.assertEqual(resp.status_code, 403)
        _org, key = self._organizer()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        new_date = self.today + timedelta(days=14)
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/organizer-edit/",
            {"meals_needed": 40, "date": new_date.isoformat()},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.meals_needed, 40)
        self.assertEqual(self.shift.date, new_date)
        # Date conflict is a plain 409.
        Shift.objects.create(
            shelter=self.shelter,
            date=self.today + timedelta(days=21))
        resp = self.client.patch(
            f"/api/v1/shifts/{self.shift.id}/organizer-edit/",
            {"date": (self.today + timedelta(days=21)).isoformat()},
            format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("already has a Signup", resp.data["detail"])
        # Host removes contributor directly; not the host.
        token, _ = Token.objects.get_or_create(user=self.host_user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/remove-team-member/",
            {"family_id": str(self.host.id), "role": "cook"},
            format="json")
        self.assertEqual(resp.status_code, 409)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/remove-team-member/",
            {"family_id": str(self.other.id),
             "role": "contributor"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(ShiftOffer.objects.filter(
            shift=self.shift, family=self.other,
            role="contributor", status="accepted").exists())

    def test_organizer_add_shelter_and_soft_cancel(self):
        _org, key = self._organizer()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        extra = Shelter.objects.create(
            name="Extra Shelter", program=self.program,
            meals_needed=25)
        # No Signup that day: organizer add creates + links it.
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/add-shelter/",
            {"shelter_id": str(extra.id)}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["shift"]["total_meals"], 55)
        # Already on the Signup: plain refusal.
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/add-shelter/",
            {"shelter_id": str(extra.id)}, format="json")
        self.assertEqual(resp.status_code, 409)
        # Hosted shelter that day: refuse, do not steal it.
        hosted = Shelter.objects.create(
            name="Hosted Shelter", program=self.program,
            meals_needed=20)
        other_shift = Shift.objects.create(
            shelter=hosted, date=self.shift.date, meals_needed=20)
        assign_family(other_shift, self.other, "cook",
                      notify=False, group_nearby=False)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/add-shelter/",
            {"shelter_id": str(hosted.id)}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("already has a family", resp.data["detail"])
        # Soft cancel keeps the row, closes offers.
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/cancel/", {},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.status, "cancelled")
        self.assertEqual(self.shift.cancellation_source,
                         "organizer")
        self.assertFalse(ShiftOffer.objects.filter(
            shift=self.shift, status="accepted").exists())
