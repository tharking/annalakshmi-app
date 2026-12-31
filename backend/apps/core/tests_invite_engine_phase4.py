"""Invite engine Phase 4: generic organizer invite link.

Fictional data only. Covers: hashed token (never stored plain),
7-day/10-use defaults, coordinator-only CRUD, revoke/rotate,
expiry/max-uses, public landing safe fields (never address,
phone, or payment handles), redemption for an existing member
and for a new family (membership joins on redeem), blocked
numbers, and filled-role contributor/alternate offer (no
waitlist).
"""
import hashlib
import json
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.programs.models import (
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts import invite_links
from apps.shifts.models import (
    Shift,
    ShiftOffer,
    SignupInviteLink,
    SignupInviteLinkRedemption,
)
from apps.shifts.services import assign_family

from .tests import AnnalakshmiAPITestCase, join_program, make_family
from .tests_host_menu import auth

PRIVATE_STRINGS = (
    "9 Private Host Lane",          # host home address
    "host-zelle-fictional@example.invalid",
    "@host-venmo-fictional",
    "host-paypal-fictional",
    "1 Shelter Secret Road",        # shelter address
    "+14255550199",                 # shelter contact phone
)


class Phase4Base(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Phase Four Shelter", program=self.program,
            meals_needed=40, address="1 Shelter Secret Road",
            contact_name="Shelter Contact",
            contact_phone="+14255550199")
        self.organizer = User.objects.create_user(
            phone="+14255550110", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=10),
            meals_needed=40)

    def make_member(self, name, phone, join=True):
        user = User.objects.create_user(phone=phone, name=name)
        family, _ = make_family(
            f"{name} Family", phone=phone, user=user,
            address="9 Private Host Lane")
        if join:
            join_program(family, self.program)
        return user, family

    def create_link(self, user=None, shift=None, **body):
        auth(self.client, user or self.organizer)
        return self.client.post(
            f"/api/v1/shifts/{(shift or self.shift).id}/invite-links/",
            body, format="json")

    def landing(self, token):
        self.client.credentials()
        return self.client.get(f"/api/v1/invite-links/{token}/")

    def redeem(self, token, user, **body):
        auth(self.client, user)
        return self.client.post(
            f"/api/v1/invite-links/{token}/redeem/", body,
            format="json")


class LinkEstimateTests(Phase4Base):
    def test_validate_before_claiming_link_and_save_once(self):
        token = self.create_link(max_uses=1).data["token"]
        user, family = self.make_member("Robin", "+14255550183")
        for role, value in (("delivery", 5), ("cook", "bad")):
            response = self.redeem(token, user, role=role, meals_pledged=value)
            self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(ShiftOffer.objects.filter(family=family).exists())
        response = self.redeem(token, user, role="cook", meals_pledged=15, people_attending=2)
        self.assertEqual(response.status_code, 200, response.data)
        offer = ShiftOffer.objects.get(shift=self.shift, family=family, status="accepted")
        self.assertEqual((offer.meals_pledged, offer.people_attending), (15, 2))


class CreateLinkTests(Phase4Base):
    def test_defaults_and_token_hashed_not_stored_plain(self):
        before = timezone.now()
        resp = self.create_link(label="Mill Creek neighbours")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["role_intent"], "any")
        self.assertEqual(resp.data["label"], "Mill Creek neighbours")
        self.assertEqual(resp.data["max_uses"], 10)
        self.assertEqual(resp.data["uses"], 0)
        self.assertEqual(resp.data["status"], "active")
        token = resp.data["token"]
        self.assertTrue(resp.data["url"].endswith(f"/invite/{token}"))
        self.assertEqual(resp.data["deep_link"],
                         f"annalakshmi://invite/{token}")
        link = SignupInviteLink.objects.get(pk=resp.data["id"])
        self.assertNotEqual(link.token_hash, token)
        self.assertEqual(
            link.token_hash,
            hashlib.sha256(token.encode()).hexdigest())
        for value in vars(link).values():
            self.assertNotIn(token, str(value))
        # Default expiry: 7 days (Signup is 10 days out).
        self.assertGreaterEqual(
            link.expires_at,
            before + timedelta(days=7) - timedelta(minutes=1))
        self.assertLessEqual(
            link.expires_at, timezone.now() + timedelta(days=7))
        self.assertEqual(link.created_by, self.organizer)
        self.assertEqual(link.shift, self.shift)
        self.assertEqual(link.program, self.program)

    def test_expiry_capped_at_signup_date_end(self):
        soon = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=3),
            meals_needed=40)
        resp = self.create_link(shift=soon)
        self.assertEqual(resp.status_code, 201, resp.data)
        link = SignupInviteLink.objects.get(pk=resp.data["id"])
        self.assertEqual(timezone.localtime(link.expires_at).date(),
                         soon.date)
        self.assertLess(link.expires_at,
                        timezone.now() + timedelta(days=7))

    def test_role_intent_cook_maps_to_host_and_bad_values_400(self):
        resp = self.create_link(role_intent="cook")
        self.assertEqual(resp.data["role_intent"], "host")
        resp = self.create_link(role_intent="bogus")
        self.assertEqual(resp.status_code, 400)
        resp = self.create_link(max_uses=0)
        self.assertEqual(resp.status_code, 400)

    def test_coordinator_only_and_list_never_carries_token(self):
        volunteer, _family = self.make_member(
            "Volunteer", "+14255550111")
        resp = self.create_link(user=volunteer)
        self.assertEqual(resp.status_code, 403)
        # Coordinator of a different shelter: also refused.
        other_shelter = Shelter.objects.create(
            name="Other Shelter", program=self.program,
            meals_needed=20)
        other_coord = User.objects.create_user(
            phone="+14255550112", name="Other Coordinator")
        CoordinatorAssignment.objects.create(
            user=other_coord, shelter=other_shelter)
        resp = self.create_link(user=other_coord)
        self.assertEqual(resp.status_code, 403)
        # Coordinator of this shelter may create.
        coord = User.objects.create_user(
            phone="+14255550113", name="Coordinator")
        CoordinatorAssignment.objects.create(
            user=coord, shelter=self.shelter)
        resp = self.create_link(user=coord)
        self.assertEqual(resp.status_code, 201, resp.data)
        token = resp.data["token"]
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/invite-links/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(len(resp.data["links"]), 1)
        row = resp.data["links"][0]
        self.assertNotIn("token", row)
        self.assertNotIn("url", row)
        self.assertNotIn(token, json.dumps(resp.data, default=str))
        auth(self.client, volunteer)
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/invite-links/")
        self.assertEqual(resp.status_code, 403)


class RevokeRotateTests(Phase4Base):
    def test_revoke_then_rotate_keeps_revoked(self):
        resp = self.create_link()
        link_id, token = resp.data["id"], resp.data["token"]
        self.assertEqual(self.landing(token).status_code, 200)
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/invite-links/{link_id}/revoke/", {},
            format="json")
        self.assertEqual(resp.data["status"], "revoked")
        landing = self.landing(token)
        self.assertEqual(landing.data["status"], "revoked")
        user, _family = self.make_member("Late", "+14255550114")
        resp = self.redeem(token, user, role="contributor")
        self.assertEqual(resp.status_code, 410, resp.data)
        self.assertEqual(resp.data["code"], "link_revoked")
        # Rotate mints a new token; old one is dead, and the
        # revoked state survives rotation.
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/invite-links/{link_id}/rotate/", {},
            format="json")
        new_token = resp.data["token"]
        self.assertNotEqual(new_token, token)
        self.assertEqual(resp.data["status"], "revoked")
        self.assertEqual(self.landing(token).status_code, 404)
        self.assertEqual(self.landing(new_token).data["status"],
                         "revoked")
        audit = SignupInviteLinkRedemption.objects.get()
        self.assertEqual(audit.outcome, "link_inactive")

    def test_rotate_active_link_old_token_dead_new_works(self):
        resp = self.create_link()
        link_id, token = resp.data["id"], resp.data["token"]
        auth(self.client, self.organizer)
        resp = self.client.post(
            f"/api/v1/invite-links/{link_id}/rotate/", {},
            format="json")
        self.assertEqual(resp.data["status"], "active")
        self.assertEqual(self.landing(token).status_code, 404)
        self.assertEqual(
            self.landing(resp.data["token"]).status_code, 200)


class PublicLandingTests(Phase4Base):
    def test_landing_safe_fields_only(self):
        host_user, host = self.make_member("Host", "+14255550115")
        host.zelle_handle = "host-zelle-fictional@example.invalid"
        host.venmo_handle = "@host-venmo-fictional"
        host.paypal_handle = "host-paypal-fictional"
        host.save()
        assign_family(self.shift, host, "cook", notify=False)
        resp = self.create_link(role_intent="contributor")
        landing = self.landing(resp.data["token"])
        self.assertEqual(landing.status_code, 200, landing.data)
        self.assertEqual(
            set(landing.data),
            {"date", "shelters", "total_meals", "open_roles",
             "host_family_name", "role_intent", "label", "status",
             "expires_at"})
        self.assertEqual(landing.data["date"],
                         self.shift.date.isoformat())
        self.assertEqual(landing.data["shelters"],
                         [{"name": "Phase Four Shelter",
                           "meals_needed": 40}])
        self.assertEqual(landing.data["total_meals"], 40)
        self.assertEqual(landing.data["open_roles"],
                         ["contributor", "delivery"])
        self.assertEqual(landing.data["host_family_name"],
                         "Host Family")
        blob = json.dumps(landing.data)
        for private in PRIVATE_STRINGS + (host_user.phone,):
            self.assertNotIn(private, blob)

    def test_unknown_token_404(self):
        resp = self.landing("not-a-real-token")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.data["code"], "link_not_found")


class RedeemTests(Phase4Base):
    def test_existing_member_one_tap_lands_in_team_source_link(self):
        user, family = self.make_member("Existing", "+14255550116")
        token = self.create_link(role_intent="delivery").data["token"]
        # Intent supplies the role: no role pick needed.
        resp = self.redeem(token, user)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["role"], "delivery")
        self.assertFalse(resp.data["joined_program"])
        offer = ShiftOffer.objects.get(family=family)
        self.assertEqual(offer.status, "accepted")
        self.assertEqual(offer.role, "delivery")
        self.assertEqual(offer.source, "link")
        link = SignupInviteLink.objects.get()
        self.assertEqual(link.uses, 1)
        audit = SignupInviteLinkRedemption.objects.get()
        self.assertEqual(audit.outcome, "accepted")
        self.assertEqual(audit.family, family)
        self.assertEqual(audit.offer, offer)
        # Second tap: already on the team, no extra use burned.
        resp = self.redeem(token, user, role="delivery")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["already_team"])
        link.refresh_from_db()
        self.assertEqual(link.uses, 1)

    def test_new_family_joins_program_then_team(self):
        user, family = self.make_member(
            "Newcomer", "+14255550117", join=False)
        self.assertFalse(ProgramMembership.objects.filter(
            program=self.program, family=family).exists())
        token = self.create_link().data["token"]
        resp = self.redeem(token, user, role="host")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["joined_program"])
        membership = ProgramMembership.objects.get(
            program=self.program, family=family)
        self.assertEqual(membership.status, "active")
        self.assertEqual(membership.joined_via, "invite_link")
        offer = ShiftOffer.objects.get(family=family)
        self.assertEqual((offer.role, offer.source), ("cook", "link"))
        audit = SignupInviteLinkRedemption.objects.get()
        self.assertTrue(audit.joined_program)

    def test_removed_membership_reactivated_on_redeem(self):
        user, family = self.make_member("Returning", "+14255550118")
        ProgramMembership.objects.filter(family=family).update(
            status="removed")
        token = self.create_link().data["token"]
        resp = self.redeem(token, user, role="contributor")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["joined_program"])
        self.assertEqual(ProgramMembership.objects.get(
            family=family).status, "active")

    def test_any_intent_requires_role_pick(self):
        user, _family = self.make_member("Picker", "+14255550119")
        token = self.create_link().data["token"]
        resp = self.redeem(token, user)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "role_required")
        self.assertEqual(resp.data["open_roles"],
                         ["host", "contributor", "delivery"])
        self.assertEqual(SignupInviteLink.objects.get().uses, 0)

    def test_specific_intent_rejects_other_role(self):
        user, _family = self.make_member("Intent", "+14255550120")
        token = self.create_link(role_intent="host").data["token"]
        resp = self.redeem(token, user, role="delivery")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "role_not_in_intent")
        self.assertEqual(SignupInviteLink.objects.get().uses, 0)

    def test_host_intent_filled_falls_back_to_contributor(self):
        _host_user, host = self.make_member("Host", "+14255550124")
        assign_family(self.shift, host, "cook", notify=False)
        user, family = self.make_member("Fallback", "+14255550125")
        token = self.create_link(role_intent="host").data["token"]
        resp = self.redeem(token, user, role="contributor")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(ShiftOffer.objects.get(
            family=family).role, "contributor")

    def test_blocked_family_refused_and_audited_no_use_burned(self):
        user, family = self.make_member("Blocked", "+14255550121")
        self.program.blocked_phone_numbers = [user.phone]
        self.program.save(update_fields=["blocked_phone_numbers"])
        token = self.create_link().data["token"]
        resp = self.redeem(token, user, role="contributor")
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "number_blocked")
        self.assertEqual(SignupInviteLink.objects.get().uses, 0)
        self.assertFalse(ShiftOffer.objects.filter(
            family=family, status="accepted").exists())
        audit = SignupInviteLinkRedemption.objects.get()
        self.assertEqual(audit.outcome, "blocked")

    def test_filled_host_offers_contributor_and_alternate(self):
        _host_user, host = self.make_member("Host", "+14255550122")
        assign_family(self.shift, host, "cook", notify=False)
        alternate = Shift.objects.create(
            shelter=self.shelter,
            date=self.shift.date + timedelta(days=7),
            meals_needed=40)
        user, family = self.make_member("Hopeful", "+14255550123")
        token = self.create_link().data["token"]
        resp = self.redeem(token, user, role="host")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "role_filled")
        self.assertTrue(resp.data["contributor_open"])
        self.assertIn("contributor", resp.data["open_roles"])
        self.assertEqual(resp.data["alternates"][0]["shift_id"],
                         str(alternate.id))
        self.assertNotIn("waitlist", json.dumps(resp.data).lower())
        # No use burned, no silent waitlist/team row.
        self.assertEqual(SignupInviteLink.objects.get().uses, 0)
        self.assertFalse(ShiftOffer.objects.filter(
            family=family, status="accepted").exists())
        audit = SignupInviteLinkRedemption.objects.get()
        self.assertEqual(audit.outcome, "role_filled")
        # The contributor offer works on the same link.
        resp = self.redeem(token, user, role="contributor")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(SignupInviteLink.objects.get().uses, 1)

    def test_contributor_unlimited_beyond_old_cap(self):
        for index in range(8):
            _user, family = self.make_member(
                f"Helper{index}", f"+1425555013{index}")
            ShiftOffer.objects.create(
                shift=self.shift, family=family, role="contributor",
                status="accepted", accepted_role="contributor",
                source="manual")
        user, _family = self.make_member("Ninth", "+14255550140")
        token = self.create_link().data["token"]
        resp = self.redeem(token, user, role="contributor")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(SignupInviteLink.objects.get().uses, 1)

    def test_expired_and_exhausted_links_refuse(self):
        user, _family = self.make_member("First", "+14255550141")
        second, _family2 = self.make_member("Second", "+14255550142")
        token = self.create_link(max_uses=1).data["token"]
        resp = self.redeem(token, user, role="contributor")
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.redeem(token, second, role="contributor")
        self.assertEqual(resp.status_code, 410, resp.data)
        self.assertEqual(resp.data["code"], "link_exhausted")
        link = SignupInviteLink.objects.get()
        self.assertEqual((link.uses, link.max_uses), (1, 1))
        # Expiry: move expires_at into the past.
        link.expires_at = timezone.now() - timedelta(minutes=1)
        link.save(update_fields=["expires_at"])
        self.assertEqual(link.status, "expired")
        resp = self.redeem(token, second, role="delivery")
        self.assertEqual(resp.status_code, 410, resp.data)
        self.assertEqual(resp.data["code"], "link_expired")
        outcomes = list(SignupInviteLinkRedemption.objects
                        .order_by("created_at")
                        .values_list("outcome", flat=True))
        self.assertEqual(outcomes,
                         ["accepted", "link_inactive", "link_inactive"])

    def test_organizer_list_shows_redemptions(self):
        user, _family = self.make_member("Joiner", "+14255550143")
        token = self.create_link(label="Neighbours").data["token"]
        self.redeem(token, user, role="contributor")
        auth(self.client, self.organizer)
        resp = self.client.get(
            f"/api/v1/shifts/{self.shift.id}/invite-links/")
        row = resp.data["links"][0]
        self.assertEqual(row["uses"], 1)
        self.assertEqual(row["remaining_uses"], 9)
        self.assertEqual(len(row["redemptions"]), 1)
        redemption = row["redemptions"][0]
        self.assertEqual(redemption["family_name"], "Joiner Family")
        self.assertEqual(redemption["role"], "contributor")
        self.assertEqual(redemption["outcome"], "accepted")

    def test_service_create_on_linked_shift_uses_primary(self):
        # A link created from a linked shift anchors to primary.
        linked = Shift.objects.create(
            shelter=Shelter.objects.create(
                name="Linked Shelter", program=self.program,
                meals_needed=25),
            date=self.shift.date, meals_needed=25,
            primary_shift=self.shift)
        link, raw = invite_links.create_invite_link(
            linked, created_by=self.organizer)
        self.assertEqual(link.shift, self.shift)
        payload = invite_links.public_landing_payload(link)
        self.assertEqual(payload["total_meals"], 65)
        self.assertEqual(len(payload["shelters"]), 2)
        self.assertTrue(raw)


class SharedLinkTests(Phase4Base):
    """One-tap shared link: create-or-reuse per primary Signup,
    any role, 365-day expiry, unlimited uses (Kamal, Dec 28 2026)."""

    def share(self, user=None, shift=None, **body):
        auth(self.client, user or self.organizer)
        return self.client.post(
            f"/api/v1/shifts/{(shift or self.shift).id}"
            "/invite-links/share/", body, format="json")

    def test_create_then_reuse_same_url_no_new_row(self):
        before = timezone.now()
        resp = self.share()
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertFalse(resp.data["reused"])
        self.assertTrue(resp.data["is_shared"])
        self.assertEqual(resp.data["role_intent"], "any")
        self.assertEqual(resp.data["label"], "Shared link")
        self.assertIsNone(resp.data["max_uses"])
        self.assertIsNone(resp.data["remaining_uses"])
        self.assertEqual(resp.data["status"], "active")
        self.assertEqual(resp.data["shift_id"], str(self.shift.id))
        token = resp.data["token"]
        self.assertTrue(resp.data["url"].endswith(f"/invite/{token}"))
        self.assertEqual(resp.data["deep_link"],
                         f"annalakshmi://invite/{token}")
        link = SignupInviteLink.objects.get(pk=resp.data["id"])
        # 365 days from creation, not capped at the Signup date
        # (this Signup is only 10 days out).
        self.assertGreaterEqual(
            link.expires_at,
            before + timedelta(days=365) - timedelta(minutes=1))
        self.assertLessEqual(
            link.expires_at, timezone.now() + timedelta(days=365))
        self.assertEqual(resp.data["expires_at"],
                         link.expires_at.isoformat())
        # Only the hash is stored; the token is derived from the
        # link id so reuse can recompute it.
        self.assertEqual(
            link.token_hash,
            hashlib.sha256(token.encode()).hexdigest())
        for value in vars(link).values():
            self.assertNotIn(token, str(value))
        self.assertEqual(
            invite_links.shared_link_token(link.id), token)

        again = self.share()
        self.assertEqual(again.status_code, 200, again.data)
        self.assertTrue(again.data["reused"])
        self.assertEqual(again.data["id"], resp.data["id"])
        self.assertEqual(again.data["url"], resp.data["url"])
        self.assertEqual(again.data["deep_link"],
                         resp.data["deep_link"])
        self.assertEqual(SignupInviteLink.objects.count(), 1)

    def test_share_ignores_label_and_max_uses_input(self):
        resp = self.share(label="Nope", max_uses=1,
                          role_intent="host")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["label"], "Shared link")
        self.assertIsNone(resp.data["max_uses"])
        self.assertEqual(resp.data["role_intent"], "any")

    def test_unlimited_uses_redeem_beyond_old_cap(self):
        resp = self.share()
        token = resp.data["token"]
        # Well past the old 10-use default cap: still active.
        SignupInviteLink.objects.filter(pk=resp.data["id"]).update(
            uses=25)
        link = SignupInviteLink.objects.get(pk=resp.data["id"])
        self.assertEqual(link.status, "active")
        user, _family = self.make_member("Joiner", "+14255550151")
        redeem = self.redeem(token, user, role="contributor")
        self.assertEqual(redeem.status_code, 200, redeem.data)
        self.assertIsNone(redeem.data["max_uses"])
        link.refresh_from_db()
        self.assertEqual(link.uses, 26)
        self.assertEqual(link.status, "active")
        landing = self.landing(token)
        self.assertEqual(landing.data["status"], "active")

    def test_revoke_kills_it_and_next_tap_mints_fresh(self):
        first = self.share()
        auth(self.client, self.organizer)
        revoke = self.client.post(
            f"/api/v1/invite-links/{first.data['id']}/revoke/", {},
            format="json")
        self.assertEqual(revoke.status_code, 200, revoke.data)
        self.assertEqual(revoke.data["status"], "revoked")
        user, _family = self.make_member("Late", "+14255550152")
        redeem = self.redeem(first.data["token"], user,
                             role="contributor")
        self.assertEqual(redeem.status_code, 410, redeem.data)

        second = self.share()
        self.assertEqual(second.status_code, 201, second.data)
        self.assertFalse(second.data["reused"])
        self.assertNotEqual(second.data["id"], first.data["id"])
        self.assertNotEqual(second.data["url"], first.data["url"])
        self.assertEqual(SignupInviteLink.objects.count(), 2)
        # The fresh link works; the revoked one stays dead.
        redeem = self.redeem(second.data["token"], user,
                             role="contributor")
        self.assertEqual(redeem.status_code, 200, redeem.data)

    def test_expired_shared_link_next_tap_mints_fresh(self):
        first = self.share()
        SignupInviteLink.objects.filter(pk=first.data["id"]).update(
            expires_at=timezone.now() - timedelta(days=1))
        second = self.share()
        self.assertEqual(second.status_code, 201, second.data)
        self.assertFalse(second.data["reused"])
        self.assertNotEqual(second.data["id"], first.data["id"])
        self.assertNotEqual(second.data["url"], first.data["url"])
        self.assertEqual(SignupInviteLink.objects.count(), 2)

    def test_coordinator_only(self):
        volunteer, _family = self.make_member(
            "Volunteer", "+14255550153")
        resp = self.share(user=volunteer)
        self.assertEqual(resp.status_code, 403, resp.data)
        self.client.credentials()
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/invite-links/share/",
            {}, format="json")
        self.assertEqual(resp.status_code, 401, resp.data)
        self.assertEqual(SignupInviteLink.objects.count(), 0)

    def test_grouped_linked_shelter_resolves_primary(self):
        linked = Shift.objects.create(
            shelter=Shelter.objects.create(
                name="Linked Shelter", program=self.program,
                meals_needed=25),
            date=self.shift.date, meals_needed=25,
            primary_shift=self.shift)
        resp = self.share(shift=linked)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["shift_id"], str(self.shift.id))
        # Tapping from the primary reuses the same link.
        again = self.share()
        self.assertTrue(again.data["reused"])
        self.assertEqual(again.data["url"], resp.data["url"])
        self.assertEqual(SignupInviteLink.objects.count(), 1)
        landing = self.landing(resp.data["token"])
        self.assertEqual(landing.data["total_meals"], 65)
        self.assertEqual(len(landing.data["shelters"]), 2)
