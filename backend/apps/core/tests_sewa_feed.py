"""Sewa Feed backend: access, privacy, hearts/comments,
pagination, lazy backfill, instrumentation. Fictional data only."""
import json
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.families.models import FamilyMember
from apps.programs.models import (
    Program,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import CoordinatorAssignment, Shelter
from apps.shifts import feed, services
from apps.shifts.models import (
    DeliveryRun,
    FeedEvent,
    MenuItem,
    Photo,
    Shift,
    ShiftOffer,
    SupplyClaim,
)

from .tests import AnnalakshmiAPITestCase, join_program, make_family

_counter = [0]


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


def make_person(program, family_name, join=True):
    _counter[0] += 1
    phone = f"+1425555{_counter[0]:04d}"
    user = User.objects.create_user(phone=phone, name="Feed Tester")
    family, _member = make_family(family_name, phone=phone, user=user)
    if join:
        join_program(family, program)
    return user, family


class FeedBase(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Feed Shelter", program=self.program, meals_needed=40,
            city="Bothell", area="North")
        self.user, self.family = make_person(
            self.program, "River Family")
        self.other_user, self.other_family = make_person(
            self.program, "Meadow Family")
        self.organizer = User.objects.create_user(
            phone="+14255550901", name="Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=7))
        self.feed_url = f"/api/v1/programs/{self.program.slug}/feed/"

    def make_event(self, headline="A family served", **kwargs):
        return feed.emit_event(
            self.program, FeedEvent.Kind.HOST_JOINED, headline,
            "Detail", shift=self.shift, actor_family=self.family,
            actor_user=self.user, **kwargs)


class FeedAccessTests(FeedBase):
    def test_anonymous_and_no_role_and_cross_program_are_404(self):
        event = self.make_event()
        self.assertEqual(self.client.get(self.feed_url).status_code, 401)

        outsider, _fam = make_person(
            self.program, "Outside Family", join=False)
        auth(self.client, outsider)
        # No default-program fallback leak.
        self.assertEqual(self.client.get(self.feed_url).status_code, 404)

        other_program = Program.objects.create(
            name="Other Feed Program", slug="other-feed-program")
        member_user, _fam = make_person(other_program, "Far Family")
        auth(self.client, member_user)
        self.assertEqual(self.client.get(self.feed_url).status_code, 404)
        self.assertEqual(
            self.client.get(f"{self.feed_url}{event.id}/").status_code,
            404)
        # Their own program works (and backfills to empty).
        resp = self.client.get(
            f"/api/v1/programs/{other_program.slug}/feed/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["results"], [])

    def test_coordinator_supervisor_admin_can_read(self):
        self.make_event()
        coordinator = User.objects.create_user(
            phone="+14255550902", name="Coordinator")
        CoordinatorAssignment.objects.create(
            user=coordinator, shelter=self.shelter)
        for user in (coordinator, self.organizer):
            auth(self.client, user)
            resp = self.client.get(self.feed_url)
            self.assertEqual(resp.status_code, 200, resp.data)
            self.assertEqual(len(resp.data["results"]), 1)
        admin = User.objects.create_user(
            phone="+14255550903", name="Admin", is_staff=True)
        auth(self.client, admin)
        self.assertEqual(self.client.get(self.feed_url).status_code, 200)

    def test_blocked_is_read_only(self):
        event = self.make_event()
        self.program.blocked_phone_numbers = [self.user.phone]
        self.program.save(update_fields=["blocked_phone_numbers"])
        auth(self.client, self.user)
        resp = self.client.get(self.feed_url)
        self.assertEqual(resp.status_code, 200)
        card = resp.data["results"][0]
        self.assertFalse(card["can_heart"])
        self.assertFalse(card["can_comment"])
        self.assertEqual(
            self.client.put(f"{self.feed_url}{event.id}/heart/")
            .status_code, 403)
        self.assertEqual(
            self.client.post(f"{self.feed_url}{event.id}/comments/",
                             {"body": "Thank you"}, format="json")
            .status_code, 403)
        self.assertEqual(
            self.client.post(f"{self.feed_url}{event.id}/hide/")
            .status_code, 403)
        self.assertFalse(card["can_delete"])
        self.assertEqual(
            self.client.delete(f"{self.feed_url}{event.id}/")
            .status_code, 403)


class FeedHeartsCommentsTests(FeedBase):
    def test_heart_idempotent_list_and_delete(self):
        event = self.make_event()
        auth(self.client, self.user)
        url = f"{self.feed_url}{event.id}/heart/"
        resp = self.client.put(url)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["hearted_by_me"])
        self.assertEqual(resp.data["heart_count"], 1)
        resp = self.client.put(url)
        self.assertEqual(resp.data["heart_count"], 1)

        auth(self.client, self.other_user)
        self.client.put(url)
        resp = self.client.get(
            f"{self.feed_url}{event.id}/hearts/?page_size=1")
        self.assertEqual(len(resp.data["results"]), 1)
        self.assertTrue(resp.data["next_cursor"])
        self.assertEqual(
            set(resp.data["results"][0]),
            {"name", "family_name", "family_id", "avatar_url"})
        resp2 = self.client.get(
            f"{self.feed_url}{event.id}/hearts/"
            f"?page_size=1&cursor={resp.data['next_cursor']}")
        self.assertEqual(len(resp2.data["results"]), 1)
        self.assertIsNone(resp2.data["next_cursor"])

        resp = self.client.delete(url)
        self.assertEqual(resp.data["heart_count"], 1)
        self.assertFalse(resp.data["hearted_by_me"])
        resp = self.client.delete(url)
        self.assertEqual(resp.data["heart_count"], 1)

    def test_comments_preview_delete_and_contact_rejected(self):
        event = self.make_event()
        auth(self.client, self.user)
        url = f"{self.feed_url}{event.id}/comments/"
        resp = self.client.post(url, {"body": "Wonderful seva"},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        comment_id = resp.data["id"]
        self.assertEqual(resp.data["author"]["family_name"],
                         "River Family")
        self.assertTrue(resp.data["can_delete"])
        for body in ("call 425-555-0100", "mail me at a@example.com",
                     "see https://example.com"):
            resp = self.client.post(url, {"body": body}, format="json")
            self.assertEqual(resp.status_code, 400, body)

        auth(self.client, self.other_user)
        resp = self.client.get(f"{self.feed_url}{event.id}/")
        self.assertEqual(resp.data["comment_count"], 1)
        self.assertEqual(
            resp.data["comments_preview"][0]["body"], "Wonderful seva")
        self.assertFalse(
            resp.data["comments_preview"][0]["can_delete"])
        self.assertEqual(
            self.client.delete(f"{url}{comment_id}/").status_code, 403)

        auth(self.client, self.organizer)
        self.assertEqual(
            self.client.delete(f"{url}{comment_id}/").status_code, 204)
        resp = self.client.get(url)
        self.assertEqual(resp.data["results"], [])

    def test_hide_organizer_only_and_idempotent(self):
        event = self.make_event()
        auth(self.client, self.user)
        self.assertEqual(
            self.client.post(f"{self.feed_url}{event.id}/hide/")
            .status_code, 403)
        auth(self.client, self.organizer)
        resp = self.client.get(f"{self.feed_url}{event.id}/")
        self.assertTrue(resp.data["can_hide"])
        self.assertEqual(
            self.client.post(f"{self.feed_url}{event.id}/hide/")
            .status_code, 200)
        self.assertEqual(
            self.client.post(f"{self.feed_url}{event.id}/hide/")
            .status_code, 200)
        auth(self.client, self.user)
        self.assertEqual(
            self.client.get(f"{self.feed_url}{event.id}/").status_code,
            404)
        self.assertEqual(
            self.client.get(self.feed_url).data["results"], [])

    def test_delete_organizer_host_and_activity_person_only(self):
        # Actor is River; host is Meadow. Both may delete, plus an
        # organizer. An unrelated volunteer may not.
        ShiftOffer.objects.create(
            shift=self.shift, family=self.other_family,
            status="accepted", role="cook", accepted_role="cook")
        event = self.make_event()
        third_user, _third_family = make_person(
            self.program, "Third Family")
        auth(self.client, third_user)
        resp = self.client.get(f"{self.feed_url}{event.id}/")
        self.assertFalse(resp.data["can_delete"])
        self.assertEqual(
            self.client.delete(f"{self.feed_url}{event.id}/")
            .status_code, 403)

        for user in (self.user, self.other_user, self.organizer):
            auth(self.client, user)
            resp = self.client.get(f"{self.feed_url}{event.id}/")
            self.assertTrue(resp.data["can_delete"], user.phone)
        auth(self.client, self.other_user)
        self.assertEqual(
            self.client.delete(f"{self.feed_url}{event.id}/")
            .status_code, 204)
        self.assertEqual(
            self.client.get(f"{self.feed_url}{event.id}/")
            .status_code, 404)
        # Idempotent for an authorized deleter; still forbidden
        # for an unrelated volunteer.
        self.assertEqual(
            self.client.delete(f"{self.feed_url}{event.id}/")
            .status_code, 204)
        auth(self.client, third_user)
        self.assertEqual(
            self.client.delete(f"{self.feed_url}{event.id}/")
            .status_code, 403)

    def test_feed_shift_filter_scopes_to_one_signup(self):
        self.make_event("This Signup served")
        other = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=14))
        feed.emit_event(
            self.program, FeedEvent.Kind.HOST_JOINED,
            "Another Signup served", "Detail", shift=other,
            actor_family=self.other_family,
            actor_user=self.other_user)
        auth(self.client, self.user)
        resp = self.client.get(
            f"{self.feed_url}?shift={self.shift.id}")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            [r["headline"] for r in resp.data["results"]],
            ["This Signup served"])
        resp = self.client.get(f"{self.feed_url}?shift=00000000-0000-0000-0000-000000000099")
        self.assertEqual(resp.data["results"], [])
        resp = self.client.get(f"{self.feed_url}?shift=abc")
        self.assertEqual(resp.data["results"], [])

    def test_feed_keyset_pagination_and_bad_cursor(self):
        moment = timezone.now()
        for i in range(5):
            feed.emit_event(
                self.program, FeedEvent.Kind.MENU_SET, f"Card {i}",
                shift=self.shift, actor_family=self.family,
                occurred_at=moment)
        auth(self.client, self.user)
        seen, cursor = [], ""
        for _ in range(3):
            resp = self.client.get(
                f"{self.feed_url}?page_size=2"
                + (f"&cursor={cursor}" if cursor else ""))
            self.assertEqual(resp.status_code, 200, resp.data)
            seen += [r["id"] for r in resp.data["results"]]
            cursor = resp.data["next_cursor"] or ""
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(set(seen)), 5)
        self.assertEqual(
            self.client.get(f"{self.feed_url}?cursor=nope")
            .status_code, 400)
        self.assertEqual(
            self.client.get(f"{self.feed_url}?page_size=0")
            .status_code, 400)


class FeedPrivacyTests(FeedBase):
    def test_no_private_fields_anywhere_in_feed(self):
        self.family.home_address = "123 Secret Lane"
        self.family.home_zip = "98012"
        self.family.zelle_handle = "secret-zelle@example.com"
        self.family.venmo_handle = "@secret-venmo"
        self.family.save()
        FamilyMember.objects.create(
            family=self.family, name="Little River Child",
            relationship="child", is_minor_override=True)
        self.shelter.address = "456 Shelter Secret Road"
        self.shelter.contact_name = "Shelter Contact Person"
        self.shelter.contact_phone = "+14255550199"
        self.shelter.notes = "shelter secret notes"
        self.shelter.save()
        self.shift.notes = "shift secret notes"
        self.shift.host_attendees = "Little River Child, River Parent"
        self.shift.save()

        services.assign_family(
            self.shift, self.family, "cook_delivery",
            actor=self.user, notify=False, group_nearby=False)
        photo = Photo.objects.create(
            uploaded_by=self.user, shift=self.shift,
            image_url="https://example.com/pic.jpg",
            caption="secret caption with Little River Child",
            consent_confirmed=True)
        feed.emit_photos(self.shift, [photo],
                         actor_family=self.family, actor_user=self.user)
        # Payload allowlist drops anything else at write time.
        event = feed.emit_event(
            self.program, FeedEvent.Kind.MENU_SET, "Menu set",
            shift=self.shift, actor_family=self.family,
            payload={"menu_names": ["Dal"],
                     "zelle_handle": "secret-zelle@example.com",
                     "phone": "+14255550100",
                     "address": "123 Secret Lane",
                     "line_key": "secret-line", "quantity": "2 kg"})
        self.assertEqual(event.payload, {"menu_names": ["Dal"]})

        auth(self.client, self.other_user)
        resp = self.client.get(f"{self.feed_url}?page_size=50")
        blob = json.dumps(resp.data)
        for secret in (
                "123 Secret Lane", "98012", "secret-zelle",
                "@secret-venmo", "456 Shelter Secret Road",
                "Shelter Contact Person", "5550199",
                "shelter secret notes", "shift secret notes",
                "Little River Child", "River Family Parent",
                "secret caption", "secret-line", "2 kg",
                self.user.phone):
            self.assertNotIn(secret, blob)
        kinds = {r["kind"] for r in resp.data["results"]}
        self.assertIn("host_joined", kinds)
        self.assertIn("contributions_opened", kinds)
        self.assertIn("photos_uploaded", kinds)

        # Consent rechecked on read.
        photo.consent_confirmed = False
        photo.save(update_fields=["consent_confirmed"])
        resp = self.client.get(f"{self.feed_url}?page_size=50")
        for card in resp.data["results"]:
            self.assertEqual(card["photos"], [])


class FeedInstrumentationTests(FeedBase):
    def kinds(self):
        return list(FeedEvent.objects.filter(program=self.program)
                    .values_list("kind", flat=True))

    def test_bulk_generate_creates_no_feed_event(self):
        created = services.generate_shifts(self.shelter, weeks=4)
        self.assertGreaterEqual(len(created), 3)
        self.assertEqual(FeedEvent.objects.count(), 0)
        services.generate_shifts(self.shelter, weeks=4)
        self.assertEqual(FeedEvent.objects.count(), 0)

    def test_assign_grouped_linked_retry_unassign_unlink(self):
        linked_shelter = Shelter.objects.create(
            name="Nearby Shelter", program=self.program,
            meals_needed=20, city="Bothell", area="North")
        linked_shift = Shift.objects.create(
            shelter=linked_shelter, date=self.shift.date)
        services.assign_family(
            self.shift, self.family, "cook_delivery",
            actor=self.user, notify=False)
        self.assertEqual(self.kinds().count("host_joined"), 1)
        self.assertEqual(self.kinds().count("shelter_linked"), 1)
        host_card = FeedEvent.objects.get(kind="host_joined")
        self.assertIn("Nearby Shelter", host_card.detail)

        # Retry covers no new slot: no duplicate card.
        services.assign_family(
            self.shift, self.family, "cook_delivery",
            actor=self.user, notify=False)
        self.assertEqual(self.kinds().count("host_joined"), 1)

        services.assign_family(
            self.shift, self.other_family, "contributor",
            actor=self.other_user, notify=False)
        self.assertEqual(self.kinds().count("contributor_joined"), 1)

        summary = services.unlink_linked_shift(
            linked_shift, actor=self.user)
        self.assertEqual(summary["unlinked_shelter_name"],
                         "Nearby Shelter")
        self.assertEqual(self.kinds().count("shelter_unlinked"), 1)

        services.unassign_slot(self.shift, "delivery",
                               actor=self.organizer, notify=False)
        reopened = FeedEvent.objects.get(kind="slot_reopened")
        self.assertNotIn("River", reopened.headline + reopened.detail)
        self.assertEqual(reopened.actor_family_id, None)

    def test_contributor_joined_not_party(self):
        services.assign_family(
            self.shift, self.family, "cook",
            actor=self.user, notify=False, group_nearby=False)
        services.assign_family(
            self.shift, self.other_family, "contributor",
            actor=self.other_user, notify=False, group_nearby=False)
        self.assertNotIn("party_joined", self.kinds())
        self.assertEqual(self.kinds().count("contributor_joined"), 1)
        card = FeedEvent.objects.get(kind="contributor_joined")
        self.assertEqual(card.actor_family_id, self.other_family.id)

    def test_menu_supplies_claims_photos_coalesce(self):
        services.assign_family(
            self.shift, self.family, "cook_delivery",
            actor=self.user, notify=False, group_nearby=False)
        services.assign_family(
            self.shift, self.other_family, "contributor",
            actor=self.other_user, notify=False, group_nearby=False)
        dal = MenuItem.objects.create(
            name="Feed Dal", ingredients="Lentils 2 kg\nRice 3 kg",
            supplies="Trays 4")
        auth(self.client, self.user)
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/menu/",
            {"menu_item_ids": [str(dal.id)]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("menu_set", self.kinds())
        self.assertIn("supplies_opened", self.kinds())

        lines = services.supplies_checklist(
            Shift.objects.get(pk=self.shift.pk))
        auth(self.client, self.other_user)
        for line in lines[:2]:
            resp = self.client.post(
                f"/api/v1/shifts/{self.shift.id}/supplies/claims/",
                {"line_key": line["key"], "quantity": "half"},
                format="json")
            self.assertEqual(resp.status_code, 201, resp.data)
        # Re-claim updates quantity only: still one coalesced card.
        self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/claims/",
            {"line_key": lines[0]["key"], "quantity": "all"},
            format="json")
        claim_cards = FeedEvent.objects.filter(kind="supply_claimed")
        self.assertEqual(claim_cards.count(), 1)
        self.assertEqual(claim_cards.first().payload["count"], 2)
        self.assertNotIn("half", claim_cards.first().detail)

        claim = SupplyClaim.objects.first()
        resp = self.client.post(
            f"/api/v1/shifts/{self.shift.id}/supplies/claims/"
            f"{claim.id}/", {"action": "brought"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("supply_contributed", self.kinds())

        for i in range(2):
            resp = self.client.post("/api/v1/photos/", {
                "shift": str(self.shift.id),
                "image_url": f"https://example.com/p{i}.jpg",
                "consent_confirmed": True}, format="json")
            self.assertEqual(resp.status_code, 201, resp.data)
        photo_cards = FeedEvent.objects.filter(kind="photos_uploaded")
        self.assertEqual(photo_cards.count(), 1)
        self.assertEqual(photo_cards.first().payload["count"], 2)
        self.assertEqual(photo_cards.first().photos.count(), 2)

    def test_delivered_thank_you_and_payment_transition(self):
        today_shift = Shift.objects.create(
            shelter=self.shelter, date=timezone.localdate())
        services.assign_family(
            today_shift, self.family, "cook_delivery",
            actor=self.user, notify=False, group_nearby=False)
        self.assertNotIn("contributions_opened", self.kinds())

        auth(self.client, self.user)
        resp = self.client.patch(
            "/api/v1/families/me/",
            {"zelle_handle": "river-zelle@example.com"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("contributions_opened", self.kinds())
        card = FeedEvent.objects.get(kind="contributions_opened")
        self.assertNotIn("river-zelle", card.headline + card.detail)
        self.client.patch(
            "/api/v1/families/me/",
            {"venmo_handle": "@river"}, format="json")
        self.assertEqual(
            FeedEvent.objects.filter(
                kind="contributions_opened").count(), 1)

        run = DeliveryRun.objects.get(shift=today_shift)
        services.complete_delivery(run, meals=40, actor=self.user)
        services.complete_delivery(run, meals=40, actor=self.user)
        self.assertEqual(self.kinds().count("delivered"), 1)

        Photo.objects.create(
            uploaded_by=self.user, shift=today_shift,
            image_url="https://example.com/done.jpg",
            consent_confirmed=True)
        today_shift.refresh_from_db()
        services.submit_host_details(
            today_shift, self.user, attendees="River Family",
            meal="Dal", meals_count=40)
        self.assertIn("thank_you_ready", self.kinds())
        today_shift.refresh_from_db()
        services.confirm_sunday_posted(today_shift, self.organizer)
        self.assertIn("thank_you_posted", self.kinds())

    def test_single_signup_create_no_feed_and_demo_suppression(self):
        auth(self.client, self.organizer)
        date = timezone.localdate() + timedelta(days=14)
        resp = self.client.post("/api/v1/shifts/create/", {
            "shelter_id": str(self.shelter.id),
            "date": date.isoformat()}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(FeedEvent.objects.count(), 0)

        with feed.feed_suppressed():
            self.assertIsNone(feed.emit_event(
                self.program, FeedEvent.Kind.MENU_SET, "Nope",
                shift=self.shift, actor_family=self.family))
            services.generate_shifts(self.shelter, weeks=2)
        self.assertEqual(FeedEvent.objects.count(), 0)

        demo_user, demo_family = make_person(
            self.program, "Demo Feed Family")
        demo_family.is_demo = True
        demo_family.save(update_fields=["is_demo"])
        demo_shift = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=21))
        services.assign_family(
            demo_shift, demo_family, "cook_delivery",
            actor=demo_user, notify=False, group_nearby=False)
        # #245: the card is emitted but filtered at read time. A
        # real-number organizer (debug OFF) never sees it; the test
        # account and a debug-ON organizer do.
        self.assertIn("host_joined", self.kinds())
        auth(self.client, self.organizer)
        resp = self.client.get(f"{self.feed_url}?page_size=50")
        self.assertNotIn("Demo Feed Family", json.dumps(resp.data))
        auth(self.client, demo_user)
        resp = self.client.get(f"{self.feed_url}?page_size=50")
        self.assertIn("Demo Feed Family", json.dumps(resp.data))


class FeedBackfillTests(FeedBase):
    def test_first_fetch_backfills_safe_activity_idempotently(self):
        # Build history directly via ORM: no live emission, as on
        # the day the feed ships to an existing program.
        future = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() + timedelta(days=3),
            menu_mode="in_app")
        dal = MenuItem.objects.create(name="Backfill Dal")
        future.menu_items.add(dal)
        self.family.zelle_handle = "backfill-zelle@example.com"
        self.family.save(update_fields=["zelle_handle"])
        responded = timezone.now() - timedelta(days=1)
        ShiftOffer.objects.create(
            shift=future, family=self.family, status="accepted",
            role="cook_delivery", accepted_role="cook_delivery",
            responded_at=responded)
        demo_user, demo_family = make_person(
            self.program, "Demo Backfill Family")
        demo_family.is_demo = True
        demo_family.save(update_fields=["is_demo"])
        ShiftOffer.objects.create(
            shift=future, family=demo_family, status="accepted",
            role="contributor", accepted_role="contributor",
            responded_at=responded)
        SupplyClaim.objects.create(
            shift=future, family=self.other_family,
            line_key="secret-line-key", quantity_text="secret qty",
            status="claimed")
        Photo.objects.create(
            uploaded_by=self.user, shift=future,
            image_url="https://example.com/backfill.jpg",
            caption="secret caption", consent_confirmed=True)
        Photo.objects.create(
            uploaded_by=self.user, shift=future,
            image_url="https://example.com/no-consent.jpg",
            consent_confirmed=False)

        past = Shift.objects.create(
            shelter=self.shelter,
            date=timezone.localdate() - timedelta(days=7),
            status=Shift.Status.COMPLETED,
            host_submitted_at=timezone.now() - timedelta(days=6),
            posted_at=timezone.now() - timedelta(days=5))
        ShiftOffer.objects.create(
            shift=past, family=self.family, status="completed",
            role="cook_delivery", accepted_role="cook_delivery",
            responded_at=timezone.now() - timedelta(days=8))
        DeliveryRun.objects.create(
            shift=past, family=self.family, status="delivered",
            delivered_at=timezone.now() - timedelta(days=7),
            meals_delivered=40)

        self.assertEqual(FeedEvent.objects.count(), 0)
        auth(self.client, self.other_user)
        resp = self.client.get(f"{self.feed_url}?page_size=50")
        self.assertEqual(resp.status_code, 200, resp.data)
        kinds = {r["kind"] for r in resp.data["results"]}
        self.assertNotIn("signup_created", kinds)
        self.assertTrue({
            "host_joined", "menu_set",
            "supplies_opened", "contributions_opened",
            "supply_claimed", "photos_uploaded", "delivered",
            "thank_you_ready", "thank_you_posted",
        } <= kinds, kinds)
        blob = json.dumps(resp.data)
        for secret in ("backfill-zelle", "secret-line-key",
                       "secret qty", "secret caption",
                       "Demo Backfill Family", "no-consent.jpg"):
            self.assertNotIn(secret, blob)
        host_card = next(r for r in resp.data["results"]
                         if r["kind"] == "host_joined"
                         and r["signup"]["shift_id"] == str(future.id))
        self.assertTrue(host_card["created_at"].startswith(
            responded.date().isoformat()))

        count = FeedEvent.objects.count()
        resp = self.client.get(f"{self.feed_url}?page_size=50")
        self.assertEqual(FeedEvent.objects.count(), count)
        # One backfilled card is the demo contributor's: emitted for
        # test/debug viewers, hidden from this real viewer (#245).
        self.assertEqual(len(resp.data["results"]), count - 1)

    def test_legacy_signup_created_card_never_shows(self):
        legacy = FeedEvent.objects.create(
            program=self.program, shift=self.shift,
            kind="signup_created", headline="New Signup")
        visible = self.make_event()
        auth(self.client, self.user)
        resp = self.client.get(f"{self.feed_url}?page_size=50")
        self.assertEqual(
            [r["id"] for r in resp.data["results"]],
            [str(visible.id)])
        self.assertEqual(
            self.client.get(f"{self.feed_url}{legacy.id}/")
            .status_code, 404)
