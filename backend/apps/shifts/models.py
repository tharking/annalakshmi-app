import uuid
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedUUIDModel


def photo_upload_to(instance, filename):
    """Unguessable media name: /media/ is served by URL, so the
    original camera filename (IMG_1234.jpg) must never be the key."""
    ext = Path(filename or "").suffix.lower()[:10]
    return f"photos/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"



class MenuItem(TimeStampedUUIDModel):
    class Category(models.TextChoices):
        MAIN = "main", "Main"
        SIDE = "side", "Side"
        BREAD = "bread", "Bread / rice"
        DESSERT = "dessert", "Dessert"
        DRINK = "drink", "Drink"
        RESTAURANT = "restaurant", "Restaurant order"
        CUSTOM = "custom", "Custom"

    # Null program = shared library item visible to every program.
    # Items added by organizers/volunteers belong to their program.
    program = models.ForeignKey(
        "programs.Program", on_delete=models.CASCADE, null=True, blank=True,
        related_name="menu_items")
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.MAIN)
    allergens = models.CharField(max_length=255, blank=True)
    is_vegetarian = models.BooleanField(default=True)
    # Recipe quantities are per batch; serves = meals per batch, so
    # batches for a Signup = ceil(meals_needed / serves).
    serves = models.PositiveIntegerField(default=50)
    ingredients = models.TextField(
        blank=True, help_text="One ingredient + quantity per line, per batch.")
    supplies = models.TextField(
        blank=True, help_text="Containers/supplies needed, one per line.")
    prep_steps = models.TextField(blank=True, help_text="Prep/cooking steps.")
    prep_time_minutes = models.PositiveIntegerField(null=True, blank=True)
    recipe_notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["program", "name"],
                condition=models.Q(program__isnull=False),
                name="uniq_menu_name_per_program"),
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(program__isnull=True),
                name="uniq_shared_menu_name"),
        ]

    def __str__(self):
        return self.name


class Shift(TimeStampedUUIDModel):
    """One Signup cook + delivery service for one shelter."""

    class Status(models.TextChoices):
        # Stored values keep open/offered/assigned for compatibility;
        # lifecycle_stage presents Unassigned/Confirmed/etc.
        OPEN = "open", "Needs a family"
        OFFERED = "offered", "Needs a family (family asked)"
        ASSIGNED = "assigned", "Confirmed"
        WAITING_FOR_PICS = "waiting_for_pics", "Waiting for pics"
        READY_FOR_POST = "ready_for_post", "Ready for post"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Stage(models.TextChoices):
        UNASSIGNED = "unassigned", "Needs a family"
        CONFIRMED = "confirmed", "Confirmed"
        WAITING_FOR_PICS = "waiting_for_pics", "Waiting for pics"
        READY_FOR_POST = "ready_for_post", "Ready for post"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class CancelReason(models.TextChoices):
        NO_HOST_FOUND = "no_host_found", "No host found"
        NO_DELIVERY_FOUND = "no_delivery_found", "No delivery found"
        SHELTER_CLOSED = "shelter_closed", "Shelter closed"

    shelter = models.ForeignKey("shelters.Shelter", on_delete=models.CASCADE,
                                related_name="shifts")
    date = models.DateField(db_index=True)
    start_time = models.TimeField(null=True, blank=True)
    meals_needed = models.PositiveIntegerField(default=50)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OPEN, db_index=True)
    # Auto-cancel (grace week): why/when a past unfilled Signup was
    # cancelled by the daily cron, or cancelled with its whole
    # shelter (close_shelter). Blank for every other cancel.
    cancel_reason = models.CharField(
        max_length=30, choices=CancelReason.choices, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Who closed this Signup (Kamal, Dec 30 2026): completion to
    # Ready for post by host / organizer / app (day-8 auto-complete),
    # and cancellation by app / organizer / host. Blank = legacy row
    # closed before sources were stored; never guess a human.
    completion_source = models.CharField(
        max_length=20, blank=True,
        choices=[("host", "Completed by host"),
                 ("organizer", "Completed by organizer"),
                 ("app", "Auto-completed by app")])
    completion_at = models.DateTimeField(null=True, blank=True)
    cancellation_source = models.CharField(
        max_length=20, blank=True,
        choices=[("app", "Auto-cancelled by app"),
                 ("organizer", "Cancelled by organizer"),
                 ("host", "Host withdrew")])
    # Host confirmation after the Signup (pics/details -> Ready).
    host_attendees = models.TextField(blank=True)
    host_meal = models.CharField(max_length=255, blank=True)
    host_meals_count = models.PositiveIntegerField(null=True, blank=True)
    host_submitted_at = models.DateTimeField(null=True, blank=True)
    host_submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sunday_host_submissions")
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sunday_posts_confirmed")
    # Thank-you post editor (organizer): the edited caption wins over
    # the auto caption everywhere (queue, post view, final record).
    # Blank = never edited, auto caption is generated on read. On
    # confirm-posted the effective caption is frozen here as the
    # record of what was posted (edited_by/at stay null when the
    # frozen text was the untouched auto caption).
    # thank_you_caption_auto_snapshot is the auto caption at edit
    # time; details_changed compares it with a fresh auto caption so
    # host-detail changes after an edit surface instead of silently
    # clobbering or going stale.
    thank_you_caption = models.TextField(blank=True)
    thank_you_caption_edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="thank_you_caption_edits")
    thank_you_caption_edited_at = models.DateTimeField(
        null=True, blank=True)
    thank_you_caption_auto_snapshot = models.TextField(blank=True)
    class MenuMode(models.TextChoices):
        UNSET = "unset", "Not decided yet"
        IN_APP = "in_app", "Menu and supplies in the app"
        OUTSIDE_APP = "outside_app", "Menu and supplies handled outside the app"

    # Host decides (Phase 3): no default menu is assigned until the
    # host picks in_app. outside_app hides menu/supplies in the app.
    menu_mode = models.CharField(
        max_length=20, choices=MenuMode.choices, default=MenuMode.UNSET,
        db_index=True)
    menu_items = models.ManyToManyField(MenuItem, blank=True, related_name="shifts")
    # Simplify (Kamal, Jan 1 2027): the menu is one free-text box
    # the host types, Ring 1 like menu names. Blank = host is
    # arranging outside the app (assumed, never nagged). The
    # MenuItem library/selections stay for history/imports; the
    # Signup flow no longer picks from the catalog.
    menu_text = models.TextField(blank=True, default="")
    # Supplies checklist checkoff, keyed by checklist line key.
    # Host/organizer ticks persist across devices; menu changes keep
    # ticks for lines that still exist.
    supply_checks = models.JSONField(default=dict, blank=True)
    supply_list = models.JSONField(default=list, blank=True)
    # Host plan (Kamal, Jan 1 2027): host owns cooking/pickup plan,
    # whether delivery/contributor roles are open, contributor cap,
    # and Signup-only payment handles vs the family default.
    # Pickup place/note + other cooking location are Ring 2 only
    # (serializer host_plan); toggles/cap/counts are Ring 1 facts.
    cooking_location_type = models.CharField(
        max_length=10, default="home",
        choices=[("home", "Host home"), ("other", "Other place")])
    cooking_location_text = models.CharField(max_length=255, blank=True)
    pickup_time = models.TimeField(null=True, blank=True)
    pickup_place = models.CharField(max_length=255, blank=True)
    pickup_note = models.TextField(blank=True)
    delivery_help_needed = models.BooleanField(default=True)
    delivery_open = models.BooleanField(default=True)
    contributors_open = models.BooleanField(default=True)
    contributor_cap = models.PositiveIntegerField(null=True, blank=True)
    payment_scope = models.CharField(
        max_length=20, default="family_default",
        choices=[("family_default", "Family default"),
                 ("signup_only", "This Signup only")])
    signup_zelle_handle = models.CharField(max_length=255, blank=True)
    signup_venmo_handle = models.CharField(max_length=255, blank=True)
    signup_paypal_handle = models.CharField(max_length=255, blank=True)
    signup_payment_display_name = models.CharField(
        max_length=255, blank=True)
    handed_over_at = models.DateTimeField(null=True, blank=True)
    handed_over_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="signup_handed_overs")
    notes = models.TextField(blank=True)
    # Nearby-shelter grouping: same-date shelters within 10 miles
    # share ONE primary Signup (the host-assigned shift). The primary
    # carries the lifecycle, menu, cooking party, delivery run, pics
    # and thank-you post; linked shifts point at it via primary_shift
    # and keep only their own shelter + meals_needed (per-shelter
    # meals/service records are preserved). primary_shift is null on
    # the primary itself (and on solo Signups). group_basis records
    # how a linked shift joined ("distance" = haversine on shelter
    # coordinates, "city_area" = coordinates missing so same
    # city/area was used, flagged so an organizer adds coordinates).
    primary_shift = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="linked_shifts")
    group_basis = models.CharField(
        max_length=20, blank=True,
        choices=[("distance", "Within 10 miles"),
                 ("city_area", "Same city/area (no coordinates)")])

    class Meta:
        ordering = ["date", "shelter__name"]
        constraints = [
            models.UniqueConstraint(fields=["shelter", "date"],
                                    name="uniq_shift_per_shelter_date"),
            models.CheckConstraint(
                condition=models.Q(primary_shift__isnull=True)
                | ~models.Q(primary_shift=models.F("id")),
                name="shift_primary_not_self"),
        ]
        indexes = [models.Index(fields=["date", "status"])]

    @property
    def is_linked(self):
        return bool(self.primary_shift_id) and \
            self.primary_shift_id != self.pk

    @property
    def is_primary(self):
        """Primary (or solo) Signup: the entity lists/actions use."""
        return not self.is_linked

    @property
    def primary_sunday(self):
        """The primary shift this Signup belongs to (itself if primary)."""
        if not self.is_linked:
            return self
        cached = self._state.fields_cache.get("primary_shift")
        if cached is not None:
            return cached
        return Shift.objects.select_related(
            "shelter", "shelter__program").get(pk=self.primary_shift_id)

    @property
    def lifecycle_stage(self):
        """Unassigned -> Confirmed -> Pics/details needed -> Ready
        for post -> Completed. Past Confirmed derive pics/details
        needed on read; imported past Signups are stored Completed."""
        from django.utils import timezone
        if self.is_linked:
            # Linked Signups derive their stage from the primary
            # (status is also propagated on every transition, so
            # DB filters agree; this guards direct primary edits).
            return self.primary_sunday.lifecycle_stage
        if self.status == self.Status.CANCELLED:
            return self.Stage.CANCELLED
        # Past stages cannot exist before the Signup arrives: a
        # future date stored as waiting/ready/completed still reads
        # as Confirmed (or Unassigned), so no upload-pics / ready /
        # post action can surface early.
        if self.date > timezone.localdate() and self.status in (
            self.Status.COMPLETED, self.Status.READY_FOR_POST,
            self.Status.WAITING_FOR_PICS,
        ) and not self.host_submitted_at and not DeliveryRun.objects.filter(
                shift=self, status__in=("delivered", "confirmed")).exists():
            return self.Stage.CONFIRMED
        if self.status == self.Status.COMPLETED:
            return self.Stage.COMPLETED
        if self.status == self.Status.READY_FOR_POST:
            return self.Stage.READY_FOR_POST
        if self.status == self.Status.WAITING_FOR_PICS:
            return self.Stage.WAITING_FOR_PICS
        if self.status == self.Status.ASSIGNED:
            if self.date < timezone.localdate():
                # Past with host xor delivery still open and no
                # recorded service is unfilled (grace week, then
                # auto-cancel), not waiting for pics.
                roles = [o.role for o in self.offers.all()
                         if o.status in ("accepted", "completed")]
                has_host = any(r in ("cook", "cook_delivery")
                               for r in roles)
                has_delivery = any(r in ("delivery", "cook_delivery")
                                   for r in roles)
                if (has_host != has_delivery
                        and not self.host_submitted_at
                        and not self.consented_photo_count
                        and not DeliveryRun.objects.filter(
                            shift=self, status__in=(
                                "delivered", "confirmed")).exists()
                        and not ServiceRecord.objects.filter(
                            shift=self).exists()):
                    return self.Stage.UNASSIGNED
                return self.Stage.WAITING_FOR_PICS
            return self.Stage.CONFIRMED
        return self.Stage.UNASSIGNED

    @property
    def consented_photo_count(self):
        """Photos shared with consent on the primary Signup.

        This is the count the waiting stage actually gates on
        (submit_host_details), unlike photo_count which counts
        every upload. Iterating .all() reuses a prefetched photos
        relation when the caller loaded one."""
        return sum(1 for photo in self.primary_sunday.photos.all()
                   if photo.consent_confirmed)

    @property
    def completion_label(self):
        """Who completed this Signup to Ready for post, with date
        for the app path so it never reads as a human action."""
        primary = self.primary_sunday
        source = primary.completion_source
        if not source:
            return None
        if source == "app":
            when = primary.completion_at
            return ("◷ Auto-completed by app"
                    + (f" · {when:%b} {when.day}" if when else ""))
        return ("Completed by host" if source == "host"
                else "Completed by organizer")

    @property
    def cancellation_label(self):
        primary = self.primary_sunday
        if primary.status != self.Status.CANCELLED:
            return None
        source = primary.cancellation_source or (
            "app" if primary.cancel_reason else "")
        if source == "app":
            when = primary.cancelled_at
            reason = ("No family signed up"
                      if primary.cancel_reason == "no_host_found"
                      else "No host/delivery found")
            return ("⊘ Auto-cancelled by app"
                    + (f" · {when:%b} {when.day}" if when else "")
                    + f" · {reason}")
        if source == "organizer":
            return "Cancelled by organizer"
        if source == "host":
            return "Host withdrew"
        return "Cancelled"

    @property
    def lifecycle_label(self):
        # #77: the waiting stage covers pics AND host details, so
        # name what is actually missing instead of blaming pics
        # after they are already shared.
        if self.lifecycle_stage == self.Stage.WAITING_FOR_PICS:
            return ("Details needed" if self.consented_photo_count
                    else "Pics needed")
        return self.Stage(self.lifecycle_stage).label

    def __str__(self):
        return f"{self.shelter.name} {self.date} ({self.lifecycle_label})"


class ShiftOffer(TimeStampedUUIDModel):
    """An offer of a shift to a family, and (once accepted) the assignment."""

    class Status(models.TextChoices):
        OFFERED = "offered", "Offered"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        EXPIRED = "expired", "Expired"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Role(models.TextChoices):
        COOK = "cook", "Host"
        CONTRIBUTOR = "contributor", "Contributor"
        DELIVERY = "delivery", "Delivery"
        COOK_DELIVERY = "cook_delivery", "Host + delivery"

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual signup"
        ORGANIZER = "organizer", "Organizer invite"
        AUTO = "auto", "Volunteer invitation"
        LINK = "link", "Invite link"
        HOST = "host", "Host invite"
        UNKNOWN = "unknown", "Unknown (before invite engine)"

    class TerminalReason(models.TextChoices):
        DECLINED = "declined", "Declined"
        SKIPPED = "skipped", "Skipped"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"
        ALTERNATE_TAKEN = "alternate_taken", "Alternate date taken"

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="offers")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="shift_offers")
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OFFERED, db_index=True)
    # Cook and delivery may be split across two families. Overlap
    # (cook_delivery vs cook/delivery) is enforced in services under a
    # row lock; the DB guarantees one accepted family per exact role.
    role = models.CharField(max_length=30, choices=Role.choices,
                            default=Role.COOK_DELIVERY)
    # Invite-engine record (Phase 1): who invited, how, when it
    # expires, reminders sent, why it ended, role actually taken.
    source = models.CharField(max_length=20, choices=Source.choices,
                              default=Source.UNKNOWN, db_index=True)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="shift_invites_sent")
    expires_at = models.DateTimeField(null=True, blank=True)
    reminders_sent = models.PositiveIntegerField(default=0)
    terminal_reason = models.CharField(
        max_length=30, choices=TerminalReason.choices, blank=True)
    accepted_role = models.CharField(
        max_length=30, choices=Role.choices, blank=True)
    offered_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    decline_reason = models.CharField(max_length=255, blank=True)
    reminder_1month_sent_at = models.DateTimeField(null=True, blank=True)
    reminder_1week_sent_at = models.DateTimeField(null=True, blank=True)
    replacement_requested_at = models.DateTimeField(null=True, blank=True)
    last_offer_reminder_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-offered_at"]
        constraints = [
            models.UniqueConstraint(fields=["shift", "family", "role"],
                                    condition=models.Q(status__in=["offered", "accepted"]),
                                    name="uniq_live_offer_per_shift_family_role"),
            # One accepted host / delivery per Signup; contributors
            # are many (cap 8 enforced in services under lock).
            models.UniqueConstraint(
                fields=["shift", "role"],
                condition=models.Q(status="accepted")
                & ~models.Q(role="contributor"),
                name="uniq_one_accepted_family_per_shift_role"),
        ]
        indexes = [models.Index(fields=["family", "status"])]

    def __str__(self):
        return f"{self.family.name} -> {self.shift} ({self.status})"


class SupplyClaim(TimeStampedUUIDModel):
    """A team family claims part (or all) of one supplies line.

    First-come order is created_at order. Partial quantities are
    allowed: several families may claim the same line, each with
    its own quantity_text (e.g. "2 kg", "half", "10 trays").
    Release frees the claim; brought marks it done.
    """

    class Status(models.TextChoices):
        CLAIMED = "claimed", "Claimed"
        BROUGHT = "brought", "Brought"
        RELEASED = "released", "Released"
        # Signup completed with the claim still open: closed as
        # host provided, claimant neither blamed nor credited.
        CLOSED_HOST_PROVIDED = "closed_host_provided", \
            "Closed — host provided"

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE,
                              related_name="supply_claims")
    line_key = models.CharField(max_length=500)
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="supply_claims")
    quantity_text = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.CLAIMED, db_index=True)
    released_at = models.DateTimeField(null=True, blank=True)
    brought_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["shift", "line_key", "family"],
                condition=models.Q(status__in=["claimed", "brought"]),
                name="uniq_live_supply_claim_per_family_line"),
        ]
        indexes = [models.Index(fields=["shift", "status"])]

    def __str__(self):
        return f"{self.family.name} {self.line_key} ({self.status})"


class WaitlistEntry(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting"
        OFFERED = "offered", "Offered a shift"
        PLACED = "placed", "Placed"
        EXPIRED = "expired", "Expired"
        WITHDRAWN = "withdrawn", "Withdrawn"

    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="waitlist_entries")
    # Program the family is waiting in (blank shelter = any shelter
    # in this program). Inherited from shelter when one is picked.
    program = models.ForeignKey("programs.Program", null=True, blank=True,
                                on_delete=models.CASCADE,
                                related_name="waitlist_entries")
    shelter = models.ForeignKey("shelters.Shelter", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="waitlist_entries",
                                help_text="Blank = any shelter.")
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.WAITING, db_index=True)
    preferred_from = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=40, default="app",
                              help_text="app | social_link | coordinator")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(
            fields=["family", "shelter"], condition=models.Q(status="waiting"),
            name="uniq_waiting_entry_per_family_shelter")]

    def __str__(self):
        return f"{self.family.name} waitlist {self.shelter or 'any'} ({self.status})"


class CookingParty(TimeStampedUUIDModel):
    """A host family cooks together; guests join (and that counts as service)."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        FULL = "full", "Full"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    host_family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                                    related_name="hosted_parties")
    # Inherited from the shift's shelter; stored directly so
    # shelter-less parties still scope to one program.
    program = models.ForeignKey("programs.Program", null=True, blank=True,
                                on_delete=models.SET_NULL,
                                related_name="cooking_parties")
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="parties")
    # Grouped Signups: the one party hangs off the primary shift;
    # its address is the single delivery pickup (host family's
    # place) and total_meals is primary + linked meals combined.
    total_meals = models.PositiveIntegerField(null=True, blank=True)
    title = models.CharField(max_length=200)
    date = models.DateField(db_index=True)
    start_time = models.TimeField(null=True, blank=True)
    # Address is private: host / joined team / coordinator only (serializer).
    address = models.CharField(max_length=255, blank=True)
    capacity_guests = models.PositiveIntegerField(default=8)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OPEN, db_index=True)
    menu_items = models.ManyToManyField(MenuItem, blank=True, related_name="parties")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["date"]

    def save(self, *args, **kwargs):
        if not self.program_id and self.shift_id:
            self.program_id = self.shift.shelter.program_id
        if not self.program_id:
            from apps.programs.models import ProgramMembership, get_default_program

            membership = self.host_family.program_memberships.filter(
                status=ProgramMembership.Status.ACTIVE).first()
            self.program = membership.program if membership \
                else get_default_program()
        super().save(*args, **kwargs)

    @property
    def accepted_guest_count(self) -> int:
        return sum(r.guest_count for r in self.join_requests.filter(status="accepted"))

    def __str__(self):
        return f"{self.title} {self.date}"


class JoinRequest(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending host approval"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled"

    party = models.ForeignKey(CookingParty, on_delete=models.CASCADE,
                              related_name="join_requests")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="party_join_requests")
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.PENDING, db_index=True)
    guest_count = models.PositiveIntegerField(default=1)
    message = models.TextField(blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(
            fields=["party", "family"], condition=models.Q(status__in=["pending", "accepted"]),
            name="uniq_live_join_request_per_party_family")]

    def __str__(self):
        return f"{self.family.name} join {self.party.title} ({self.status})"


class DeliveryRun(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        COOKING = "cooking", "Cooking"
        EN_ROUTE = "en_route", "En route"
        DELIVERED = "delivered", "Delivered"
        CONFIRMED = "confirmed", "Confirmed by shelter"
        CANCELLED = "cancelled", "Cancelled"

    shift = models.OneToOneField(Shift, on_delete=models.CASCADE, related_name="delivery_run")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="delivery_runs")
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.PLANNED, db_index=True)
    driver_name = models.CharField(max_length=120, blank=True)
    pickup_time = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    meals_delivered = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Delivery {self.shift} ({self.status})"


class ServiceRecord(TimeStampedUUIDModel):
    """Verified service. Awards and fair scheduling count these (rolling 12m)."""

    class Kind(models.TextChoices):
        COOK_DELIVERY = "cook_delivery", "Cook + delivery"
        COOKING_PARTY_JOIN = "cooking_party_join", "Joined a cooking party"
        COOKING_PARTY_HOST = "cooking_party_host", "Hosted a cooking party"
        IMPORTED = "imported", "Imported past meal"

    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="service_records")
    shelter = models.ForeignKey("shelters.Shelter", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="service_records")
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="service_records")
    party = models.ForeignKey(CookingParty, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="service_records")
    service_date = models.DateField(db_index=True)
    kind = models.CharField(max_length=30, choices=Kind.choices, default=Kind.COOK_DELIVERY)
    meals_served = models.PositiveIntegerField(default=0)
    verified = models.BooleanField(default=True, db_index=True)
    source = models.CharField(max_length=60, default="app")

    class Meta:
        ordering = ["-service_date"]
        constraints = [models.UniqueConstraint(
            fields=["family", "shelter", "service_date", "kind"],
            name="uniq_service_per_family_shelter_date_kind")]
        indexes = [models.Index(fields=["family", "-service_date"]),
                   models.Index(fields=["shelter", "-service_date"])]

    def __str__(self):
        return f"{self.family.name} {self.kind} {self.service_date}"


class Photo(TimeStampedUUIDModel):
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="photos")
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="photos")
    party = models.ForeignKey(CookingParty, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="photos")
    delivery_run = models.ForeignKey(DeliveryRun, null=True, blank=True,
                                     on_delete=models.SET_NULL,
                                     related_name="photos")
    image = models.ImageField(upload_to=photo_upload_to, null=True, blank=True)
    image_url = models.URLField(blank=True, help_text="Alternative to an uploaded file.")
    caption = models.CharField(max_length=255, blank=True)
    consent_confirmed = models.BooleanField(default=False,
                                            help_text="Everyone pictured consented to sharing.")
    # Thank-you post selection (one post per primary Signup, so the
    # selection lives on the photo). Default selected: a newly
    # uploaded consented pic joins the post (upload order, after any
    # organizer-ordered pics) until an organizer deselects it.
    # Deselecting is reversible and post-local: the pic stays on the
    # Signup/Feed/history. Effective selection also requires
    # consent_confirmed, rechecked on every read/save/post, so a
    # non-consented pic is never postable even if this flag is set.
    # post_sort_order is the organizer's post order (0 = cover);
    # null = not ordered yet (sorts after ordered pics by upload).
    selected_for_post = models.BooleanField(default=True)
    post_sort_order = models.PositiveIntegerField(null=True, blank=True)
    # Host thank-you preview flag (Kamal, Jan 1 2027): host asks
    # for a pic to be removed; organizer still decides selection.
    flagged_for_removal_at = models.DateTimeField(
        null=True, blank=True)
    flagged_for_removal_reason = models.CharField(
        max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.caption or f"Photo {self.id}"


class ShelterMenuSelection(TimeStampedUUIDModel):
    """A shelter's chosen menu from the global MenuItem library.

    The library stays global; each shelter coordinator selects/overrides
    items for their shelter (serves override, notes, ordering) without
    editing the shared item. Shift/party menus default to the shelter's
    active selection.
    """

    shelter = models.ForeignKey("shelters.Shelter", on_delete=models.CASCADE,
                                related_name="menu_selections")
    menu_item = models.ForeignKey(MenuItem, on_delete=models.CASCADE,
                                  related_name="shelter_selections")
    is_active = models.BooleanField(default=True, db_index=True)
    serves_override = models.PositiveIntegerField(null=True, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    notes = models.TextField(blank=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.SET_NULL,
                                 related_name="shelter_menu_selections")

    class Meta:
        ordering = ["shelter__name", "sort_order", "menu_item__name"]
        constraints = [models.UniqueConstraint(
            fields=["shelter", "menu_item"], name="uniq_menu_item_per_shelter")]

    def __str__(self):
        return f"{self.shelter.name}: {self.menu_item.name}"


class ShiftApplication(TimeStampedUUIDModel):
    """A volunteer family signs up for an open shift slot.

    Instant confirmation (issue #87, Kamal Dec 25 2026): signing
    up for an open slot confirms immediately and records an
    approved application; there is no approval queue. Legacy
    pending rows are closed/confirmed by the one-time
    cleanup_legacy_asks command. Blocked numbers are refused
    before any confirmation.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending coordinator approval"
        APPROVED = "approved", "Approved and assigned"
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn by family"

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE,
                              related_name="applications")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="shift_applications")
    role = models.CharField(max_length=30, choices=ShiftOffer.Role.choices,
                            default=ShiftOffer.Role.COOK_DELIVERY)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.PENDING, db_index=True)
    message = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                    blank=True, on_delete=models.SET_NULL,
                                    related_name="shift_application_reviews")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(
            fields=["shift", "family", "role"],
            condition=models.Q(status="pending"),
            name="uniq_pending_application_per_shift_family_role")]

    def __str__(self):
        return f"{self.family.name} applies {self.shift} ({self.status})"


class ReplacementRequest(TimeStampedUUIDModel):
    """An assigned family needs a replacement; another family claims.

    State machine: open -> claimed -> confirmed (assignment moves) or
    back to open (claim declined); open/claimed -> cancelled by the
    original family or coordinator. The original family stays assigned
    until confirmation, so a shift is never silently unstaffed.
    """

    class Status(models.TextChoices):
        OPEN = "open", "Open for claims"
        CLAIMED = "claimed", "Claimed, awaiting confirmation"
        CONFIRMED = "confirmed", "Confirmed, assignment moved"
        CANCELLED = "cancelled", "Cancelled"

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE,
                              related_name="replacement_requests")
    offer = models.ForeignKey(ShiftOffer, null=True, blank=True,
                              on_delete=models.SET_NULL,
                              related_name="replacement_requests")
    requested_by_family = models.ForeignKey(
        "families.Family", on_delete=models.CASCADE,
        related_name="replacement_requests_made")
    claimed_by_family = models.ForeignKey(
        "families.Family", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="replacement_claims")
    role = models.CharField(max_length=30, choices=ShiftOffer.Role.choices,
                            default=ShiftOffer.Role.COOK_DELIVERY)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OPEN, db_index=True)
    note = models.TextField(blank=True)
    candidate_family_ids = models.JSONField(default=list, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                     blank=True, on_delete=models.SET_NULL,
                                     related_name="replacement_confirmations")
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(
            fields=["shift", "requested_by_family", "role"],
            condition=models.Q(status__in=["open", "claimed"]),
            name="uniq_live_replacement_per_shift_family_role")]

    def __str__(self):
        return f"Replacement {self.shift} ({self.status})"


class VolunteerActionToken(TimeStampedUUIDModel):
    """Secure action link for a volunteer who may have no login account.

    Bearer credential sent over WhatsApp: raw token is shown once in
    the link, only its SHA-256 hash is stored. Scoped to one volunteer
    family + one party/shift + an explicit action set; expires a few
    days after the service date; revocable. The link reveals only that
    party's invite card (host view), photo upload, and join-request
    management (requester first names only).

    The same hashed-token row also backs staging-only WhatsApp
    *simulation* links (``kind`` set, ``actions`` empty, served at
    /simulate/<token>/): while Meta templates are in review and the
    provider is the console, an organizer mints a clearly-labelled
    simulation link that stands in for one WhatsApp message/reply
    (offer, reminder, replacement, welcome keywords, family invite,
    party decision, photo upload, OTP). Simulation links can only be
    created and used when APP_ENVIRONMENT is staging or local; in
    production they are indistinguishable from an invalid link.
    """

    class Action(models.TextChoices):
        VIEW_INVITE = "view_invite", "View/download invite card"
        UPLOAD_PHOTOS = "upload_photos", "Upload photos"
        MANAGE_JOIN_REQUESTS = "manage_join_requests", "Approve/decline join requests"

    class SimulationKind(models.TextChoices):
        OFFER = "offer", "Shift offer (accept / decline / alternates)"
        REMINDER = "reminder", "Reminder (confirm / substitute)"
        REPLACEMENT = "replacement", "Replacement ask (cover / decline)"
        WELCOME = "welcome", "Welcome keywords (YES/MANUAL/LEAVE/STOP/START)"
        FAMILY_INVITE = "family_invite", "Family invite (confirm)"
        PARTY_DECISION = "party_decision", "Cooking party decision"
        UPLOAD_PICS = "upload_pics", "Upload pictures"
        OTP = "otp", "Sign-in code (OTP)"

    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="action_tokens")
    program = models.ForeignKey("programs.Program", null=True, blank=True,
                                on_delete=models.CASCADE,
                                related_name="action_tokens")
    party = models.ForeignKey(CookingParty, null=True, blank=True,
                              on_delete=models.CASCADE,
                              related_name="action_tokens")
    shift = models.ForeignKey(Shift, null=True, blank=True,
                              on_delete=models.CASCADE,
                              related_name="action_tokens")
    # Simulation scope (blank kind = ordinary party action link).
    # Exactly the objects the simulated message is about; the public
    # page re-checks they still belong together before acting.
    kind = models.CharField(max_length=30, choices=SimulationKind.choices,
                            blank=True, default="", db_index=True)
    offer = models.ForeignKey(ShiftOffer, null=True, blank=True,
                              on_delete=models.CASCADE,
                              related_name="action_tokens")
    replacement = models.ForeignKey(ReplacementRequest, null=True,
                                    blank=True, on_delete=models.CASCADE,
                                    related_name="action_tokens")
    member = models.ForeignKey("families.FamilyMember", null=True,
                               blank=True, on_delete=models.CASCADE,
                               related_name="action_tokens")
    join_request = models.ForeignKey(JoinRequest, null=True, blank=True,
                                     on_delete=models.CASCADE,
                                     related_name="action_tokens")
    # Last simulated reply + human-readable result state, shown on
    # the simulation page and in the organizer list. Never a raw
    # token, phone number, or OTP code.
    last_action = models.CharField(max_length=40, blank=True)
    last_result = models.TextField(blank=True)
    last_action_at = models.DateTimeField(null=True, blank=True)
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    actions = models.JSONField(default=list)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    use_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                   blank=True, on_delete=models.SET_NULL,
                                   related_name="action_tokens_created")

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_valid(self):
        from django.utils import timezone

        return self.revoked_at is None and timezone.now() < self.expires_at

    def allows(self, action):
        return self.is_valid and action in (self.actions or [])

    def __str__(self):
        return f"Action link {self.family.name} exp {self.expires_at:%Y-%m-%d}"


class SignupInviteLink(TimeStampedUUIDModel):
    """Generic organizer share link for one Signup (Phase 4).

    Anyone holding the link may view the public landing (date,
    shelters, total meals, open roles, host family name only --
    never an address, phone, or payment handle) and, after
    WhatsApp-code sign-in, accept an open role into the team.
    The raw token is shown once at create/rotate; only its
    SHA-256 hash is stored (same pattern as VolunteerActionToken).
    Defaults (Kamal, Dec 26 2026): expires in 7 days or at the
    end of the Signup date, whichever first; max 10 uses.
    Revocable and rotatable by a coordinator of the shelter.

    The one-tap shared link (``is_shared``, Kamal Dec 28 2026) is
    the exception: one per primary Signup, created on first tap
    and reused on every later tap, any role, 365-day expiry,
    unlimited uses (``max_uses`` null). Its token is derived
    (HMAC over the link id, see invite_links) so reuse can
    recompute it; still only the hash is stored.
    """

    class RoleIntent(models.TextChoices):
        ANY = "any", "Any open role"
        HOST = "host", "Host"
        CONTRIBUTOR = "contributor", "Contributor"
        DELIVERY = "delivery", "Delivery"

    DEFAULT_EXPIRY_DAYS = 7
    DEFAULT_MAX_USES = 10
    SHARED_EXPIRY_DAYS = 365
    SHARED_LABEL = "Shared link"

    # Primary Signup this link invites to (linked shifts resolve
    # to their primary at create time).
    shift = models.ForeignKey(Shift, on_delete=models.CASCADE,
                              related_name="invite_links")
    program = models.ForeignKey("programs.Program", on_delete=models.CASCADE,
                                related_name="signup_invite_links")
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    role_intent = models.CharField(
        max_length=20, choices=RoleIntent.choices,
        default=RoleIntent.ANY, db_index=True)
    label = models.CharField(max_length=160, blank=True)
    # The one-tap shared link for this Signup (at most one active
    # at a time; enforced by locking the primary Signup row in
    # invite_links.get_or_create_shared_invite_link).
    is_shared = models.BooleanField(default=False, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    # Null = unlimited uses (the shared link). Existing capped
    # links keep their number and keep working until they expire.
    max_uses = models.PositiveIntegerField(
        default=DEFAULT_MAX_USES, null=True, blank=True)
    uses = models.PositiveIntegerField(default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="signup_invite_links_created")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["shift", "revoked_at"])]
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(max_uses__isnull=True)
                           | models.Q(max_uses__gte=1)),
                name="invite_link_max_uses_at_least_one"),
            models.CheckConstraint(
                condition=(models.Q(max_uses__isnull=True)
                           | models.Q(uses__lte=models.F("max_uses"))),
                name="invite_link_uses_within_max"),
        ]

    @property
    def status(self):
        """active | revoked | expired | exhausted (derived, in
        that precedence so a revoked link never reads expired)."""
        if self.revoked_at is not None:
            return "revoked"
        if timezone.now() >= self.expires_at:
            return "expired"
        if self.max_uses is not None and self.uses >= self.max_uses:
            return "exhausted"
        return "active"

    @property
    def is_active(self):
        return self.status == "active"

    def __str__(self):
        cap = self.max_uses if self.max_uses is not None else "unlimited"
        return (f"Invite link {self.label or self.role_intent} "
                f"-> {self.shift} ({self.status}, "
                f"{self.uses}/{cap})")


class SignupInviteLinkRedemption(TimeStampedUUIDModel):
    """Audit row for every invite-link redemption attempt that
    reached a signed-in family (Phase 4). Organizers see who
    joined through a link, in what role, and whether the family
    was new to the program. Blocked/filled attempts are recorded
    too; anonymous landing views are not (no family to audit).
    Never stores the raw token, a phone, or an address.
    """

    class Outcome(models.TextChoices):
        ACCEPTED = "accepted", "Accepted into the team"
        ALREADY_TEAM = "already_team", "Already on the team"
        BLOCKED = "blocked", "Blocked number"
        ROLE_FILLED = "role_filled", "Role already filled"
        LINK_INACTIVE = "link_inactive", "Link expired/revoked/exhausted"

    link = models.ForeignKey(SignupInviteLink, on_delete=models.CASCADE,
                             related_name="redemptions")
    family = models.ForeignKey("families.Family", null=True, blank=True,
                               on_delete=models.SET_NULL,
                               related_name="invite_link_redemptions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL,
                             related_name="invite_link_redemptions")
    # ShiftOffer.Role value actually taken (blank when not accepted).
    role = models.CharField(max_length=30, blank=True)
    outcome = models.CharField(max_length=20, choices=Outcome.choices,
                               db_index=True)
    joined_program = models.BooleanField(
        default=False,
        help_text="Redemption created/reactivated program membership.")
    offer = models.ForeignKey(ShiftOffer, null=True, blank=True,
                              on_delete=models.SET_NULL,
                              related_name="invite_link_redemptions")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["link", "-created_at"])]

    def __str__(self):
        return f"{self.link_id} {self.outcome} {self.role}".strip()


class FeedEvent(TimeStampedUUIDModel):
    """One privacy-safe Sewa Feed activity card for a program.

    ``headline``/``detail``/``payload`` are generated server-side from
    an allowlist (see apps.shifts.feed): family display names, shelter
    names, dates, meal totals and menu names only. Never payment
    handles/amounts, phones/emails, addresses/ZIP, shelter
    contact/notes, member/minor names, raw attendees/captions,
    supply line keys/quantities, or free-text reasons.
    """

    class Kind(models.TextChoices):
        HOST_JOINED = "host_joined", "Host joined"
        CONTRIBUTOR_JOINED = "contributor_joined", "Contributor joined"
        DELIVERY_JOINED = "delivery_joined", "Delivery joined"
        PARTY_JOINED = "party_joined", "Cooking party joined"
        SLOT_REOPENED = "slot_reopened", "Slot reopened"
        SHELTER_LINKED = "shelter_linked", "Shelter linked"
        SHELTER_UNLINKED = "shelter_unlinked", "Shelter unlinked"
        MENU_SET = "menu_set", "Menu set"
        MENU_UPDATED = "menu_updated", "Menu updated"
        SUPPLIES_OPENED = "supplies_opened", "Supplies opened"
        CONTRIBUTIONS_OPENED = (
            "contributions_opened", "Contributions opened")
        SUPPLY_CLAIMED = "supply_claimed", "Supply claimed"
        SUPPLY_CONTRIBUTED = "supply_contributed", "Supply contributed"
        PHOTOS_UPLOADED = "photos_uploaded", "Photos uploaded"
        DELIVERED = "delivered", "Delivered"
        THANK_YOU_READY = "thank_you_ready", "Thank-you ready"
        THANK_YOU_POSTED = "thank_you_posted", "Thank-you posted"

    program = models.ForeignKey(
        "programs.Program", on_delete=models.CASCADE,
        related_name="feed_events")
    # Primary Signup the card points at (null for party-only cards and
    # after the Signup is deleted; the card text stands on its own).
    shift = models.ForeignKey(
        Shift, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="feed_events")
    actor_family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="feed_events")
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="feed_events")
    kind = models.CharField(max_length=30, choices=Kind.choices,
                            db_index=True)
    headline = models.CharField(max_length=240)
    detail = models.CharField(max_length=500, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    # Idempotency: one card per (program, dedupe_key) when set, so
    # retries / grouped mirrors / backfill never duplicate a card.
    dedupe_key = models.CharField(max_length=255, blank=True,
                                  db_index=True)
    # Coalescing: repeated activity (photos, supply claims, bulk
    # generation) folds into the recent card with this key instead of
    # flooding the feed; last_activity_at bumps it back to the top.
    coalesce_key = models.CharField(max_length=255, blank=True,
                                    db_index=True)
    last_activity_at = models.DateTimeField(
        default=timezone.now, db_index=True)
    hidden_at = models.DateTimeField(null=True, blank=True,
                                     db_index=True)
    hidden_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="hidden_feed_events")
    # Consented photos only; consent + Signup are rechecked on read,
    # so revoking consent (or deleting the photo) removes it here.
    photos = models.ManyToManyField(
        Photo, blank=True, related_name="feed_events")

    class Meta:
        ordering = ["-last_activity_at", "-id"]
        indexes = [
            models.Index(
                fields=["program", "hidden_at", "-last_activity_at", "-id"],
                name="feed_program_activity_idx"),
            models.Index(fields=["program", "coalesce_key",
                                 "-last_activity_at"],
                         name="feed_coalesce_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["program", "dedupe_key"],
                condition=~models.Q(dedupe_key=""),
                name="uniq_feed_dedupe_per_program"),
        ]

    def __str__(self):
        return f"{self.kind}: {self.headline}"


class FeedHeart(TimeStampedUUIDModel):
    """One user's heart on a feed card (idempotent PUT/DELETE)."""

    event = models.ForeignKey(
        FeedEvent, on_delete=models.CASCADE, related_name="hearts")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="feed_hearts")
    family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="feed_hearts")

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["event", "user"],
                                    name="uniq_feed_heart_per_user"),
        ]
        indexes = [
            models.Index(fields=["event", "-created_at", "-id"],
                         name="feed_heart_cursor_idx"),
        ]

    def __str__(self):
        return f"heart {self.event_id} by {self.user_id}"


class FeedComment(TimeStampedUUIDModel):
    """A comment on a feed card. Soft-deleted (author or organizer)
    so counts/previews simply exclude deleted rows."""

    event = models.ForeignKey(
        FeedEvent, on_delete=models.CASCADE, related_name="comments")
    author_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="feed_comments")
    author_family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="feed_comments")
    body = models.TextField(max_length=1000)
    deleted_at = models.DateTimeField(null=True, blank=True,
                                      db_index=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="deleted_feed_comments")

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["event", "deleted_at", "created_at",
                                 "id"],
                         name="feed_comment_cursor_idx"),
        ]

    def __str__(self):
        return f"comment {self.id} on {self.event_id}"


class ShiftActivity(TimeStampedUUIDModel):
    """Team-visible activity log for one Signup (Ring 2).

    Material changes only: host plan, team invites (count, never
    names or declines), message-team presets, handed over, and
    organizer change requests. Summaries are server-generated
    plain words; never payment handles, addresses, phones, minor
    names, or invite decline history.
    """

    class Kind(models.TextChoices):
        HOST_PLAN = "host_plan", "Host plan"
        TEAM_INVITE = "team_invite", "Team invite"
        MESSAGE_TEAM = "message_team", "Message team"
        HANDED_OVER = "handed_over", "Handed over"
        CHANGE_REQUEST = "change_request", "Change request"
        THANK_YOU_FLAG = "thank_you_flag", "Thank-you flag"

    shift = models.ForeignKey(
        Shift, on_delete=models.CASCADE, related_name="activities")
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="shift_activities")
    actor_family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="shift_activities")
    kind = models.CharField(max_length=30, choices=Kind.choices,
                            db_index=True)
    summary = models.CharField(max_length=500)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(
            fields=["shift", "kind", "-created_at"],
            name="shift_activity_idx")]

    def __str__(self):
        return f"{self.kind}: {self.summary}"


class ShiftChangeRequest(TimeStampedUUIDModel):
    """Host request for an organizer-only change (Kamal, Jan 1
    2027): date, meals, cancel, remove a contributor, shelters.
    Host requests, organizer decides. Remove-contributor is a
    request, never a direct host removal."""

    class Kind(models.TextChoices):
        DATE = "date", "Change date"
        MEALS = "meals", "Change meals"
        CANCEL = "cancel", "Cancel Signup"
        REMOVE_CONTRIBUTOR = "remove_contributor", \
            "Remove a contributor"
        SHELTERS = "shelters", "Change shelters"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        DECLINED = "declined", "Declined"

    shift = models.ForeignKey(
        Shift, on_delete=models.CASCADE,
        related_name="change_requests")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="shift_change_requests")
    requested_by_family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="shift_change_requests")
    kind = models.CharField(max_length=30, choices=Kind.choices,
                            db_index=True)
    detail = models.CharField(max_length=1000, blank=True)
    proposed_date = models.DateField(null=True, blank=True)
    proposed_meals = models.PositiveIntegerField(
        null=True, blank=True)
    target_family = models.ForeignKey(
        "families.Family", null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="shift_change_request_targets")
    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.PENDING, db_index=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="shift_change_decisions")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=1000, blank=True)
    applied = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.kind} ({self.status}) for {self.shift}"
