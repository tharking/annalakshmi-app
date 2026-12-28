"""Programs: the multi-program tenancy unit.

Design decisions (Kamal, Dec 20 2026):
- A Program (e.g. Annalakshmi by Sewa Seattle) owns its shelters, volunteer
  families, and its own WhatsApp / Facebook / Instagram channels,
  editable in-app by its Program Supervisor(s). The Program is the
  isolation boundary, NOT the city: one city can have several
  programs run by different supervisors with different volunteers,
  fully isolated from each other. City/region are descriptive only,
  never a uniqueness constraint.
- A shelter belongs to exactly one program. Shifts, offers, parties,
  awards and recognition inherit their program through the shelter
  (parties/recognition also store it directly for shelter-less cases).
- A family may join multiple programs (ProgramMembership per program).
- A Program Supervisor manages shelters, volunteers and channel
  config for their program only. Shelter coordinators keep their
  per-shelter role. Staff/superuser (global admin) manages all.
- Signup links carry the program slug, so joiners land in the right
  program when they pick a shelter.
"""
import json

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import TimeStampedUUIDModel

from .secrets import decrypt_secret, encrypt_secret

# The pre-seeded starting program; also the fallback for legacy
# shelter-only signup links and rows created before programs existed.
DEFAULT_PROGRAM_SLUG = "sewa-annalakshmi"
DEFAULT_PROGRAM_NAME = "Sewa Annalakshmi"


def default_test_phone_numbers():
    return ["+15555555555"]


class Program(TimeStampedUUIDModel):
    name = models.CharField(max_length=160)
    slug = models.SlugField(max_length=180, unique=True, blank=True,
                            help_text="Used in signup links: /signup/<slug>/...")
    description = models.TextField(blank=True)
    # Descriptive only: multiple programs may share a city/region.
    city = models.CharField(max_length=80, blank=True)
    region = models.CharField(max_length=80, blank=True)
    # Branding shown on signup / in-app program switcher.
    brand_name = models.CharField(max_length=160, blank=True,
                                  help_text="Display name; defaults to name.")
    tagline = models.CharField(max_length=200, blank=True)
    logo_url = models.URLField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    is_default = models.BooleanField(
        default=False, help_text="Fallback program for legacy links/rows.")
    # Program auto-scheduling kill switch (Phase 2: the only auto
    # knob left; gap/cap/wait/cadence deleted). Off pauses all
    # auto invites; organizer invites and manual signup still work.
    auto_scheduling_enabled = models.BooleanField(default=True)
    # Kamal, Dec 27 2026: when ON, new volunteers can only join via
    # an organizer/family/Signup invite. Default OFF: anyone who
    # downloads the app may join. Existing members unaffected.
    requires_organizer_invite = models.BooleanField(default=False)
    # Organizer-controlled test numbers: prefilled sign-in code, no
    # WhatsApp sent. In production ONLY numbers on this explicit
    # list get that treatment; staging/local also accept the
    # fictional 555-01XX pattern. WARNING: anyone who knows a
    # listed number can sign in as it (code is shown), so a listed
    # organizer number exposes real data to anyone with the link.
    test_phone_numbers = models.JSONField(
        default=default_test_phone_numbers, blank=True,
        help_text="Explicit test numbers, e.g. [+15555555555].")
    # Organizer-managed block list (E.164 numbers). A blocked number
    # (and its family, so another family number cannot bypass it)
    # cannot sign up to host, join, or deliver, and is never
    # auto-scheduled. Sign-in, history, and profile stay available.
    blocked_phone_numbers = models.JSONField(default=list, blank=True)
    # Beta track invite list (E.164 numbers), organizer-managed in
    # Program settings. Only consulted when APP_ENVIRONMENT=beta;
    # alpha is internal and production is open to everyone.
    beta_allowlist_phone_numbers = models.JSONField(
        default=list, blank=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        if not self.brand_name:
            self.brand_name = self.name
        super().save(*args, **kwargs)

    @property
    def signup_path(self):
        return f"/signup/{self.slug}"

    def signup_url(self, shelter_slug=None):
        # PUBLIC_SIGNUP_URL is the web/deep-link origin for signup
        # (defaults to PUBLIC_BASE_URL + /signup). Honour it so
        # split-host deploys (web and API on different domains, as
        # on Railway staging) generate links that resolve to the
        # web app instead of a 404 on the API host.
        base = settings.PUBLIC_SIGNUP_URL.rstrip("/")
        path = f"{base}/{self.slug}"
        return f"{path}/{shelter_slug}" if shelter_slug else path

    def __str__(self):
        return self.name


def get_default_program():
    """The seeded Annalakshmi by Sewa Seattle, created on first use.

    Used by the data migration, seed_demo, legacy shelter-only signup
    links, and any pre-program rows, so existing behavior keeps
    working unchanged for the single starting program.
    """
    slug = getattr(settings, "DEFAULT_PROGRAM_SLUG", "") or DEFAULT_PROGRAM_SLUG
    # values() so this also works mid-migration, before newer
    # Program columns exist (FK default callables run then).
    row = (Program.objects.filter(is_default=True)
           .values("id", "is_default").first()
           or Program.objects.filter(slug=slug)
           .values("id", "is_default").first())
    program = (Program.objects.only("id", "is_default").filter(pk=row["id"]).first() if row else None)
    if row and not row["is_default"]:
        Program.objects.filter(pk=row["id"]).update(is_default=True)
        return program
    if program is None:
        from django.db import transaction
        try:
            with transaction.atomic():
                program = Program.objects.create(
                name=DEFAULT_PROGRAM_NAME, slug=slug,
                brand_name="Annalakshmi", tagline="Together We Serve Better",
                description="Sewa Seattle's Signup food cooking, pickup and "
                            "delivery program for homeless shelters.",
                    city="Seattle", region="Puget Sound", is_default=True)
        except Exception:
            # Mid-migration (newer columns not yet added) and no
            # program row exists: FK defaults only need an id, and
            # no shelter rows can reference a program that does not
            # exist yet. Real creation happens on first normal use.
            import uuid
            return Program(id=uuid.uuid4(), slug=slug, is_default=True)
    return program


def default_program_id():
    """FK default: existing/legacy shelters land in the default program."""
    return get_default_program().id


class ProgramMembership(TimeStampedUUIDModel):
    """A volunteer family belongs to a program (may join several)."""

    class Role(models.TextChoices):
        VOLUNTEER = "volunteer", "Volunteer family"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REMOVED = "removed", "Removed"

    program = models.ForeignKey(Program, on_delete=models.CASCADE,
                                related_name="memberships")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="program_memberships")
    role = models.CharField(max_length=20, choices=Role.choices,
                            default=Role.VOLUNTEER)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.ACTIVE, db_index=True)
    joined_via = models.CharField(
        max_length=40, default="app",
        help_text="signup_link | app | supervisor | seed | migration")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.SET_NULL,
                                 related_name="program_memberships_added")

    class Meta:
        ordering = ["program__name", "family__name"]
        constraints = [models.UniqueConstraint(
            fields=["program", "family"], name="uniq_family_per_program")]

    def __str__(self):
        return f"{self.family.name} in {self.program.name}"


class ProgramSupervisor(TimeStampedUUIDModel):
    """Program Supervisor role: manages one program end to end."""

    program = models.ForeignKey(Program, on_delete=models.CASCADE,
                                related_name="supervisors")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="program_supervisions")
    is_active = models.BooleanField(default=True, db_index=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.SET_NULL,
                                 related_name="program_supervisors_added")

    class Meta:
        ordering = ["program__name", "user__phone"]
        constraints = [models.UniqueConstraint(
            fields=["program", "user"], name="uniq_supervisor_per_program")]

    def __str__(self):
        return f"{self.user} supervises {self.program.name}"


# Secret fields on ProgramChannelConfig, stored encrypted in *_enc
# columns and exposed write-only through the API.
SECRET_FIELDS = ("whatsapp_access_token", "whatsapp_app_secret",
                 "whatsapp_webhook_verify_token", "facebook_page_access_token",
                 "instagram_access_token")


class ProgramChannelConfig(TimeStampedUUIDModel):
    """Per-program WhatsApp / Facebook / Instagram channel config.

    Supervisor-editable in the app after deployment. Non-secret values
    are plain columns; secrets live in *_enc columns (Fernet, see
    secrets.py) and are only ever set through set_secret() and read
    server-side through get_secret(). Provider resolution prefers
    this config over deployment env vars (see communications).
    """

    class PostingMode(models.TextChoices):
        DRY_RUN = "dry_run", "Dry run (log only)"
        LIVE = "live", "Live"

    class OptInStrictness(models.TextChoices):
        # Default (Kamal, Dec 20 2026): a supervisor may attest that
        # an existing volunteer already agreed to WhatsApp
        # coordination, basis recorded. Attested + confirmed receive
        # shift messages; unknown does not.
        ATTESTATION_ALLOWED = "attestation_allowed", "Supervisor attestation allowed"
        # Tightened: only volunteer-confirmed opt-ins receive
        # business-initiated shift messages.
        CONFIRMATION_REQUIRED = "confirmation_required", "Volunteer confirmation required"

    program = models.OneToOneField(Program, on_delete=models.CASCADE,
                                   related_name="channel_config")

    # WhatsApp (this program's own WhatsApp Business account/number).
    whatsapp_enabled = models.BooleanField(default=False)
    whatsapp_phone_number_id = models.CharField(max_length=80, blank=True)
    whatsapp_business_account_id = models.CharField(max_length=80, blank=True)
    whatsapp_display_number = models.CharField(
        max_length=32, blank=True, help_text="Human-readable sender number.")
    whatsapp_api_version = models.CharField(max_length=20, blank=True)
    whatsapp_template_language = models.CharField(max_length=20, blank=True)
    # Template names are per WhatsApp account; blank = env/default name.
    whatsapp_otp_template = models.CharField(max_length=120, blank=True)
    whatsapp_offer_template = models.CharField(max_length=120, blank=True)
    # signup_invite Utility template name, set only once Meta
    # approves it; blank = fall back to the offer template.
    whatsapp_signup_invite_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_confirmed_template = models.CharField(max_length=120, blank=True)
    whatsapp_reminder_1month_template = models.CharField(max_length=120, blank=True)
    whatsapp_reminder_1week_template = models.CharField(max_length=120, blank=True)
    whatsapp_recognition_template = models.CharField(max_length=120, blank=True)
    whatsapp_family_invite_template = models.CharField(max_length=120, blank=True)
    whatsapp_family_join_request_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_intro_template = models.CharField(max_length=120, blank=True)
    whatsapp_service_completed_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_replacement_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_party_join_template = models.CharField(
        max_length=120, blank=True)
    # Config-gated generic templates: blank until Meta approves
    # (blank = inbox+push only for that kind).
    whatsapp_signup_update_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_organizer_alert_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_account_update_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_family_join_decision_template = models.CharField(
        max_length=120, blank=True)
    whatsapp_signup_pics_needed_template = models.CharField(
        max_length=120, blank=True)
    # WhatsApp opt-in strictness for this program (supervisor-editable
    # in channel settings; see communications/optin.py).
    whatsapp_opt_in_strictness = models.CharField(
        max_length=30, choices=OptInStrictness.choices,
        default=OptInStrictness.ATTESTATION_ALLOWED)
    # Staged trial sending for uploaded lists: first welcome batch
    # size, then pause for supervisor review. After each chunk the
    # observation window (default 24h; 0 disables it) must elapse
    # before Continue unlocks, unless a supervisor explicitly
    # acknowledges an early override with a reason (audit-logged).
    # Per chunk (never diluted cumulatively), a clean-up warning
    # fires on any block/report, >=2 program opt-outs/STOPs, or
    # >=3 invalid numbers by default, and continuing past it needs
    # explicit confirmation. The legacy percent trigger is kept as
    # an additional per-chunk trigger (rate strictly above it).
    # A count threshold of 0 disables that count trigger.
    whatsapp_trial_batch_size = models.PositiveIntegerField(default=10)
    whatsapp_trial_opt_out_threshold_percent = models.PositiveIntegerField(
        default=25)
    whatsapp_trial_observation_hours = models.PositiveIntegerField(
        default=24)
    whatsapp_trial_block_report_threshold_count = \
        models.PositiveIntegerField(default=1)
    whatsapp_trial_opt_out_threshold_count = \
        models.PositiveIntegerField(default=2)
    whatsapp_trial_invalid_threshold_count = \
        models.PositiveIntegerField(default=3)

    # Facebook Page / Instagram account for recognition posting.
    facebook_enabled = models.BooleanField(default=False)
    facebook_page_id = models.CharField(max_length=80, blank=True)
    facebook_handle = models.CharField(max_length=120, blank=True)
    instagram_enabled = models.BooleanField(default=False)
    instagram_business_account_id = models.CharField(max_length=80, blank=True)
    instagram_handle = models.CharField(max_length=120, blank=True)
    # Triple safety, per program: channel enabled + live mode +
    # credentials. Default dry-run: enabling a channel never posts live
    # until the supervisor deliberately flips this too.
    posting_mode = models.CharField(max_length=20, choices=PostingMode.choices,
                                    default=PostingMode.DRY_RUN)

    # Encrypted secrets (ciphertext only; never serialize these).
    whatsapp_access_token_enc = models.TextField(blank=True)
    whatsapp_app_secret_enc = models.TextField(blank=True)
    whatsapp_webhook_verify_token_enc = models.TextField(blank=True)
    facebook_page_access_token_enc = models.TextField(blank=True)
    instagram_access_token_enc = models.TextField(blank=True)

    # Audit: who last changed channel config, and when (updated_at).
    last_updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="channel_config_updates")

    class Meta:
        ordering = ["program__name"]

    def set_secret(self, field, plaintext):
        if field not in SECRET_FIELDS:
            raise ValueError(f"Unknown secret field: {field}")
        setattr(self, f"{field}_enc", encrypt_secret(plaintext or ""))

    def get_secret(self, field):
        if field not in SECRET_FIELDS:
            raise ValueError(f"Unknown secret field: {field}")
        return decrypt_secret(getattr(self, f"{field}_enc", ""))

    def secret_configured(self, field):
        return bool(getattr(self, f"{field}_enc", ""))

    def __str__(self):
        return f"Channels for {self.program.name}"


class ChannelConfigAuditLog(TimeStampedUUIDModel):
    """Append-only record of channel-config changes (field names only,
    never secret values)."""

    program = models.ForeignKey(Program, on_delete=models.CASCADE,
                                related_name="channel_config_audit")
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                   blank=True, on_delete=models.SET_NULL,
                                   related_name="channel_config_changes")
    changed_fields = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.program.name} channels changed: {self.changed_fields}"


class DuplicatePhoneReview(TimeStampedUUIDModel):
    """Merge-review queue for duplicate-phone volunteer uploads.

    A CSV row whose phone already belongs to a volunteer in this
    program, or to another family, is never silently skipped, merged,
    or duplicated: it lands here for a supervisor to resolve
    (merge into the existing family / create a separate family /
    discard), with the resolution audit-logged on the row. Merging
    preserves the existing family's memberships and history; nothing
    is ever deleted by a merge.
    """

    class Reason(models.TextChoices):
        ALREADY_IN_PROGRAM = "already_in_program", "Phone already a volunteer in this program"
        OTHER_FAMILY = "other_family", "Phone belongs to another family"
        DUPLICATE_IN_FILE = "duplicate_in_file", "Duplicate phone earlier in this file"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"
        DISCARDED = "discarded", "Discarded"

    class Resolution(models.TextChoices):
        MERGE_INTO_EXISTING = "merge_into_existing", "Merge into existing family"
        CREATE_SEPARATE = "create_separate", "Create a separate family"
        DISCARD = "discard", "Discard the uploaded row"

    program = models.ForeignKey(Program, on_delete=models.CASCADE,
                                related_name="duplicate_phone_reviews")
    phone = models.CharField(max_length=20, db_index=True)
    reason = models.CharField(max_length=30, choices=Reason.choices)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OPEN, db_index=True)
    # The uploaded row, as supplied (name/shelter/basis/...).
    incoming_name = models.CharField(max_length=120, blank=True)
    incoming_family_name = models.CharField(max_length=160, blank=True)
    incoming_shelter = models.ForeignKey(
        "shelters.Shelter", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="duplicate_phone_reviews")
    opt_in_basis = models.TextField(blank=True)
    row_data = models.JSONField(default=dict, blank=True)
    # The family/member that already owns this phone (null only if it
    # was deleted after queueing).
    existing_family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="duplicate_phone_reviews")
    existing_member = models.ForeignKey(
        "families.FamilyMember", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="duplicate_phone_reviews")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="duplicate_phone_uploads")
    resolution_action = models.CharField(
        max_length=30, choices=Resolution.choices, blank=True)
    resolved_family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="duplicate_phone_resolutions",
        help_text="Family the row was merged into / created as.")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="duplicate_phone_resolutions_by")
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["program", "status", "-created_at"])]
        constraints = [models.UniqueConstraint(
            fields=["program", "phone", "incoming_name"],
            condition=models.Q(status="open"),
            name="uniq_open_duplicate_review")]

    def __str__(self):
        return f"Duplicate phone {self.phone} in {self.program.name} ({self.status})"


class MetaConnectSession(TimeStampedUUIDModel):
    """One one-tap Meta connect attempt (WhatsApp Embedded Signup or
    Facebook Login for Business) by a Program Supervisor.

    Lifecycle: pending_auth (waiting for the OAuth code) ->
    assets_pending (code exchanged, connectable assets fetched, waiting
    for the supervisor to pick one) -> completed (selection persisted
    into ProgramChannelConfig) | failed | expired.

    Fetched assets include access tokens, so they are stored only as
    Fernet-encrypted JSON in assets_enc (same key as channel secrets,
    see secrets.py) and wiped on completion/expiry. Tokens are never
    returned by the API: asset payloads are rebuilt field by field
    without them (see meta_connect.session_payload).
    """

    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"
        FACEBOOK = "facebook", "Facebook"

    class Status(models.TextChoices):
        PENDING_AUTH = "pending_auth", "Waiting for authorization"
        ASSETS_PENDING = "assets_pending", "Waiting for asset selection"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"

    program = models.ForeignKey(Program, on_delete=models.CASCADE,
                                related_name="meta_connect_sessions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE,
                             related_name="meta_connect_sessions")
    channel = models.CharField(max_length=20, choices=Channel.choices)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.PENDING_AUTH, db_index=True)
    # Random nonce bound into the signed OAuth state; the callback must
    # present a state whose nonce matches this row, so a state minted
    # for one session cannot be replayed against another.
    state_nonce = models.CharField(max_length=128, unique=True)
    # Encrypted JSON: fetched assets incl. tokens. Never serialize.
    assets_enc = models.TextField(blank=True)
    # Stable machine-readable failure code (never a Graph error body,
    # which can echo request details).
    error_code = models.CharField(max_length=80, blank=True)
    expires_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["program", "status", "-created_at"])]

    def set_assets(self, assets):
        self.assets_enc = encrypt_secret(json.dumps(assets)) if assets else ""

    def get_assets(self):
        raw = decrypt_secret(self.assets_enc)
        if not raw:
            return {}
        try:
            assets = json.loads(raw)
        except ValueError:
            return {}
        return assets if isinstance(assets, dict) else {}

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    def __str__(self):
        return (f"Meta connect ({self.channel}, {self.status}) "
                f"for {self.program.name}")


class ProgramAccessAuditLog(TimeStampedUUIDModel):
    """Append-only audit for organizer-access and blocked-number
    changes made from Organizer profile > Program settings, the
    only in-app place either list can change."""

    class Action(models.TextChoices):
        ORGANIZER_ADDED = "organizer_added", "Organizer added"
        ORGANIZER_REMOVED = "organizer_removed", "Organizer removed"
        NUMBER_BLOCKED = "number_blocked", "Number blocked"
        NUMBER_UNBLOCKED = "number_unblocked", "Number unblocked"
        BETA_ADDED = "beta_added", "Beta invite added"
        BETA_REMOVED = "beta_removed", "Beta invite removed"

    program = models.ForeignKey(
        Program, on_delete=models.CASCADE, related_name="access_audit")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="program_access_changes")
    action = models.CharField(max_length=30, choices=Action.choices)
    phone = models.CharField(max_length=20)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(
            fields=["program", "-created_at"],
            name="prog_access_audit_idx")]

    def __str__(self):
        return f"{self.program.name}: {self.action} {self.phone}"
