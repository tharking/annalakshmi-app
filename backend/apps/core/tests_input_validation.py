from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from apps.shelters.models import Shelter
from apps.shifts.models import Shift

from .tests import AnnalakshmiAPITestCase, make_user
from .tests_roles import auth


class InputValidationTests(AnnalakshmiAPITestCase):
    def setUp(self):
        auth(self.client, make_user("+14255550132", staff=True))
        self.shelter = Shelter.objects.create(name="Willow House", meals_needed=24)

    def test_pagination_rejects_bad_numbers(self):
        for query in ({"limit": "abc"}, {"offset": "abc"}, {"offset": str(2**63)},
                {"offset": "100001"}):
            self.assertEqual(self.client.get("/api/v1/shifts/", query).status_code, 400)

    def test_invalid_and_unknown_shelters(self):
        for path in ("shifts", "recognition", "awards"):
            for value, expected in (("abc", 400), (str(uuid4()), 404)):
                with self.subTest(path=path, value=value):
                    response = self.client.get(
                        f"/api/v1/{path}/", {"shelter": value})
                    self.assertEqual(response.status_code, expected, response.data)

    def test_bad_shelter_never_generates_for_every_shelter(self):
        for value in ("", None, False, 0, []):
            with self.subTest(value=value):
                response = self.client.post(
                    "/api/v1/shifts/generate/", {"shelter_id": value, "weeks": 1},
                    format="json")
                self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Shift.objects.filter(shelter=self.shelter).exists())

    def test_invalid_numbers_and_menu_do_not_write_shifts(self):
        body = {"shelter_id": str(self.shelter.pk),
                "date": (timezone.localdate() + timedelta(days=7)).isoformat()}
        for path, key in (("generate", "weeks"), ("create", "meals_needed")):
            for value in ("abc", None, True, 0, -1, 1.5, 2**31, 1001):
                with self.subTest(path=path, value=value):
                    response = self.client.post(
                        f"/api/v1/shifts/{path}/", {**body, key: value}, format="json")
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(key, str(response.data))
        for extra in ({"menu_item_ids": ["bad"]}, {"start_time": "25:99"}):
            response = self.client.post("/api/v1/shifts/create/", {**body, **extra},
                                        format="json")
            self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Shift.objects.filter(shelter=self.shelter).exists())

    def test_past_signup_dates_are_refused(self):
        today = timezone.localdate()
        for day, status in ((today - timedelta(days=1), 400), (today, 201)):
            resp = self.client.post("/api/v1/shifts/create/", {
                "shelter_id": str(self.shelter.pk),
                "date": day.isoformat()}, format="json")
            self.assertEqual(resp.status_code, status, resp.data)
        self.assertEqual(Shift.objects.get(shelter=self.shelter).date, today)

    def test_caps_are_realistic(self):
        body = {"shelter_id": str(self.shelter.pk),
                "date": (timezone.localdate() + timedelta(days=7)).isoformat()}
        resp = self.client.post("/api/v1/shifts/generate/",
                                {**body, "weeks": 53}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        resp = self.client.post("/api/v1/shifts/create/",
                                {**body, "meals_needed": 1000},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
