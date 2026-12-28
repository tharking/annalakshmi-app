# Nearby-shelter mapping replaces the main/primary shelter
# (Kamal, Dec 28 2026): selecting a nearby shelter maps a family to
# it plus every active shelter within a direct 10-mile radius.
#
# Data backfill (runs on deploy): expand every family's existing
# active eligible mappings to their direct 10-mile neighbors
# (distance only; shelters without coordinates gain nobody),
# respecting sticky rows -- an inactive (left/removed) or
# eligible=False mapping is never resurrected. A legacy
# family.preferred_shelter with no mapping row at all counts as an
# anchor so that family keeps its shelters; one whose row is
# inactive/ineligible is a sticky leave. Anchors are pre-backfill
# mappings only, so expansion is direct-radius, never transitive.
# Then the retired main-shelter storage is cleared
# (ShelterVolunteer.preferred, Family.preferred_shelter). The
# columns themselves stay one release for old clients / staging
# readability and are dropped in a follow-up migration.
#
# Staging effect: family counts per shelter rise (each family now
# appears on every shelter within 10 miles of one it already
# served), auto-scheduling offers can come from any mapped
# shelter, and nobody loses a shelter they actively served.

import math

from django.db import migrations, models

NEARBY_RADIUS_MILES = 10.0


def _miles(a, b):
    if None in (a.latitude, a.longitude, b.latitude, b.longitude):
        return None
    lat1, lon1 = math.radians(a.latitude), math.radians(a.longitude)
    lat2, lon2 = math.radians(b.latitude), math.radians(b.longitude)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2)
         * math.sin((lon2 - lon1) / 2) ** 2)
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def backfill_nearby_mappings(apps, schema_editor):
    Shelter = apps.get_model("shelters", "Shelter")
    ShelterVolunteer = apps.get_model("shelters", "ShelterVolunteer")
    Family = apps.get_model("families", "Family")

    shelters = list(Shelter.objects.filter(is_active=True))
    neighbors = {}
    for shelter in shelters:
        neighbors[shelter.id] = [
            other for other in shelters
            if other.id != shelter.id
            and other.program_id == shelter.program_id
            and (_miles(shelter, other) or 999) <= NEARBY_RADIUS_MILES]

    # Exclude nearby-source rows (created by auto-mapping itself)
    # so the expansion is direct-radius and idempotent.
    anchors = list(ShelterVolunteer.objects.filter(
        is_active=True, eligible=True,
        shelter__is_active=True).exclude(
        source="nearby").values_list("family_id", "shelter_id"))
    anchor_pairs = set(anchors)

    # Legacy main shelter with no mapping row: keep that family
    # mapped (plus neighbors) instead of dropping its shelters.
    for family in Family.objects.filter(
            preferred_shelter__isnull=False,
            preferred_shelter__is_active=True):
        shelter_id = family.preferred_shelter_id
        if (family.id, shelter_id) in anchor_pairs:
            continue
        if ShelterVolunteer.objects.filter(
                family_id=family.id, shelter_id=shelter_id).exists():
            continue  # sticky leave / ineligible
        ShelterVolunteer.objects.create(
            family_id=family.id, shelter_id=shelter_id,
            is_active=True, eligible=True, preferred=False,
            source="nearby")
        anchors.append((family.id, shelter_id))

    for family_id, shelter_id in anchors:
        for neighbor in neighbors.get(shelter_id, []):
            # Create-only: any existing row (active, left, or
            # ineligible) is left exactly as it is.
            ShelterVolunteer.objects.get_or_create(
                family_id=family_id, shelter_id=neighbor.id,
                defaults={"is_active": True, "eligible": True,
                          "preferred": False, "source": "nearby"})

    ShelterVolunteer.objects.filter(preferred=True).update(
        preferred=False)
    Family.objects.filter(preferred_shelter__isnull=False).update(
        preferred_shelter=None)


class Migration(migrations.Migration):

    dependencies = [
        ("shelters", "0004_shelter_coords_shift_grouping"),
        ("families", "0013_invite_number_match"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="sheltervolunteer",
            options={"ordering": ["shelter__name", "family__name"]},
        ),
        migrations.AlterField(
            model_name="sheltervolunteer",
            name="preferred",
            field=models.BooleanField(
                default=False,
                help_text="Retired main-shelter flag; unused."),
        ),
        migrations.AlterField(
            model_name="sheltervolunteer",
            name="source",
            field=models.CharField(
                choices=[
                    ("self", "Volunteer joined"),
                    ("coordinator", "Coordinator mapped"),
                    ("supervisor", "Supervisor mapped"),
                    ("import", "Supervisor CSV upload"),
                    ("nearby", "Nearby shelter auto-map"),
                ],
                default="self", max_length=20),
        ),
        migrations.RunPython(backfill_nearby_mappings,
                             migrations.RunPython.noop),
    ]
