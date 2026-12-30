from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class NotificationLog(TimeStampedUUIDModel):
    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        DEV = "dev", "Dev/console only"
        # Policy-blocked before any provider call (opted out / unknown
        # opt-in / minor with no adult contact). Logged for supervisor
        # visibility; nothing was sent.
        BLOCKED = "blocked", "Blocked by policy (not sent)"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="notifications")
    # Program whose WhatsApp account sent this (null = env account).
    program = models.ForeignKey("programs.Program", null=True, blank=True,
                                on_delete=models.SET_NULL,
                                related_name="notification_logs")
    phone = models.CharField(max_length=20, db_index=True)
    channel = models.CharField(max_length=20, choices=Channel.choices, default=Channel.WHATSAPP)
    template = models.CharField(max_length=80, db_index=True)
    body = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED,
                              db_index=True)
    provider_message_id = models.CharField(max_length=120, blank=True)
    error = models.TextField(blank=True)
    reference_type = models.CharField(max_length=60, blank=True)
    reference_id = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["phone", "template", "-created_at"])]

    def __str__(self):
        return f"{self.template} -> {self.phone} ({self.status})"


class WhatsAppOptIn(TimeStampedUUIDModel):
    """WhatsApp opt-in record for one volunteer family in one program.

    Meta policy guardrail for non-user (phone-only) volunteers: a
    supervisor may attest that an existing volunteer already agreed to
    WhatsApp coordination (basis recorded, with who attested and
    when); without a basis the status stays ``unknown`` and
    business-initiated shift messages are blocked. Programs can
    tighten this per program (see
    ``ProgramChannelConfig.whatsapp_opt_in_strictness``).
    ``opted_out`` is only ever cleared by the volunteer (START reply,
    confirm link, or claim + explicit consent) — never silently by a
    supervisor. OTP login codes are user-initiated authentication and
    are unaffected by this record.
    """

    class Status(models.TextChoices):
        UNKNOWN = "unknown", "Unknown (no basis recorded)"
        ATTESTED = "attested", "Attested by supervisor"
        CONFIRMED = "confirmed", "Confirmed by volunteer"
        OPTED_OUT = "opted_out", "Opted out"

    program = models.ForeignKey("programs.Program", on_delete=models.CASCADE,
                                related_name="whatsapp_opt_ins")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="whatsapp_opt_ins")
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.UNKNOWN, db_index=True)
    # Why we believe this status: e.g. "existing volunteer agreed to
    # WhatsApp coordination" (supervisor attestation), "replied START",
    # "signed up via WhatsApp OTP". Required for attested/confirmed.
    basis = models.TextField(blank=True)
    # supervisor_csv | supervisor_create | supervisor_record |
    # signup | claim | inbound_stop | inbound_start | system
    source = models.CharField(max_length=40, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="whatsapp_opt_ins_recorded",
        help_text="Supervisor who attested/recorded this; null when the "
                  "volunteer acted themselves (STOP/START/claim).")
    recorded_at = models.DateTimeField(null=True, blank=True)
    opted_out_at = models.DateTimeField(null=True, blank=True)
    # First business message to a non-user volunteer is an
    # introduction (program name, why, STOP to opt out), sent once.
    intro_sent_at = models.DateTimeField(null=True, blank=True)
    # Auto-scheduling is OFF by default for every volunteer
    # (Kamal, Dec 22 2026). An organizer or the family explicitly
    # enables it (with at least one mapped shelter) before any
    # Signup is offered automatically.
    # Signup/login/YES never enable it.
    auto_scheduling_enabled = models.BooleanField(default=False,
                                                  db_index=True)
    # Family requested auto-scheduling before picking a
    # nearby shelter. Organizers see this request; it
    # clears when auto-scheduling is turned on or the family
    # cancels/turns it off.
    auto_scheduling_requested_at = models.DateTimeField(
        null=True, blank=True, db_index=True)
    # Two-level opt-out, level 1: auto-scheduling opt-out ("manual
    # only", e.g. MANUAL reply or organizer turns it off). No
    # auto-scheduling/offer messages, but the volunteer stays in
    # the program, can manually pick shifts via link/app, and
    # still gets confirmations/reminders for shifts they chose.
    # Level 2 (program opt-out) is status=opted_out plus the program
    # membership removed/inactive: no program messages at all.
    auto_scheduling_opted_out = models.BooleanField(default=False, db_index=True)
    auto_scheduling_changed_at = models.DateTimeField(null=True, blank=True)
    auto_scheduling_source = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["program__name", "family__name"]
        constraints = [models.UniqueConstraint(
            fields=["program", "family"],
            name="uniq_whatsapp_optin_per_program_family")]

    def __str__(self):
        return f"{self.family.name} in {self.program.name}: {self.status}"


class WhatsAppOptInEvent(TimeStampedUUIDModel):
    """Append-only audit of every opt-in / scheduling state change."""

    class Kind(models.TextChoices):
        OPT_IN = "opt_in", "WhatsApp opt-in status"
        SCHEDULING = "scheduling", "Auto-scheduling (manual-only) state"
        PROGRAM = "program", "Program membership (opt-out / rejoin)"

    opt_in = models.ForeignKey(WhatsAppOptIn, on_delete=models.CASCADE,
                               related_name="events")
    kind = models.CharField(max_length=20, choices=Kind.choices,
                            default=Kind.OPT_IN)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=40)
    basis = models.TextField(blank=True)
    source = models.CharField(max_length=40, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="whatsapp_opt_in_events")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.opt_in}: {self.from_status or '-'} -> {self.to_status}"


class WhatsAppPhoneSuppression(TimeStampedUUIDModel):
    """Phone-level STOP suppression, independent of any family record.

    A STOP reply is honoured immediately even if the number matches
    no volunteer record yet, and it survives later uploads: a
    supervisor attestation can never clear it. Only the volunteer
    (START reply, or claim + explicit consent) removes it.
    ``program`` null = suppressed for every program (STOP received on
    an unrouted/shared number).
    """

    phone = models.CharField(max_length=20, db_index=True)
    program = models.ForeignKey("programs.Program", null=True, blank=True,
                                on_delete=models.CASCADE,
                                related_name="whatsapp_suppressions")
    reason = models.CharField(max_length=120, default="inbound_stop")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["phone", "program"],
                condition=models.Q(program__isnull=False),
                name="uniq_suppression_phone_program"),
            models.UniqueConstraint(
                fields=["phone"],
                condition=models.Q(program__isnull=True),
                name="uniq_suppression_phone_global"),
        ]

    def __str__(self):
        scope = self.program.name if self.program_id else "all programs"
        return f"{self.phone} suppressed ({scope})"


class WhatsAppSendBatch(TimeStampedUUIDModel):
    """Staged trial sending for uploaded volunteer lists.

    Welcome messages for a program go out in chunks (default 10):
    the first trial chunk sends, then sending pauses for an
    observation window (default 24h, per-program configurable, 0
    disables) so the supervisor can observe replies/opt-outs before
    Continue unlocks; an early override needs explicit
    acknowledgement plus a reason, audit-logged. Each chunk is
    judged on its own metrics — cumulative totals never dilute or
    clear a bad chunk. By default a chunk warns (clean the list, or
    the WhatsApp account risks being blocked) on any block/report,
    >=2 program opt-outs/STOPs, >=3 invalid numbers, or a program
    opt-out/STOP rate strictly above the percent threshold (25%);
    thresholds are per-program configurable (count 0 disables that
    trigger). The next chunk never auto-sends: a supervisor must
    explicitly continue (acknowledging any warning, audit-logged).
    Metrics are maintained by communications/batches.py from the
    per-volunteer items (console provider simulates delivery;
    delivered/read/invalid arrive via webhook statuses in prod).
    """

    class Kind(models.TextChoices):
        WELCOME = "welcome", "Volunteer welcome messages"

    class Status(models.TextChoices):
        AWAITING_REVIEW = "awaiting_review", "Trial sent, awaiting supervisor review"
        WARNING = "warning", "Warning: high opt-out rate, review before continuing"
        PAUSED = "paused", "Paused by supervisor"
        COMPLETED = "completed", "All queued messages sent"

    program = models.ForeignKey("programs.Program", on_delete=models.CASCADE,
                                related_name="whatsapp_send_batches")
    kind = models.CharField(max_length=20, choices=Kind.choices,
                            default=Kind.WELCOME)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.AWAITING_REVIEW, db_index=True)
    # Config snapshot at batch creation (per-program channel config),
    # so later channel-config edits never retroactively change the
    # gates on an in-flight batch.
    batch_size = models.PositiveIntegerField(default=10)
    opt_out_threshold_percent = models.PositiveIntegerField(default=25)
    observation_window_hours = models.PositiveIntegerField(default=24)
    block_report_threshold_count = models.PositiveIntegerField(default=1)
    opt_out_threshold_count = models.PositiveIntegerField(default=2)
    invalid_threshold_count = models.PositiveIntegerField(default=3)
    # Metrics (recomputed from items by the update service).
    total_count = models.PositiveIntegerField(default=0)
    queued_count = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    delivered_count = models.PositiveIntegerField(default=0)
    read_count = models.PositiveIntegerField(default=0)
    reply_count = models.PositiveIntegerField(default=0)
    stay_count = models.PositiveIntegerField(default=0)
    manual_only_count = models.PositiveIntegerField(default=0)
    program_opt_out_count = models.PositiveIntegerField(default=0)
    stop_count = models.PositiveIntegerField(default=0)
    block_report_count = models.PositiveIntegerField(default=0)
    invalid_count = models.PositiveIntegerField(default=0)
    trial_sent_at = models.DateTimeField(null=True, blank=True)
    # When the most recent chunk was dispatched; the observation
    # window runs from here (trial_sent_at is the legacy fallback).
    last_chunk_sent_at = models.DateTimeField(null=True, blank=True)
    warning_active = models.BooleanField(default=False)
    warning_message = models.TextField(blank=True)
    # Flattened per-chunk warning reasons [{code, chunk_number,
    # message, count, threshold}, ...]; a reason, once raised for a
    # chunk, is never cleared by later clean chunks.
    warning_reasons = models.JSONField(default=list, blank=True)
    # Last early observation-window override (also in the event
    # audit with who/when/reason).
    observation_override_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="whatsapp_observation_overrides")
    observation_override_at = models.DateTimeField(null=True, blank=True)
    observation_override_reason = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="whatsapp_send_batches")
    last_continued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="whatsapp_batches_continued")
    last_continued_at = models.DateTimeField(null=True, blank=True)
    warning_acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="whatsapp_batch_warnings_acknowledged")
    warning_acknowledged_at = models.DateTimeField(null=True, blank=True)
    paused_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="whatsapp_batches_paused")
    paused_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["program", "status", "-created_at"])]

    @property
    def negative_count(self):
        return self.program_opt_out_count + self.stop_count

    @property
    def negative_rate_percent(self):
        if not self.sent_count:
            return 0
        return round(100 * self.negative_count / self.sent_count, 1)

    def __str__(self):
        return (f"{self.program.name} welcome batch "
                f"({self.status}, {self.sent_count}/{self.total_count} sent)")



class WhatsAppSendBatchChunk(TimeStampedUUIDModel):
    """One dispatched chunk of a staged batch, judged on its own.

    Warning evaluation is per chunk: a bad chunk's warning reasons
    persist even when later chunks are clean and cumulative rates
    look fine. Metrics mirror the batch counters, scoped to this
    chunk's items, and are recomputed by batches.py.
    """

    batch = models.ForeignKey(WhatsAppSendBatch, on_delete=models.CASCADE,
                              related_name="chunks")
    number = models.PositiveIntegerField()
    sent_at = models.DateTimeField(null=True, blank=True)
    item_count = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    delivered_count = models.PositiveIntegerField(default=0)
    read_count = models.PositiveIntegerField(default=0)
    reply_count = models.PositiveIntegerField(default=0)
    stay_count = models.PositiveIntegerField(default=0)
    manual_only_count = models.PositiveIntegerField(default=0)
    program_opt_out_count = models.PositiveIntegerField(default=0)
    stop_count = models.PositiveIntegerField(default=0)
    block_report_count = models.PositiveIntegerField(default=0)
    invalid_count = models.PositiveIntegerField(default=0)
    warning_active = models.BooleanField(default=False)
    warning_reasons = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(
            fields=["batch", "number"], name="uniq_chunk_number_per_batch")]

    def __str__(self):
        return f"{self.batch}: chunk {self.number}"


class WhatsAppSendBatchItem(TimeStampedUUIDModel):
    """One volunteer's welcome message within a staged batch."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued (not yet sent)"
        SENT = "sent", "Sent"
        DELIVERED = "delivered", "Delivered"
        READ = "read", "Read"
        REPLIED = "replied", "Replied"
        BLOCKED = "blocked", "Blocked by policy"
        INVALID = "invalid", "Invalid number"
        FAILED = "failed", "Provider failed"
        CANCELLED = "cancelled", "Cancelled (list cleanup)"

    class Outcome(models.TextChoices):
        NONE = "", "No reply yet"
        STAY = "stay", "Stay (YES)"
        MANUAL_ONLY = "manual_only", "Manual-only (MANUAL)"
        PROGRAM_OPT_OUT = "program_opt_out", "Program opt-out (LEAVE)"
        STOP = "stop", "STOP"
        BLOCK_REPORT = "block_report", "Blocked/reported"

    batch = models.ForeignKey(WhatsAppSendBatch, on_delete=models.CASCADE,
                              related_name="items")
    # Chunk this welcome was dispatched in (null while queued).
    chunk = models.ForeignKey(
        WhatsAppSendBatchChunk, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="items")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="whatsapp_welcome_items")
    phone = models.CharField(max_length=20, db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.QUEUED, db_index=True)
    outcome = models.CharField(max_length=20, choices=Outcome.choices,
                               blank=True, default="")
    reply_keyword = models.CharField(max_length=30, blank=True)
    notification_log = models.ForeignKey(
        NotificationLog, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="send_batch_items")
    provider_message_id = models.CharField(max_length=120, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)
    cleanup_marked = models.BooleanField(default=False)
    cleanup_note = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(
            fields=["batch", "family"], name="uniq_welcome_item_per_batch")]

    def __str__(self):
        return f"Welcome to {self.family.name}: {self.status}"


class WhatsAppSendBatchEvent(TimeStampedUUIDModel):
    """Audit of batch actions: created, chunk sent, warning raised,
    observation-window override (who/when/reason in detail),
    continued (incl. past a warning), paused, cleanup."""

    batch = models.ForeignKey(WhatsAppSendBatch, on_delete=models.CASCADE,
                              related_name="events")
    action = models.CharField(max_length=40)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                              blank=True, on_delete=models.SET_NULL,
                              related_name="whatsapp_send_batch_events")
    detail = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.batch}: {self.action}"


class AppNotification(TimeStampedUUIDModel):
    """In-app mirror of a WhatsApp message, with the same actions.

    One row per recipient phone per WhatsApp send. The WhatsApp
    button payloads are stored verbatim so an in-app tap and a
    WhatsApp tap run the exact same handler; whichever lands first
    marks the row actioned and the other becomes a no-op
    (dedupe across channels). OTP codes and channel tests are
    never mirrored. Bodies are sanitized before storage: secure
    action links / URLs never land in the inbox.
    """

    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="app_notifications")
    recipient_phone = models.CharField(max_length=20, db_index=True)
    family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="app_notifications")
    program = models.ForeignKey(
        "programs.Program", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="app_notifications")
    notification_log = models.OneToOneField(
        NotificationLog, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="app_notification")
    kind = models.CharField(max_length=40, db_index=True)
    title = models.CharField(max_length=160)
    body = models.TextField(blank=True)
    # [{kind, action, label, payload}] — payload is the exact
    # WhatsApp quick-reply payload for that button.
    actions = models.JSONField(default=list, blank=True)
    # {route, params} mobile deep-link target, e.g.
    # {"route": "signups", "params": {"filter": "needs"}}.
    deep_link = models.JSONField(default=dict, blank=True)
    reference_type = models.CharField(max_length=60, blank=True)
    reference_id = models.CharField(max_length=64, blank=True)
    read_at = models.DateTimeField(null=True, blank=True, db_index=True)
    actioned_at = models.DateTimeField(null=True, blank=True)
    action_taken = models.CharField(max_length=60, blank=True)
    # app | whatsapp — which channel resolved the action first.
    action_channel = models.CharField(max_length=20, blank=True)
    push_status = models.CharField(max_length=20, blank=True)
    # Idempotency key for one logical event to one recipient
    # (e.g. "host_submit:<shift>:<user>"); blank = not deduped.
    dedupe_key = models.CharField(
        max_length=200, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient_phone", "-created_at"]),
            models.Index(fields=["family", "-created_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["dedupe_key"],
                condition=~models.Q(dedupe_key=""),
                name="uniq_appnotification_dedupe_key"),
        ]

    def __str__(self):
        return f"{self.kind} -> {self.recipient_phone}"


class PushDevice(TimeStampedUUIDModel):
    """Expo push token for one signed-in device.

    Tokens are per user + device; signing in on a shared phone
    reassigns the token to the new user so pushes never reach the
    previous account. No token exists until the native build runs
    with an EAS project id and the user grants permission.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="push_devices")
    expo_push_token = models.CharField(max_length=200, unique=True)
    platform = models.CharField(max_length=20, blank=True)
    enabled = models.BooleanField(default=True, db_index=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.user} {self.platform} push device"


class PushTicket(TimeStampedUUIDModel):
    """One Expo push ticket: proof Expo accepted a message for a
    device, kept so the receipt can be fetched later (Expo holds
    receipts ~24h; fetch_push_receipts runs on cron). A receipt
    error of DeviceNotRegistered disables the device so dead
    tokens stop receiving pushes. Ticket ids are not secrets and
    carry no message content."""

    class Status(models.TextChoices):
        PENDING = "pending", "Receipt not fetched yet"
        OK = "ok", "Delivered to push service"
        ERROR = "error", "Receipt reported an error"

    notification = models.ForeignKey(
        AppNotification, on_delete=models.CASCADE,
        related_name="push_tickets")
    device = models.ForeignKey(
        PushDevice, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="push_tickets")
    ticket_id = models.CharField(max_length=200, unique=True,
                                 db_index=True)
    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.PENDING, db_index=True)
    # Expo receipt error code, e.g. DeviceNotRegistered.
    error_code = models.CharField(max_length=80, blank=True)
    receipt_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self):
        return f"push ticket {self.ticket_id} {self.status}"


class AppNotificationPreference(TimeStampedUUIDModel):
    """Push preference, separate from WhatsApp opt-in.

    The in-app inbox is the account record and always exists;
    this only gates push delivery. Turning WhatsApp off never
    silently turns push on, and vice versa.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="app_notification_preference")
    push_enabled = models.BooleanField(default=True)
    signup_alerts = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user} push={'on' if self.push_enabled else 'off'}"
