from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.shelters.models import Shelter
from apps.shifts.models import Shift, ShiftOffer

from .tests import join_program, make_family


@override_settings(SECURE_SSL_REDIRECT=False)
class MealRankingTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.users, self.families = [], []
        for number, name in enumerate(["Maple", "Cedar"]):
            phone = f"+1425555020{number}"
            user = User.objects.create_user(phone=phone)
            family, _ = make_family(name, phone=phone, user=user)
            join_program(family)
            self.users.append(user)
            self.families.append(family)
        program = self.families[0].program_memberships.first().program
        shelter = Shelter.objects.create(
            program=program, name="Test", meals_needed=40)
        self.shift = Shift.objects.create(
            shelter=shelter, date=timezone.localdate(), meals_needed=40)
        for family, role in zip(self.families, ["cook", "contributor"], strict=True):
            ShiftOffer.objects.create(
                shift=self.shift, family=family, role=role,
                status="accepted")
        self.url = f"/api/v1/shifts/{self.shift.pk}/meal-ranking/"

    def pledge(self, index, meals):
        self.client.force_authenticate(self.users[index])
        return self.client.post(self.url, {"meals": meals}, format="json")

    def test_limits(self):
        for bad in [0, 41, "abc", None]:
            self.assertEqual(self.pledge(0, bad).status_code, 400, bad)

    def test_ranked_by_meals(self):
        self.assertEqual(self.pledge(0, 10).status_code, 200)
        data = self.pledge(1, 25).data
        self.assertEqual([f["meals"] for f in data["families"]], [25, 10])
        self.assertEqual([f["rank"] for f in data["families"]], [1, 2])
        self.assertEqual(data["meals_total"], 35)

    def test_only_signed_up_families_can_pledge(self):
        ShiftOffer.objects.filter(family=self.families[1]).delete()
        self.assertEqual(self.pledge(1, 5).status_code, 403)
