from django.db import models

from apps.core.models import TimeStampedUUIDModel


class RecognitionPost(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    class Tier(models.TextChoices):
        PLATINUM = "platinum", "Platinum"
        GOLD = "gold", "Gold"
        SILVER = "silver", "Silver"
        NONE = "none", "—"

    title = models.CharField(max_length=200)
    body = models.TextField()
    shelter = models.ForeignKey("shelters.Shelter", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="recognition_posts")
    family = models.ForeignKey("families.Family", null=True, blank=True,
                               on_delete=models.SET_NULL, related_name="recognition_posts")
    award_tier = models.CharField(max_length=20, choices=Tier.choices, default=Tier.NONE)
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    signup_url = models.URLField(blank=True,
                                 help_text="Public signup link carried by every post.")
    photo = models.ForeignKey("shifts.Photo", null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="recognition_posts")
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.DRAFT, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title
