"""Seed Annalakshmi by Sewa Seattle: five shelters, realistic
families, menus and Signups for review and feedback. People use
555-01xx numbers and realistic names, no numbers in names.
Organizer login: +1 555-010-0001. Setup access: +1 555-010-0002.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import User
from apps.families.models import Family, FamilyMember, OnboardingState
from apps.programs.models import (
    ProgramChannelConfig,
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import (
    KNOWN_SHELTER_COORDS,
    STARTING_SHELTERS,
    CoordinatorAssignment,
    Shelter,
    ShelterVolunteer,
)
from apps.shifts.models import CookingParty, MenuItem, ServiceRecord
from apps.shifts.services import fix_non_sunday_shifts, generate_shifts

SHELTER_INFO = {
    "Porchlight": ("Bellevue", "Bellevue", 120),
    "Helen's Place": ("Kirkland", "Eastside", 30),
    "Auburn Shelter": ("Auburn", "South King", 100),
    "Friends of Youth": ("Kirkland", "Eastside", 26),
    "Sophia's Way": ("Bellevue", "Bellevue", 40),
}
MENUS = [
    ("Vegetable Biryani", "main", "Fragrant rice with seasonal vegetables and raita."),
    ("Dal Tadka", "main", "Yellow lentils tempered with ghee, garlic and cumin."),
    ("Chole Masala", "main", "Chickpeas simmered in tomato-onion masala."),
    ("Jeera Rice", "bread", "Basmati rice with cumin."),
    ("Whole Wheat Roti", "bread", "Soft hand-rolled rotis."),
    ("Mixed Vegetable Sabzi", "side", "Seasonal vegetables, mild spices."),
    ("Cucumber Raita", "side", "Yogurt, cucumber and roasted cumin."),
    ("Gulab Jamun", "dessert", "Warm milk dumplings in rose syrup."),
    ("Masala Chai", "drink", "Spiced tea with milk."),
]


class Command(BaseCommand):
    help = "Seed Annalakshmi shelters, families, menus and Signups."

    def handle(self, *args, **options):
        from apps.shifts.feed import feed_suppressed

        with feed_suppressed():
            return self._handle(*args, **options)

    def _handle(self, *args, **options):
        program = get_default_program()
        ProgramChannelConfig.objects.get_or_create(program=program)
        self.stdout.write(f"Program: {program.name} ({program.slug})")
        shelters = {}
        for name in STARTING_SHELTERS:
            city, area, meals = SHELTER_INFO[name]
            lat, lon = KNOWN_SHELTER_COORDS[name.lower()]
            shelter, _ = Shelter.objects.update_or_create(
                program=program, name=name,
                defaults={"city": city, "area": area, "meals_needed": meals,
                          "is_active": True,
                          "notes": "Starting shelter (seed). Confirm address "
                                   "and contact with the shelter. "
                                   "Latitude/longitude are approximate and "
                                   "editable (10-mile grouping)."})
            if shelter.latitude is None or shelter.longitude is None:
                # Seed/backfill only; never overwrite an edited value.
                shelter.latitude, shelter.longitude = lat, lon
                shelter.save(update_fields=["latitude", "longitude"])
            shelters[name] = shelter
        self.stdout.write(f"Shelters: {', '.join(shelters)}")

        # Test organizer: prefilled code, no WhatsApp (see
        # ensure_test_organizer warning; seed data is fictional).
        test_organizer, _ = User.objects.get_or_create(
            phone="+15555555555", defaults={"name": "Test Organizer"})
        ProgramSupervisor.objects.update_or_create(
            program=program, user=test_organizer,
            defaults={"is_active": True})
        supervisor, _ = User.objects.get_or_create(
            phone="+15550100002",
            defaults={"name": "Meera Nair"})
        if supervisor.name.startswith("Demo"):
            supervisor.name = "Meera Nair"
            supervisor.save(update_fields=["name"])
        ProgramSupervisor.objects.update_or_create(
            program=program, user=supervisor, defaults={"is_active": True})

        coordinator, _ = User.objects.get_or_create(
            phone="+15550100001",
            defaults={"name": "Arjun Patel"})
        if coordinator.name.startswith("Demo"):
            coordinator.name = "Arjun Patel"
            coordinator.save(update_fields=["name"])
        if coordinator.is_staff:
            # Shelter organizer: not a global admin.
            coordinator.is_staff = False
            coordinator.save(update_fields=["is_staff"])
        for shelter in shelters.values():
            CoordinatorAssignment.objects.get_or_create(user=coordinator, shelter=shelter)

        for name, category, desc in MENUS:
            MenuItem.objects.update_or_create(
                name=name, defaults={"category": category, "description": desc})

        today = timezone.localdate()
        shelter_list = list(shelters.values())
        families = []
        names = ["Priya Sharma", "Rohan Mehta", "Anita Desai",
                 "Vikram Rao", "Kavita Singh", "Nikhil Verma",
                 "Divya Nair", "Sanjay Gupta", "Pooja Iyer",
                 "Amit Khanna", "Rekha Menon", "Karan Malhotra",
                 "Neha Kapoor", "Rajesh Pillai", "Sunita Joshi",
                 "Manoj Bhatt", "Geeta Kulkarni", "Harish Chandra"]
        streets = ["Maple Grove Lane", "Cedar Ridge Drive",
                   "Lakeview Terrace", "Willow Creek Road",
                   "Summit Ridge Court", "Fern Hollow Lane"]
        for i, person in enumerate(names, start=1):
            fam, _ = Family.objects.update_or_create(
                name=f"{person.split()[-1]} family",
                defaults={"is_demo": True, "is_active": True,
                          "home_address": streets[i % len(streets)]})
            phone = f"+1555010{i:04d}"  # 555-010-xxxx fictional range
            user, _ = User.objects.get_or_create(
                phone=phone, defaults={"name": person})
            FamilyMember.objects.update_or_create(
                family=fam, phone=phone,
                defaults={"user": user, "name": person,
                          "relationship": "self", "phone_verified": True,
                          "is_primary": True})
            FamilyMember.objects.update_or_create(
                family=fam, name=["Aarav","Ishita","Kabir","Ananya","Dev","Mira"][i % 6] + " " + person.split()[-1],
                defaults={"relationship": "child", "is_minor_override": True})
            ProgramMembership.objects.update_or_create(
                program=program, family=fam,
                defaults={"status": ProgramMembership.Status.ACTIVE,
                          "joined_via": "seed"})
            # Nearby pick: also maps direct 10-mile neighbors.
            from apps.shelters.nearby import map_family_to_nearby

            map_family_to_nearby(
                fam, shelter_list[i % len(shelter_list)],
                source=ShelterVolunteer.Source.SELF)
            families.append(fam)

        # Past services: family 01 served most, tapering down, across shelters.
        created = 0
        for idx, fam in enumerate(families):
            count = max(1, 9 - idx // 2)
            for j in range(count):
                service_date = today - timedelta(days=20 + j * 35 + idx)
                _, was = ServiceRecord.objects.get_or_create(
                    family=fam, shelter=shelter_list[(idx + j) % len(shelter_list)],
                    service_date=service_date, kind=ServiceRecord.Kind.COOK_DELIVERY,
                    defaults={"meals_served": 50, "source": "seed"})
                created += int(was)
        # One upcoming cooking party.
        party_date = today + timedelta(days=(6 - today.weekday()) % 7 or 7)
        party, _ = CookingParty.objects.get_or_create(
            host_family=families[0], date=party_date,
            defaults={"program": program, "title": "Sunday cooking together",
                      "address": "Maple Grove Lane",
                      "capacity_guests": 8})
        party.menu_items.set(MenuItem.objects.all()[:4])

        # Correct any future shifts seeded on a wrong weekday
        # (service day is Signup), then top up the next 12 Signups.
        fixed = fix_non_sunday_shifts(shelter_list, today=today)
        if fixed["moved"] or fixed["deleted"] or fixed["skipped"]:
            self.stdout.write(f"Shift dates fixed: {fixed}")
        shifts_created = 0
        for shelter in shelter_list:
            shifts_created += len(generate_shifts(shelter, weeks=12))
        # Demo accounts have already confirmed their names.
        for demo_user in User.objects.filter(phone__startswith="+155501"):
            OnboardingState.objects.update_or_create(
                user=demo_user,
                defaults={"name_completed_at": timezone.now()})

        self.stdout.write(self.style.SUCCESS(
            f"Seeded {len(shelters)} shelters, {len(families)} families, "
            f"{created} service records, {shifts_created} new signups. "
            f"Organizer +15550100001, organizer with setup "
            f"access +15550100002 (OTP; dev_code shown in DEBUG)."))
