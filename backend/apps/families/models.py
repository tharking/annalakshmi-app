from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class Family(TimeStampedUUIDModel):
    """The scheduling unit. A family serves together, 2-3 times a year."""

    name = models.CharField(max_length=160, help_text="e.g. 'The Sharma Family' (demo names "
                                                      "are clearly labelled in seed data).")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="created_families")
    home_address = models.CharField(max_length=255, blank=True,
                                    help_text="Private: coordinator + same-shift helpers only.")
    # Coarse home ZIP only (Phase 5): closest-shelter matching when
    # no shelters picked. Never geocode home_address, never expose
    # ZIP to other volunteers.
    home_zip = models.CharField(max_length=5, blank=True)
    # Retired main-shelter storage: families map to nearby shelters
    # via ShelterVolunteer rows instead. Kept (always null, cleared
    # by the nearby backfill migration) for one release; drop in a
    # follow-up migration. Nothing reads or writes it any more.
    preferred_shelter = models.ForeignKey("shelters.Shelter", null=True, blank=True,
                                          on_delete=models.SET_NULL, related_name="preferred_by")
    target_services_per_year = models.PositiveSmallIntegerField(default=3)
    # Test/demo family (#245): hidden from real volunteers unless
    # their Profile debug toggle is on. Set automatically when the
    # family's only phones are fictional 555-01XX numbers (see
    # FamilyMember.save), by seed_demo, or by an organizer flip;
    # cleared when a real phone is added. Never guessed from names,
    # and listed test numbers (e.g. +1 555-555-5555) do not count:
    # a real family can be on the organizer test list.
    is_demo = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    notes = models.TextField(blank=True)
    # Payment handles for supply contributions (Phase 3). Private:
    # shown only to the Signup team + organizers (serializer-gated),
    # never in share cards, WhatsApp, or public payloads.
    zelle_handle = models.CharField(max_length=160, blank=True)
    venmo_handle = models.CharField(max_length=160, blank=True)
    paypal_handle = models.CharField(max_length=160, blank=True)
    payment_display_name = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "families"

    def __str__(self):
        return self.name


class FamilyMember(TimeStampedUUIDModel):
    class Relationship(models.TextChoices):
        SELF = "self", "Self"
        SPOUSE = "spouse", "Spouse / partner"
        CHILD = "child", "Child"
        PARENT = "parent", "Parent"
        SIBLING = "sibling", "Sibling"
        OTHER = "other", "Other"

    family = models.ForeignKey(Family, on_delete=models.CASCADE, related_name="members")
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="family_member")
    name = models.CharField(max_length=120)
    relationship = models.CharField(max_length=20, choices=Relationship.choices,
                                    default=Relationship.SELF)
    phone = models.CharField(max_length=20, blank=True, db_index=True)
    phone_verified = models.BooleanField(default=False)
    # date_of_birth / facebook / instagram columns are deprecated
    # (DOB removed Dec 25, 2026; FB/IG Dec 21): no longer collected,
    # exposed, or read. Kept one release to avoid a data-loss
    # migration; dropped in a follow-up. Minor status is the
    # explicit is_minor_override flag only (migration backfilled it
    # from stored DOB before this change).
    date_of_birth = models.DateField(null=True, blank=True)
    date_of_birth_verified = models.BooleanField(default=False)
    facebook_id = models.CharField(max_length=120, blank=True)
    facebook_id_verified = models.BooleanField(default=False)
    instagram_id = models.CharField(max_length=120, blank=True)
    instagram_id_verified = models.BooleanField(default=False)
    # Where the profile details came from: self | family |
    # supervisor_csv | supervisor_create | claim | "" (unknown/legacy).
    profile_details_source = models.CharField(max_length=40, blank=True)
    whatsapp_id = models.CharField(max_length=120, blank=True)
    is_primary = models.BooleanField(default=False)
    is_minor_override = models.BooleanField(
        null=True, blank=True,
        help_text="True for a child under 18 (kept private).")

    class Meta:
        ordering = ["-is_primary", "name"]
        constraints = [
            # One number belongs to exactly one family (Dec 21, 2026).
            models.UniqueConstraint(fields=["phone"],
                                    condition=models.Q(phone__gt=""),
                                    name="uniq_member_phone_one_family"),
        ]

    @property
    def is_minor(self) -> bool:
        return bool(self.is_minor_override)

    def save(self, *args, **kwargs):
        if self.phone:
            from apps.core.utils import normalize_phone
            self.phone = normalize_phone(self.phone)
        # Test-family flag follows the phone roster (#245): a newly
        # added/changed phone decides. Only fictional phones -> the
        # family is a test family (is_demo=True), however it was
        # created (fictional login, onboarding, organizer add, CSV).
        # A real phone added to a flagged family clears the flag: it
        # became real. Name-only edits never touch the flag, so an
        # organizer flip (e.g. flagging a listed-number family)
        # sticks until the roster changes.
        update_fields = kwargs.get("update_fields")
        phone_written = update_fields is None or "phone" in update_fields
        old_phone = None
        if self.pk and phone_written:
            old_phone = (FamilyMember.objects.filter(pk=self.pk)
                         .values_list("phone", flat=True).first())
        super().save(*args, **kwargs)
        if not phone_written or not self.phone \
                or self.phone == (old_phone or ""):
            return
        from apps.core.utils import is_fictional_phone

        family = Family.objects.filter(pk=self.family_id).first()
        if family is None:
            return
        if is_fictional_phone(self.phone):
            others = (FamilyMember.objects.filter(family_id=self.family_id)
                      .exclude(pk=self.pk).exclude(phone="")
                      .values_list("phone", flat=True))
            if not family.is_demo and all(
                    is_fictional_phone(p) for p in others):
                family.is_demo = True
                family.save(update_fields=["is_demo", "updated_at"])
                TestFamilyFlagAudit.objects.create(
                    family=family, is_demo=True,
                    source=TestFamilyFlagAudit.Source.AUTO_FICTIONAL)
        elif family.is_demo:
            family.is_demo = False
            family.save(update_fields=["is_demo", "updated_at"])
            TestFamilyFlagAudit.objects.create(
                family=family, is_demo=False,
                source=TestFamilyFlagAudit.Source.REAL_PHONE_ADDED)

    @property
    def profile_complete(self) -> bool:
        return bool(self.name and (self.phone or self.is_minor))

    def __str__(self):
        return f"{self.name} ({self.family.name})"


class TestFamilyFlagAudit(TimeStampedUUIDModel):
    """Append-only record of Family.is_demo changes (#245): who
    flipped it (organizer) or what rule did (auto). No phone stored:
    the family row is the subject, phones stay where they belong."""

    class Source(models.TextChoices):
        ORGANIZER_FLIP = "organizer_flip", "Organizer flip"
        AUTO_FICTIONAL = "auto_fictional", "Only fictional phones"
        REAL_PHONE_ADDED = "real_phone_added", "Real phone added"
        BACKFILL = "backfill", "Backfill migration"

    family = models.ForeignKey(
        Family, on_delete=models.CASCADE,
        related_name="test_flag_audit")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="test_flag_changes")
    is_demo = models.BooleanField()
    source = models.CharField(max_length=30, choices=Source.choices)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.family.name}: is_demo={self.is_demo} ({self.source})"


class Consent(TimeStampedUUIDModel):
    """Privacy opt-outs (Kamal, Dec 25, 2026). Both default OFF:
    phone is visible to the Signup team and organizers, and tagging
    in thank-you posts is allowed, unless the member turns the
    matching opt-out ON (granted=True means opted out)."""

    class Kind(models.TextChoices):
        HIDE_PHONE = "hide_phone", "Hide my number from other volunteers in my Signups"
        NO_TAGGING = "no_tagging", "Do not tag me in thank-you posts"
        # Telemetry Phase A: granted=True means diagnostics OFF.
        # Server drops client errors/events for this member's family.
        DIAGNOSTICS_OFF = "diagnostics_off", "Do not send app diagnostics"
        # 3-ring privacy (Kamal, Dec 31 2026): granted=True means
        # initials/character only, no uploaded picture shown to
        # signed-in volunteers (Ring 1 default shows it).
        HIDE_PROFILE_PICTURE = ("hide_profile_picture",
                                "Show initials instead of my profile picture")

    member = models.ForeignKey(FamilyMember, on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField(max_length=30, choices=Kind.choices)
    granted = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["member", "kind"],
                                               name="uniq_consent_per_member_kind")]

    def __str__(self):
        return f"{self.member.name}: {self.kind}={'yes' if self.granted else 'no'}"


class FamilyJoinRequest(TimeStampedUUIDModel):
    """A signed-up user asks to join an existing family.

    The requester searches by family/member name (never by phone;
    search results carry no phone, address, or minor names) and
    sends a request. Any existing adult member of the target family
    approves or declines, in the app or by WhatsApp quick-reply.
    Approval merges the requester's own (one-adult) family record
    and history into the target family via merge_families, so the
    number ends up in exactly one family with history together.
    Decline/withdraw change nothing. See join_requests.py.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"
        EXPIRED = "expired", "Expired"

    # Kamal, Dec 27 2026: an unanswered join request expires after
    # 14 days (lazy expiry on read/decide; no cron needed).
    EXPIRY_DAYS = 14

    class DecidedVia(models.TextChoices):
        APP = "app", "In the app"
        WHATSAPP = "whatsapp", "WhatsApp"

    requester_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="family_join_requests")
    # The requester's family at request time. SET_NULL because an
    # approved merge deletes it (history moves to the target); the
    # name snapshot below keeps the record readable afterwards.
    requester_family = models.ForeignKey(
        Family, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="outgoing_join_requests")
    target_family = models.ForeignKey(
        Family, on_delete=models.CASCADE, related_name="join_requests")
    # Snapshots for display/audit; never a phone number.
    requester_name = models.CharField(max_length=120, blank=True)
    requester_family_name = models.CharField(max_length=160, blank=True)
    # Approver marked the requester as under 18 on approval
    # (Kamal, Dec 27 2026): member record becomes minor, phone
    # cleared, never messaged/shown publicly.
    marked_minor = models.BooleanField(default=False)
    # How the requester is related to the family (spouse/parent/...),
    # applied to their member record on approval when given.
    relationship = models.CharField(
        max_length=20, blank=True, choices=FamilyMember.Relationship.choices)
    message = models.CharField(max_length=300, blank=True)
    # Snapshot at request time, shown to the approver ("2 adults and
    # 1 child would join"); minor names are never shown.
    adults_joining = models.PositiveSmallIntegerField(default=1)
    children_joining = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING,
        db_index=True)
    decided_by_member = models.ForeignKey(
        FamilyMember, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="family_join_decisions")
    decided_via = models.CharField(
        max_length=20, blank=True, choices=DecidedVia.choices)
    decided_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # One open request per person: withdraw before asking
            # another family, so families are never spammed in
            # parallel and approval can never race itself.
            models.UniqueConstraint(
                fields=["requester_user"],
                condition=models.Q(status="pending"),
                name="uniq_pending_family_join_per_user"),
        ]
        indexes = [
            models.Index(fields=["target_family", "status"],
                         name="family_join_target_status_idx"),
        ]

    def __str__(self):
        return (f"{self.requester_name or self.requester_user_id} -> "
                f"{self.target_family.name} ({self.status})")


class VolunteerHours(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    member = models.ForeignKey(FamilyMember, on_delete=models.CASCADE,
                               related_name="volunteer_hours")
    date = models.DateField()
    hours = models.DecimalField(
        max_digits=3, decimal_places=1,
        validators=[MinValueValidator(0.5), MaxValueValidator(24)])
    description = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=Status.choices,
                              default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    # Set when the hours come from a completed Signup.
    shift = models.ForeignKey(
        "shifts.Shift", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")
    # Set for imported verified service before app Signups (#211).
    service_record = models.ForeignKey(
        "shifts.ServiceRecord", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["member", "shift"],
                condition=models.Q(shift__isnull=False),
                name="uniq_volunteer_hours_per_member_signup"),
            models.UniqueConstraint(
                fields=["member", "service_record"],
                condition=models.Q(service_record__isnull=False),
                name="uniq_volunteer_hours_per_member_imported")]


class FamilyInvite(TimeStampedUUIDModel):
    """Single-use 1-year invite link (Kamal, Dec 27 2026).

    Two flavours, one token shape (hash only, raw shown once):
    - family invite: an adult member invites someone into THEIR
      family; redeeming adds the person directly, no approval.
    - organizer invite: family is null, program is set; an organizer
      adding a volunteer by link. Redeeming joins that program;
      family setup then runs as normal onboarding.
    invited_phone_hash, when set, binds the link to that number:
    only a login with that number redeems it. A different number
    (forwarded invite) ignores the invite entirely and onboards
    as a fresh download. Only the hash is stored, never the number.
    """

    EXPIRY_DAYS = 365

    family = models.ForeignKey(
        Family, null=True, blank=True, on_delete=models.CASCADE,
        related_name="invites")
    program = models.ForeignKey(
        "programs.Program", null=True, blank=True,
        on_delete=models.CASCADE, related_name="onboarding_invites")
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    invited_name = models.CharField(max_length=120, blank=True)
    # Legacy plain number: cleared by migration 0012, no longer
    # written. Kept one release; invited_phone_hash is the binding.
    invited_phone = models.CharField(max_length=20, blank=True)
    invited_phone_hash = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="family_invites_created")
    expires_at = models.DateTimeField(db_index=True)
    redeemed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="family_invites_redeemed")
    redeemed_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["family", "expires_at"],
                         name="family_invite_family_exp_idx"),
            # Server-side number matching after OTP: find live
            # invites bound to the signed-in number's hash.
            models.Index(fields=["invited_phone_hash", "expires_at"],
                         name="family_invite_phone_hash_idx"),
        ]

    @property
    def status(self):
        from django.utils import timezone

        if self.revoked_at is not None:
            return "revoked"
        if self.redeemed_at is not None:
            return "redeemed"
        if timezone.now() >= self.expires_at:
            return "expired"
        return "active"

    @property
    def is_active(self):
        return self.status == "active"

    def save(self, *args, **kwargs):
        if self.invited_phone and not self.invited_phone_hash:
            from apps.core.utils import phone_hash
            self.invited_phone_hash = phone_hash(self.invited_phone)
            self.invited_phone = ""
        super().save(*args, **kwargs)

    def __str__(self):
        target = self.family.name if self.family_id else (
            self.program.name if self.program_id else "invite")
        return f"Invite to {target} ({self.status})"


class OnboardingState(TimeStampedUUIDModel):
    """Server-side onboarding progress for one login (Dec 27 2026).

    Persisted so incomplete onboarding reprompts on every launch and
    skipped steps resume from the Home alert / Profile, on any
    device. Step completion is explicit here; the service layer
    (onboarding.py) also derives completion for pre-existing
    families (claimed record, named multi-member family) so long-time
    volunteers are never pushed back into the wizard.

    Link context (program / family invite / Signup invite) is stored
    as row references, never raw tokens, and is only acted on at the
    post-auth confirmation step.
    """

    class Source(models.TextChoices):
        APP = "app", "Downloaded the app"
        PROGRAM_LINK = "program_link", "Program signup link"
        ORGANIZER_INVITE = "organizer_invite", "Organizer invite"
        FAMILY_INVITE = "family_invite", "Family invite"
        SIGNUP_INVITE = "signup_invite", "Signup host invite"
        SOCIAL_LINK = "social_link", "Facebook/Instagram/WhatsApp link"

    class FamilyMode(models.TextChoices):
        NONE = "", "Not set up yet"
        CREATED = "created", "Created a new family group"
        SKIPPED_DEFAULT = "skipped_default", "Skipped; one-member family"
        JOIN_PENDING = "join_pending", "Waiting for family approval"
        JOINED_EXISTING = "joined_existing", "Joined an existing family"
        FAMILY_INVITE = "family_invite", "Added by family invite"
        EXISTING_NUMBER = "existing_number", "Number already in a family"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="onboarding_state")
    first_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80, blank=True)
    name_completed_at = models.DateTimeField(null=True, blank=True)
    program_completed_at = models.DateTimeField(null=True, blank=True)
    program_skipped_at = models.DateTimeField(null=True, blank=True)
    family_completed_at = models.DateTimeField(null=True, blank=True)
    family_skipped_at = models.DateTimeField(null=True, blank=True)
    family_mode = models.CharField(
        max_length=30, blank=True, choices=FamilyMode.choices)
    completed_at = models.DateTimeField(null=True, blank=True)
    # Link context awaiting post-auth confirmation.
    source = models.CharField(
        max_length=30, blank=True, choices=Source.choices)
    context_program = models.ForeignKey(
        "programs.Program", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="onboarding_contexts")
    context_family = models.ForeignKey(
        Family, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="onboarding_contexts")
    context_family_invite = models.ForeignKey(
        FamilyInvite, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="onboarding_contexts")
    context_signup_invite = models.ForeignKey(
        "shifts.SignupInviteLink", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="onboarding_contexts")
    context_role = models.CharField(max_length=30, blank=True)
    # How the context arrived: "link" (token carried by a deep
    # link) or "number" (server matched a live invite bound to
    # the signed-in number's hash after OTP; no paste, no token
    # needed on the device).
    context_matched_by = models.CharField(max_length=10, blank=True)
    context_set_at = models.DateTimeField(null=True, blank=True)
    context_confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Onboarding for {self.user_id} ({self.family_mode or 'new'})"


class VolunteerHoursChange(TimeStampedUUIDModel):
    """Audit trail: who changed which hours, and why."""
    entry = models.ForeignKey(VolunteerHours, on_delete=models.CASCADE,
                              related_name="changes")
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")
    old_hours = models.DecimalField(max_digits=3, decimal_places=1)
    new_hours = models.DecimalField(max_digits=3, decimal_places=1)
    old_status = models.CharField(max_length=10)
    new_status = models.CharField(max_length=10)
    reason = models.CharField(max_length=200, blank=True)
