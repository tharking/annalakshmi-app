from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class ImportBatch(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Uploaded"
        PREVIEWED = "previewed", "Previewed"
        APPROVED = "approved", "Approved"
        FAILED = "failed", "Failed"

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="import_batches")
    program = models.ForeignKey("programs.Program", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="import_batches")
    filename = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.UPLOADED, db_index=True)
    total_rows = models.PositiveIntegerField(default=0)
    matched_rows = models.PositiveIntegerField(default=0)
    duplicate_rows = models.PositiveIntegerField(default=0)
    conflict_rows = models.PositiveIntegerField(default=0)
    imported_rows = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]


class ImportRecord(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        MATCHED = "matched", "Matched, ready to import"
        DUPLICATE = "duplicate", "Duplicate of existing service"
        CONFLICT = "conflict", "Conflict, coordinator must resolve"
        IMPORTED = "imported", "Imported"
        SKIPPED = "skipped", "Skipped"

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="records")
    row_number = models.PositiveIntegerField()
    raw_data = models.JSONField(default=dict)
    service_date = models.DateField(null=True, blank=True)
    shelter_name = models.CharField(max_length=160, blank=True)
    family_name = models.CharField(max_length=160, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, db_index=True)
    matched_family = models.ForeignKey("families.Family", null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name="import_records")
    matched_shelter = models.ForeignKey("shelters.Shelter", null=True, blank=True,
                                        on_delete=models.SET_NULL, related_name="import_records")
    message = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["batch", "row_number"]
        constraints = [models.UniqueConstraint(fields=["batch", "row_number"],
                                               name="uniq_import_row_per_batch")]
