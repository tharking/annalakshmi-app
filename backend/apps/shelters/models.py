from django.conf import settings
from django.db import models
from django.utils.text import slugify

from apps.core.models import TimeStampedUUIDModel

# The five starting shelters (seeded by `manage.py seed_demo`).
STARTING_SHELTERS = ["Porchlight", "Helen's Place", "Auburn Shelter",
                     "Friends of Youth", "Sophia's Way"]


class Shelter(TimeStampedUUIDModel):
    name = models.CharField(max_length=160, unique=True)
    slug = models.SlugField(max_length=180, unique=True, blank=True)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=80, blank=True)
    area = models.CharField(max_length=80, blank=True, db_index=True,
                            help_text="Neighbourhood/area, used as a distance proxy "
                                      "in fair scheduling (e.g. Bellevue, Auburn).")
    meals_needed = models.PositiveIntegerField(default=50)
    contact_name = models.CharField(max_length=120, blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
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
