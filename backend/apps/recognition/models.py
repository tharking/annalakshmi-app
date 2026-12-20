from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class RecognitionPost(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft, awaiting coordinator approval"
        APPROVED = "approved", "Approved, may publish"
        REJECTED = "rejected", "Rejected by coordinator"
        PUBLISHED = "published", "Published"

    class Tier(models.TextChoices):
        PLATINUM = "platinum", "Platinum"
        GOLD = "gold", "Gold"
        SILVER = "silver", "Silver"
        NONE = "none", "—"

    title = models.CharField(max_length=200)
    body = models.TextField()
    # Program whose channels publish this post; inherited from the
    # shelter when there is one.
    program = models.ForeignKey("programs.Program", null=True, blank=True,
                                on_delete=models.SET_NULL,
                                related_name="recognition_posts")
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
    # Approval gate: only APPROVED posts may publish via providers.
    # The shelter coordinator approves own-shelter posts; the program
    # supervisor may approve program-wide.
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                    blank=True, on_delete=models.SET_NULL,
                                    related_name="recognition_approvals")
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                    blank=True, on_delete=models.SET_NULL,
                                    related_name="recognition_rejections")
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.program_id and self.shelter_id:
            self.program_id = self.shelter.program_id
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
