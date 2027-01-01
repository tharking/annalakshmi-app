from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.text import slugify

from apps.core.models import TimeStampedUUIDModel
from apps.programs.models import default_program_id

# The five starting shelters (seeded by `manage.py seed_demo`).
STARTING_SHELTERS = ["Porchlight", "Helen's Place", "Auburn Shelter",
                     "Friends of Youth", "Sophia's Way"]

# Approximate coordinates for the five known shelters. Authoritative
# drop-off addresses are the ones organizers enter from the Sewa
# Seattle WhatsApp group description (Kamal, Dec 26, 2026):
# Porchlight 13668 SE Eastgate Way, Bellevue WA 98005; Sophia's Way
# 3032 Bellevue Way NE, Bellevue 98004; Helen's Place 8045 120th
# Ave NE, Kirkland 98033; Friends of Youth 12735 Willows Rd NE,
# Kirkland WA 98034; Auburn Shelter 9 16th St NW, Auburn, WA 98001.
# Earlier comments cited different Friends of Youth / Auburn
# addresses from the initial bootstrap with no source; do not use
# those. Coordinates below are editable starting points for the
# 10-mile Signup grouping, not surveyed locations: an organizer can
# correct latitude/longitude on the shelter edit screen / admin,
# and backfill/seed never overwrite a value already set.
KNOWN_SHELTER_COORDS = {
    "porchlight": (47.5810, -122.1582),
    "sophia's way": (47.6101, -122.2007),
    "helen's place": (47.6780, -122.1830),
    "friends of youth": (47.7190, -122.1646),
    "auburn shelter": (47.3239, -122.2270),
}


class Shelter(TimeStampedUUIDModel):
    # A shelter belongs to exactly one program. Name/slug are unique
    # only within the program and address is never globally unique:
    # two programs (even in the same city) may each have a
    # "Porchlight", or serve the same physical shelter on different
    # schedules as separate shelter records.
    program = models.ForeignKey("programs.Program", on_delete=models.CASCADE,
                                related_name="shelters",
                                default=default_program_id)
    name = models.CharField(max_length=160)
    slug = models.SlugField(max_length=180, blank=True)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=80, blank=True)
    area = models.CharField(max_length=80, blank=True, db_index=True,
                            help_text="Neighbourhood/area, used as a distance proxy "
                                      "in fair scheduling (e.g. Bellevue, Auburn).")
    # For 10-mile Signup grouping. Blank = grouping falls back to
    # same city/area (flagged as such). Editable; approximate is fine.
    latitude = models.FloatField(
        null=True, blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
        help_text="Approximate latitude, for grouping nearby shelters "
                  "onto one host. Editable.")
    longitude = models.FloatField(
        null=True, blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
        help_text="Approximate longitude, for grouping nearby shelters "
                  "onto one host. Editable.")
    meals_needed = models.PositiveIntegerField(default=50)
    contact_name = models.CharField(max_length=120, blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    # Ring 1 (signed-in volunteers): notes for volunteers.
    notes = models.TextField(blank=True)
    # Ring 2 (Signup team + organizers): drop-off instructions.
    dropoff_instructions = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["program__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["program", "name"],
                                    name="uniq_shelter_name_per_program"),
            models.UniqueConstraint(fields=["program", "slug"],
                                    name="uniq_shelter_slug_per_program"),
        ]

    def save(self, *args, **kwargs):
        if not self.program_id:
            # Legacy/pre-program creation lands in the default program.
            from apps.programs.models import get_default_program

            self.program = get_default_program()
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class CoordinatorAssignment(TimeStampedUUIDModel):
    class Role(models.TextChoices):
        COORDINATOR = "coordinator", "Coordinator"
        ADMIN = "admin", "Admin"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="coordinator_assignments")
    shelter = models.ForeignKey(Shelter, on_delete=models.CASCADE,
                                related_name="coordinator_assignments")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.COORDINATOR)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["user", "shelter"], name="uniq_coordinator_per_shelter")]

    def __str__(self):
        return f"{self.user} coordinates {self.shelter}"


class ShelterVolunteer(TimeStampedUUIDModel):
    """Shelter <-> volunteer-family mapping for scheduling.

    There is no main/primary shelter: selecting a nearby shelter
    maps the family to it plus every active shelter within a direct
    10-mile radius (apps.shelters.nearby), and a new shelter
    auto-attaches families serving nearby shelters. A coordinator
    may also map a family directly; a volunteer may self-join/leave
    a shelter in a program they belong to. Leaving deactivates the
    row (history/notes survive) and sticks: auto-mapping never
    resurrects an inactive or ineligible row. Rejoining that exact
    shelter reactivates it.
    """

    class Source(models.TextChoices):
        SELF = "self", "Volunteer joined"
        COORDINATOR = "coordinator", "Coordinator mapped"
        SUPERVISOR = "supervisor", "Supervisor mapped"
        IMPORT = "import", "Supervisor CSV upload"
        NEARBY = "nearby", "Nearby shelter auto-map"

    shelter = models.ForeignKey(Shelter, on_delete=models.CASCADE,
                                related_name="volunteer_mappings")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="shelter_mappings")
    eligible = models.BooleanField(
        default=True, help_text="False = never offer this shelter's shifts.")
    # Retired main-shelter flag: kept (always False, cleared by the
    # nearby backfill migration) for one release so old clients and
    # staging data stay readable; drop in a follow-up migration.
    preferred = models.BooleanField(
        default=False, help_text="Retired main-shelter flag; unused.")
    is_active = models.BooleanField(default=True, db_index=True)
    source = models.CharField(max_length=20, choices=Source.choices,
                              default=Source.SELF)
    notes = models.TextField(blank=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.SET_NULL,
                                 related_name="shelter_volunteers_added")

    class Meta:
        ordering = ["shelter__name", "family__name"]
        constraints = [models.UniqueConstraint(
            fields=["shelter", "family"], name="uniq_volunteer_per_shelter")]

    def __str__(self):
        return f"{self.family.name} @ {self.shelter.name}"
