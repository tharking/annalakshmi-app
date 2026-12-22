"""Seed the Sewa Annalakshmi program + five shelters + DEMO data.

All demo people use 555-01xx numbers (reserved fictional range) and
"Demo ..." names. No real personal data. Idempotent: safe to re-run.
Demo Organizer login: phone +1 555-010-0001 via OTP (dev_code in DEBUG).
Demo Organizer with setup access (all shelters): +1 555-010-0002.
Both present simply as Organizer; only shelter scope/setup differs.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import User
from apps.families.models import Family, FamilyMember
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
    "Porchlight": ("Bellevue", "Bellevue", 60),
    "Helen's Place": ("Kirkland", "Eastside", 40),
    "Auburn Shelter": ("Auburn", "South King", 50),
    "Friends of Youth": ("Kirkland", "Eastside", 35),
    "Sophia's Way": ("Bellevue", "Bellevue", 45),
}
AREAS = ["Bellevue", "Redmond", "Kirkland", "Bothell", "Seattle", "Auburn",
         "Issaquah", "Sammamish"]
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
    help = ("Seed Sewa Annalakshmi program, five shelters, demo families "
            "(masked contacts), menus, shifts.")

    def handle(self, *args, **options):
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

        supervisor, _ = User.objects.get_or_create(
            phone="+15550100002",
            defaults={"name": "Demo Organizer"})
        if supervisor.name == "Demo Program Supervisor":
            supervisor.name = "Demo Organizer"
            supervisor.save(update_fields=["name"])
        ProgramSupervisor.objects.update_or_create(
            program=program, user=supervisor, defaults={"is_active": True})

        coordinator, _ = User.objects.get_or_create(
            phone="+15550100001",
            defaults={"name": "Demo Organizer"})
        if coordinator.name in ("Demo Coordinator", "Demo Shelter Lead"):
            coordinator.name = "Demo Organizer"
            coordinator.save(update_fields=["name"])
        if coordinator.is_staff:
            # Pure shelter-organizer demo (audit): not a global admin.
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
        for i in range(1, 19):  # 18 demo families -> Platinum/Gold/Silver spread
            fam, _ = Family.objects.update_or_create(
                name=f"Demo Family {i:02d}",
                defaults={"city": AREAS[i % len(AREAS)], "area": AREAS[i % len(AREAS)],
                          "preferred_shelter": shelter_list[i % len(shelter_list)],
                          "is_demo": True, "is_active": True,
                          "home_address": f"{100 + i} Demo Street (fictional)"})
            phone = f"+1555010{i:04d}"  # 555-010-xxxx fictional range
            user, _ = User.objects.get_or_create(
                phone=phone, defaults={"name": f"Demo Parent {i:02d}"})
            FamilyMember.objects.update_or_create(
                family=fam, phone=phone,
                defaults={"user": user, "name": f"Demo Parent {i:02d}",
                          "relationship": "self", "phone_verified": True,
                          "is_primary": True})
            FamilyMember.objects.update_or_create(
                family=fam, name=f"Demo Child {i:02d}",
                defaults={"relationship": "child", "is_minor_override": True})
            ProgramMembership.objects.update_or_create(
                program=program, family=fam,
                defaults={"status": ProgramMembership.Status.ACTIVE,
                          "joined_via": "seed"})
            ShelterVolunteer.objects.get_or_create(
                shelter=shelter_list[i % len(shelter_list)], family=fam)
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
                    defaults={"meals_served": 50, "source": "seed_demo"})
                created += int(was)
        # One cooking-party join so that path is visible in demo data.
        party_date = today + timedelta(days=(6 - today.weekday()) % 7 or 7)
        party, _ = CookingParty.objects.get_or_create(
            host_family=families[0], date=party_date,
            defaults={"program": program, "title": "Demo Sunday Cooking Party",
                      "address": "101 Demo Street (fictional, host-only until accepted)",
                      "city": "Bellevue", "area": "Bellevue", "capacity_guests": 8})
        party.menu_items.set(MenuItem.objects.all()[:4])

        # Correct any future demo shifts seeded on a wrong weekday
        # (service day is Sunday), then top up the next 12 Sundays.
        fixed = fix_non_sunday_shifts(shelter_list, today=today)
        if fixed["moved"] or fixed["deleted"] or fixed["skipped"]:
            self.stdout.write(f"Shift dates fixed: {fixed}")
        shifts_created = 0
        for shelter in shelter_list:
            shifts_created += len(generate_shifts(shelter, weeks=12))
        self.stdout.write(self.style.SUCCESS(
            f"Seeded {len(shelters)} shelters, {len(families)} demo families, "
            f"{created} demo service records, {shifts_created} new Sunday shifts. "
            f"Demo Organizer +15550100001, demo Organizer with setup "
            f"access +15550100002 (OTP; dev_code shown in DEBUG)."))
