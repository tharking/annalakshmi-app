import uuid
from pathlib import Path

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedUUIDModel


def profile_picture_upload_to(instance, filename):
    """Unguessable media name (see shifts photo_upload_to)."""
    ext = Path(filename or "").suffix.lower()[:10]
    return f"profile-pictures/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"



class UserManager(BaseUserManager):
    def create_user(self, phone, name="", **extra):
        if not phone:
            raise ValueError("phone is required")
        user = self.model(phone=phone, name=name, **extra)
        user.set_unusable_password()  # volunteers never have passwords; OTP only
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, name="Admin", **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        user = self.create_user(phone, name=name, **extra)
        # Admins may set a password later via createsuperuser flow / shell for
        # Django admin; volunteer OTP logins never use it.
        return user


class User(AbstractBaseUser, PermissionsMixin, TimeStampedUUIDModel):
    """Phone-number identity. Sign-in is mobile + WhatsApp OTP only."""

    phone = models.CharField(max_length=20, unique=True, db_index=True)
    name = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    # Optional, Profile-page only (Dec 24, 2026): never asked at
    # signup, never shown in volunteer lists or thank-you posts.
    # Adults only; minors have no login and no profile picture.
    profile_picture = models.ImageField(
        upload_to=profile_picture_upload_to, null=True, blank=True)
    # Profile > Debug options (#245): show test families and their
    # Signups. Null = auto (ON for a test-account/fictional-phone
    # login, OFF for a real number, organizers included); explicit
    # true/false overrides. See apps/core/test_families.py.
    show_test_families = models.BooleanField(null=True, blank=True)
    last_login = models.DateTimeField(null=True, blank=True)

    objects = UserManager()
    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["phone"]

    def __str__(self):
        return self.name or self.phone


class OTPChallenge(TimeStampedUUIDModel):
    """One OTP attempt series for a phone. Codes are stored hashed only."""

    phone = models.CharField(max_length=20, db_index=True)
    code_hash = models.CharField(max_length=255)
    expires_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    consumed_at = models.DateTimeField(null=True, blank=True)
    # login | member_verify | phone_change (phone = the NEW number,
    # user = the signed-in account asking to switch to it)
    purpose = models.CharField(max_length=30, default="login")
    user = models.ForeignKey("accounts.User", null=True, blank=True,
                             on_delete=models.CASCADE,
                             related_name="otp_challenges")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["phone", "-created_at"])]

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self):
        return self.consumed_at is None and not self.is_expired and self.attempts < self.max_attempts

    def __str__(self):
        return f"OTP {self.phone} exp {self.expires_at:%Y-%m-%d %H:%M}"


class VolunteerClaimConflict(TimeStampedUUIDModel):
    """OTP signup could not safely claim a volunteer record (no merge).

    Raised when the signup phone matches volunteer record(s) already
    claimed by a different login, several unlinked records share the
    phone (ambiguous), or the signing-in user already belongs to a
    different family. The user proceeds as their own account WITHOUT
    that history; a supervisor of the involved program(s) (or a global
    admin) sees the conflict and resolves it manually. Nothing is
    ever silently merged.
    """

    class Kind(models.TextChoices):
        ALREADY_CLAIMED = "already_claimed", "Record claimed by another login"
        AMBIGUOUS_MULTIPLE = "ambiguous_multiple", "Several records share the phone"
        ALREADY_HAS_FAMILY = "already_has_family", "User already in another family"
        MINOR_RECORD = "minor_record", "Record belongs to a child under 18"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"

    phone = models.CharField(max_length=20, db_index=True)
    # The account that signed up / signed in and could not claim.
    user = models.ForeignKey("accounts.User", null=True, blank=True,
                             on_delete=models.SET_NULL,
                             related_name="claim_conflicts")
    kind = models.CharField(max_length=30, choices=Kind.choices)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OPEN, db_index=True)
    # Volunteer records that matched the phone but were NOT linked.
    members = models.ManyToManyField("families.FamilyMember", blank=True,
                                     related_name="claim_conflicts")
    # Programs those families belong to: their supervisors see this.
    programs = models.ManyToManyField("programs.Program", blank=True,
                                      related_name="claim_conflicts")
    detail = models.TextField(blank=True)
    resolved_by = models.ForeignKey("accounts.User", null=True, blank=True,
                                    on_delete=models.SET_NULL,
                                    related_name="claim_conflicts_resolved")
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self):
        return f"Claim conflict {self.phone} ({self.kind}, {self.status})"


class PhoneChangeLog(TimeStampedUUIDModel):
    """Append-only audit of a verified phone-number change.

    The switch keeps the user, family, memberships, assignments and
    history; outstanding action links sent to the old number are
    revoked (count recorded here) and fresh ones are issued as needed.
    """

    user = models.ForeignKey("accounts.User", null=True, blank=True,
                             on_delete=models.SET_NULL,
                             related_name="phone_changes")
    old_phone = models.CharField(max_length=20)
    new_phone = models.CharField(max_length=20)
    family = models.ForeignKey("families.Family", null=True, blank=True,
                               on_delete=models.SET_NULL,
                               related_name="phone_changes")
    revoked_action_links = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Phone change {self.old_phone} -> {self.new_phone}"


class VolunteerClaimEvent(TimeStampedUUIDModel):
    """A phone-only volunteer record was claimed via OTP signup.

    OTP proves phone ownership, so the claim itself proceeds; this
    event makes it visible to the program supervisor(s) (who are also
    notified) so a sensitive record — service history, profile
    details — claimed under a mismatched name can be reviewed. A
    supervisor can flag the claim, or revoke the claim link pending
    review (unlinking the login; history stays with the family
    record, nothing is deleted). Normal claims need no action.
    """

    class Status(models.TextChoices):
        CLAIMED = "claimed", "Claimed"
        FLAGGED = "flagged", "Flagged for supervisor review"
        LINK_REVOKED = "link_revoked", "Claim link revoked pending review"
        CLEARED = "cleared", "Reviewed and cleared"

    member = models.ForeignKey("families.FamilyMember", null=True, blank=True,
                               on_delete=models.SET_NULL,
                               related_name="claim_events")
    family = models.ForeignKey("families.Family", null=True, blank=True,
                               on_delete=models.SET_NULL,
                               related_name="claim_events")
    user = models.ForeignKey("accounts.User", null=True, blank=True,
                             on_delete=models.SET_NULL,
                             related_name="claim_events")
    programs = models.ManyToManyField("programs.Program", blank=True,
                                      related_name="claim_events")
    phone = models.CharField(max_length=20, db_index=True)
    # Name given at signup (if any) vs the record's name.
    signup_name = models.CharField(max_length=120, blank=True)
    record_name = models.CharField(max_length=120, blank=True)
    name_mismatch = models.BooleanField(default=False)
    # The claimed record carries history/profile worth a second look.
    has_sensitive_history = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.CLAIMED, db_index=True)
    reviewed_by = models.ForeignKey("accounts.User", null=True, blank=True,
                                    on_delete=models.SET_NULL,
                                    related_name="claim_events_reviewed")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"])]

    @property
    def needs_review(self):
        return self.status == self.Status.FLAGGED or (
            self.name_mismatch and self.has_sensitive_history
            and self.status == self.Status.CLAIMED)

    def __str__(self):
        return f"Claim of {self.record_name or self.phone} ({self.status})"
