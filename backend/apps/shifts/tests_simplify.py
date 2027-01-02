"""Simplify PR1 backend (Kamal, Jan 1 2027): menu is a text box,
supplies editable anytime except cancelled, row_status encodes
only-host+shelter-required defaults. Fictional data only."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.core.tests import AnnalakshmiAPITestCase, join_program, make_family
from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter

from .models import MenuItem, Photo, Shift
from .serializers import ShiftSerializer
from .services import assign_family, request_replacement, signup_row_status


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class SimplifyBackendTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Simplify Shelter", program=self.program,
            meals_needed=40)
        self.today = timezone.localdate()
        self.host_user = User.objects.create_user(
            phone="+14255550901", name="Simplify Host")
        self.host, _ = make_family(
            "Simplify Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)
        self.other_user = User.objects.create_user(
            phone="+14255550902", name="Simplify Other")
        self.other, _ = make_family(
            "Simplify Other Family", phone=self.other_user.phone,
            user=self.other_user)
        join_program(self.other, self.program)
        self.org_user = User.objects.create_user(
            phone="+14255550903", name="Simplify Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.org_user)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=40)
        assign_family(self.shift, self.host, "cook_delivery",
                      notify=False, group_nearby=False)
        self.shift.refresh_from_db()

    def menu_url(self, shift=None):
        return f"/api/v1/shifts/{(shift or self.shift).id}/menu/"

    def supplies_url(self, shift=None):
        return f"/api/v1/shifts/{(shift or self.shift).id}/supplies/"

    # -- menu_text -------------------------------------------------
    def test_host_sets_and_clears_menu_text(self):
        auth(self.client, self.host_user)
        resp = self.client.post(
            self.menu_url(),
            {"menu_text": "  Jeera rice, rajma masala\nMixed sabzi  "},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_text"],
                         "Jeera rice, rajma masala\nMixed sabzi")
        self.assertEqual(resp.data["menu_names"],
                         ["Jeera rice, rajma masala\nMixed sabzi"])
        resp = self.client.post(
            self.menu_url(), {"menu_text": ""}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_text"], "")
        self.assertEqual(resp.data["menu_names"], [])
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.menu_text, "")

    def test_menu_text_anytime_except_cancelled(self):
        # Past + completed: still editable by host.
        Shift.objects.filter(pk=self.shift.pk).update(
            date=self.today - timedelta(days=3),
            status=Shift.Status.COMPLETED)
        auth(self.client, self.host_user)
        resp = self.client.post(
            self.menu_url(), {"menu_text": "What we served"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        # Cancelled: refused, nothing saved.
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CANCELLED)
        resp = self.client.post(
            self.menu_url(), {"menu_text": "Nope"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.menu_text, "What we served")

    def test_menu_text_organizer_without_host_and_permissions(self):
        unassigned = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=9),
            meals_needed=40)
        auth(self.client, self.other_user)
        resp = self.client.post(
            self.menu_url(unassigned), {"menu_text": "Sneaky"},
            format="json")
        self.assertEqual(resp.status_code, 403, resp.data)
        auth(self.client, self.org_user)
        resp = self.client.post(
            self.menu_url(unassigned), {"menu_text": "Organizer menu"},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_text"], "Organizer menu")
        # Validation: non-text and overlong and mixed payloads.
        for payload in ({"menu_text": 42},
                        {"menu_text": "x" * 2001},
                        {"menu_text": "ok", "menu_mode": "in_app"}):
            resp = self.client.post(
                self.menu_url(unassigned), payload, format="json")
            self.assertEqual(resp.status_code, 400, resp.data)

    def test_serializer_menu_names_fallback_and_legacy(self):
        dal = MenuItem.objects.create(name="Simplify Dal")
        self.shift.menu_items.set([dal])
        Shift.objects.filter(pk=self.shift.pk).update(
            menu_mode="in_app", menu_text="")
        self.shift.refresh_from_db()
        data = ShiftSerializer(
            self.shift, context={"user": self.host_user}).data
        self.assertEqual(data["menu_names"], ["Simplify Dal"])
        Shift.objects.filter(pk=self.shift.pk).update(
            menu_text="Typed menu")
        self.shift.refresh_from_db()
        data = ShiftSerializer(
            self.shift, context={"user": self.host_user}).data
        self.assertEqual(data["menu_text"], "Typed menu")
        self.assertEqual(data["menu_names"], ["Typed menu"])
        # Legacy catalog save supersedes typed text.
        auth(self.client, self.host_user)
        resp = self.client.post(
            self.menu_url(), {"menu_item_ids": [str(dal.id)]},
            format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["menu_text"], "")
        self.assertEqual(resp.data["menu_names"], ["Simplify Dal"])

    # -- supplies anytime ------------------------------------------
    def test_supplies_lines_editable_past_but_not_cancelled(self):
        Shift.objects.filter(pk=self.shift.pk).update(
            date=self.today - timedelta(days=2),
            status=Shift.Status.COMPLETED)
        auth(self.client, self.host_user)
        resp = self.client.post(
            self.supplies_url(),
            {"lines": ["Foil trays", "Napkins"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["supply_list"],
                         ["Foil trays", "Napkins"])
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CANCELLED)
        resp = self.client.post(
            self.supplies_url(), {"lines": ["Changed"]},
            format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.supply_list,
                         ["Foil trays", "Napkins"])
        # Non-host still refused.
        auth(self.client, self.other_user)
        resp = self.client.post(
            self.supplies_url(), {"lines": ["Sneaky"]}, format="json")
        self.assertEqual(resp.status_code, 403, resp.data)

    # -- row_status --------------------------------------------------
    def rows(self, shift=None, **kwargs):
        kwargs.setdefault("viewer_family", self.host)
        kwargs.setdefault("today", self.today)
        return signup_row_status(shift or self.shift, **kwargs)

    def test_row_status_defaults_all_assumed_ok(self):
        rows = self.rows()
        self.assertEqual(
            list(rows),
            ["people", "shelters", "menu_supplies", "cooking",
             "delivery", "pics", "wrap_up"])
        self.assertEqual(rows["people"],
                         {"status": "ok", "summary": "Host set"})
        self.assertEqual(rows["shelters"]["status"], "ok")
        self.assertIn("Simplify Shelter", rows["shelters"]["summary"])
        self.assertEqual(
            rows["menu_supplies"],
            {"status": "ok",
             "summary": "Host arranging outside the app"})
        self.assertEqual(rows["cooking"],
                         {"status": "ok", "summary": "At host home"})
        self.assertEqual(rows["delivery"],
                         {"status": "ok", "summary": "Host delivering"})
        self.assertEqual(rows["pics"]["status"], "not_yet")
        self.assertEqual(rows["wrap_up"]["status"], "not_yet")
        self.assertIn("Auto-closes after",
                      rows["wrap_up"]["summary"])
        # Serializer carries the same rows.
        data = ShiftSerializer(
            self.shift, context={"user": self.host_user}).data
        self.assertEqual(data["row_status"]["delivery"]["status"],
                         "ok")

    def test_row_status_no_host_blocking_pics_never_block(self):
        unassigned = Shift.objects.create(
            shelter=self.shelter, date=self.today - timedelta(days=1),
            meals_needed=40)
        rows = self.rows(unassigned, viewer_family=self.other)
        self.assertEqual(rows["people"],
                         {"status": "blocking",
                          "summary": "No host yet"})
        self.assertEqual(rows["shelters"]["status"], "ok")
        self.assertEqual(rows["menu_supplies"]["status"], "ok")
        self.assertEqual(rows["delivery"]["status"], "not_yet")
        # Past, no pics: still ok, never a debt.
        self.assertEqual(rows["pics"],
                         {"status": "ok",
                          "summary": "No pics — host's choice"})
        self.assertEqual(rows["wrap_up"]["status"], "blocking")

    def test_row_status_opt_in_supplies_and_delivery(self):
        # Cook only, delivery help open (defaults), supplies posted.
        cook_only = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=8),
            meals_needed=40, menu_text="Rice and dal",
            supply_list=["Foil trays", "Napkins"])
        assign_family(cook_only, self.host, "cook", notify=False,
                      group_nearby=False)
        rows = self.rows(cook_only)
        self.assertEqual(rows["delivery"],
                         {"status": "attention",
                          "summary": "Delivery help open"})
        self.assertEqual(rows["menu_supplies"]["status"], "attention")
        self.assertIn("supplies 0 of 2 claimed",
                      rows["menu_supplies"]["summary"])
        # Day before, still 0 claimed + delivery unfilled: blocking,
        # fallback stated.
        Shift.objects.filter(pk=cook_only.pk).update(
            date=self.today + timedelta(days=1))
        cook_only.refresh_from_db()
        rows = self.rows(cook_only)
        self.assertEqual(rows["menu_supplies"]["status"], "blocking")
        self.assertEqual(rows["delivery"]["status"], "blocking")
        self.assertIn("host delivers if nobody joins",
                      rows["delivery"]["summary"])
        # Host closes delivery help: assumed host delivering, ok.
        Shift.objects.filter(pk=cook_only.pk).update(
            delivery_help_needed=False, delivery_open=False,
            supply_list=[])
        cook_only.refresh_from_db()
        rows = self.rows(cook_only)
        self.assertEqual(rows["delivery"],
                         {"status": "ok", "summary": "Host delivering"})
        self.assertEqual(rows["menu_supplies"],
                         {"status": "ok", "summary": "Rice and dal"})

    def test_row_status_substitute_scoped_and_urgent(self):
        Shift.objects.filter(pk=self.shift.pk).update(
            date=self.today + timedelta(days=2))
        self.shift.refresh_from_db()
        offer = self.shift.offers.get(
            family=self.host, status="accepted")
        request_replacement(offer, candidate_families=[self.other])
        rows = self.rows()
        self.assertEqual(rows["people"],
                         {"status": "blocking",
                          "summary": "Looking for a substitute"})
        # Browsing volunteer (Ring 1) sees no substitute detail.
        rows = self.rows(viewer_family=self.other)
        self.assertEqual(rows["people"]["status"], "ok")

    def test_row_status_pics_wrapup_and_cancelled(self):
        Photo.objects.create(
            shift=self.shift, consent_confirmed=True,
            image_url="https://example.invalid/pic.jpg")
        rows = self.rows()
        self.assertEqual(rows["pics"],
                         {"status": "ok",
                          "summary": "1 pic · 1 with consent"})
        Shift.objects.filter(pk=self.shift.pk).update(
            date=self.today - timedelta(days=1),
            status=Shift.Status.READY_FOR_POST)
        self.shift.refresh_from_db()
        self.assertEqual(self.rows()["wrap_up"]["status"], "ok")
        self.assertEqual(
            self.rows(is_organizer=True)["wrap_up"]["status"],
            "attention")
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CANCELLED)
        self.shift.refresh_from_db()
        rows = self.rows()
        self.assertTrue(all(
            r == {"status": "not_yet", "summary": "Cancelled"}
            for r in rows.values()))


class HostPriorityTests(AnnalakshmiAPITestCase):
    """Kamal, Jan 2 2027: no host or substitute search = only
    Join as Host; auto-invite host first, delivery after host."""

    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Priority Shelter", program=self.program,
            meals_needed=40)
        self.today = timezone.localdate()
        self.user = User.objects.create_user(
            phone="+14255550911", name="Priority Joiner")
        self.family, _ = make_family(
            "Priority Joiner Family", phone=self.user.phone,
            user=self.user)
        join_program(self.family, self.program)
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7),
            meals_needed=40)

    def apply(self, role):
        auth(self.client, self.user)
        return self.client.post(
            f"/api/v1/shifts/{self.shift.id}/apply/",
            {"role": role}, format="json")

    def test_no_host_only_host_join_and_host_auto_invite(self):
        from .services import auto_invite_intent, slot_open
        self.assertEqual(auto_invite_intent(self.shift)[0], "host")
        self.assertFalse(slot_open(self.shift, "contributor"))
        self.assertFalse(slot_open(self.shift, "delivery"))
        for role in ("contributor", "delivery"):
            resp = self.apply(role)
            self.assertEqual(resp.status_code, 409, resp.data)
            self.assertIn("host first", resp.data["detail"])
        resp = self.apply("cook_delivery")
        self.assertEqual(resp.status_code, 201, resp.data)

    def test_delivery_auto_invite_only_after_host_set(self):
        from .services import auto_invite_intent
        host_user = User.objects.create_user(
            phone="+14255550912", name="Priority Host")
        host, _ = make_family("Priority Host Family",
                              phone=host_user.phone, user=host_user)
        join_program(host, self.program)
        assign_family(self.shift, host, "cook", notify=False,
                      group_nearby=False)
        self.assertEqual(auto_invite_intent(self.shift)[0],
                         "delivery")

    def test_substitute_search_pauses_other_joins_and_auto(self):
        from .models import ShiftOffer
        from .services import auto_invite_intent, slot_open
        host_user = User.objects.create_user(
            phone="+14255550913", name="Priority Leaving Host")
        host, _ = make_family("Priority Leaving Family",
                              phone=host_user.phone, user=host_user)
        join_program(host, self.program)
        offer = assign_family(self.shift, host, "cook_delivery",
                              notify=False, group_nearby=False)
        self.assertIsInstance(offer, ShiftOffer)
        request_replacement(offer)
        self.assertEqual(auto_invite_intent(self.shift),
                         (None, None))
        self.assertFalse(slot_open(self.shift, "contributor"))
        resp = self.apply("contributor")
        self.assertEqual(resp.status_code, 409, resp.data)


class AutoCloseTests(AnnalakshmiAPITestCase):
    """Pics never block; auto-close day after service."""

    def setUp(self):
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Close Shelter", program=self.program,
            meals_needed=40)
        self.today = timezone.localdate()
        self.host_user = User.objects.create_user(
            phone="+14255550921", name="Close Host")
        self.host, _ = make_family(
            "Close Host Family", phone=self.host_user.phone,
            user=self.host_user)
        join_program(self.host, self.program)

    def past_shift(self, days=1, host=True):
        shift = Shift.objects.create(
            shelter=self.shelter,
            date=self.today - timedelta(days=days), meals_needed=40)
        if host:
            assign_family(shift, self.host, "cook_delivery",
                          notify=False, group_nearby=False)
        shift.refresh_from_db()
        return shift

    def test_manual_complete_no_pics_closes_completed(self):
        from .services import complete_signup
        shift = self.past_shift(days=0)
        done = complete_signup(shift, actor=self.host_user,
                               source="host", today=self.today)
        self.assertEqual(done.status, Shift.Status.COMPLETED)

    def test_auto_close_next_day_no_pics_idempotent(self):
        from .services import auto_complete_past_signups
        shift = self.past_shift(days=1)
        report = auto_complete_past_signups(today=self.today)
        self.assertIn(str(shift.id), report["completed"])
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.COMPLETED)
        self.assertEqual(shift.completion_source, "app")
        again = auto_complete_past_signups(today=self.today)
        self.assertNotIn(str(shift.id), again["completed"])

    def test_auto_close_with_pics_queues_thank_you(self):
        from .services import auto_complete_past_signups
        shift = self.past_shift(days=1)
        Photo.objects.create(shift=shift, consent_confirmed=True)
        auto_complete_past_signups(today=self.today)
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.READY_FOR_POST)

    def test_no_host_and_today_not_auto_closed(self):
        from .services import auto_complete_past_signups
        no_host = self.past_shift(days=2, host=False)
        today_shift = self.past_shift(days=0)
        report = auto_complete_past_signups(today=self.today)
        self.assertNotIn(str(no_host.id), report["completed"])
        self.assertNotIn(str(today_shift.id), report["completed"])

    def test_substitute_open_closes_with_auto_close(self):
        from .services import auto_complete_past_signups
        shift = self.past_shift(days=1)
        offer = shift.offers.get(status="accepted")
        request_replacement(offer)
        auto_complete_past_signups(today=self.today)
        shift.refresh_from_db()
        self.assertEqual(shift.status, Shift.Status.COMPLETED)
        self.assertFalse(shift.replacement_requests.filter(
            status__in=["open", "claimed"]).exists())
