import uuid

from django.db import models


class TimeStampedUUIDModel(models.Model):
    """Base for every domain model: UUID PK + created/updated timestamps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]


class ClientError(TimeStampedUUIDModel):
    """JS crash report from the mobile CrashBoundary (telemetry Phase A).

    Identity is a server-computed HMAC hash of the family id only.
    Every free-text field is scrubbed with log_scrub before save;
    phone/name/email/payment/address/message/photo/OTP/token data
    must never be stored here. Retention: 90 days (cleanup_telemetry).
    """

    hashed_family_id = models.CharField(max_length=64, blank=True, db_index=True)
    error_type = models.CharField(max_length=120, db_index=True)
    message = models.TextField(blank=True)
    stack = models.TextField(blank=True)
    screen = models.CharField(max_length=120, blank=True, db_index=True)
    app_version = models.CharField(max_length=40, blank=True)
    build_number = models.CharField(max_length=40, blank=True)
    ota_update_id = models.CharField(max_length=120, blank=True, db_index=True)
    platform = models.CharField(max_length=20, blank=True)
    os_version = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["error_type", "screen", "-created_at"])]


class TelemetryEvent(TimeStampedUUIDModel):
    """Allowlisted client usage event (telemetry Phase A).

    Event names are an allowlist (see telemetry.ALLOWED_EVENTS);
    properties keep only allowlisted keys with scrubbed values.
    No free text, no autocapture, no session replay. Hashed family
    id only. Retention: 90 days (cleanup_telemetry).
    """

    hashed_family_id = models.CharField(max_length=64, blank=True, db_index=True)
    event = models.CharField(max_length=40, db_index=True)
    screen = models.CharField(max_length=120, blank=True)
    properties = models.JSONField(default=dict, blank=True)
    app_version = models.CharField(max_length=40, blank=True)
    build_number = models.CharField(max_length=40, blank=True)
    ota_update_id = models.CharField(max_length=120, blank=True)
    platform = models.CharField(max_length=20, blank=True)
    # Client-reported occurrence time (clamped server-side); created_at
    # stays the server ingest time used for retention.
    occurred_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["event", "-created_at"])]


class RequestStat(TimeStampedUUIDModel):
    """Aggregated API request stats (telemetry Phase A).

    One row per hour bucket + route pattern + method + status.
    Route pattern only (no ids, no query string, no body). Duration
    histogram buckets give approximate p50/p95 without storing
    per-request rows. Retention: 90 days (cleanup_telemetry).
    """

    bucket_start = models.DateTimeField(db_index=True)
    route = models.CharField(max_length=200, db_index=True)
    method = models.CharField(max_length=10)
    status = models.PositiveSmallIntegerField(db_index=True)
    count = models.PositiveIntegerField(default=0)
    total_ms = models.BigIntegerField(default=0)
    max_ms = models.PositiveIntegerField(default=0)
    # Histogram upper bounds in ms: <=50, <=100, <=250, <=500,
    # <=1000, <=2500, >2500.
    bucket_le_50 = models.PositiveIntegerField(default=0)
    bucket_le_100 = models.PositiveIntegerField(default=0)
    bucket_le_250 = models.PositiveIntegerField(default=0)
    bucket_le_500 = models.PositiveIntegerField(default=0)
    bucket_le_1000 = models.PositiveIntegerField(default=0)
    bucket_le_2500 = models.PositiveIntegerField(default=0)
    bucket_gt_2500 = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-bucket_start"]
        constraints = [models.UniqueConstraint(
            fields=["bucket_start", "route", "method", "status"],
            name="uniq_request_stat_bucket_route_method_status")]
