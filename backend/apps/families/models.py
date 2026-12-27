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
    preferred_shelter = models.ForeignKey("shelters.Shelter", null=True, blank=True,
                                          on_delete=models.SET_NULL, related_name="preferred_by")
    target_services_per_year = models.PositiveSmallIntegerField(default=3)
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
        super().save(*args, **kwargs)

    @property
    def profile_complete(self) -> bool:
        return bool(self.name and (self.phone or self.is_minor))

    def __str__(self):
        return f"{self.name} ({self.family.name})"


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