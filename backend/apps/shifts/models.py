from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class MenuItem(TimeStampedUUIDModel):
    class Category(models.TextChoices):
        MAIN = "main", "Main"
        SIDE = "side", "Side"
        BREAD = "bread", "Bread / rice"
        DESSERT = "dessert", "Dessert"
        DRINK = "drink", "Drink"

    name = models.CharField(max_length=160, unique=True)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.MAIN)
    allergens = models.CharField(max_length=255, blank=True)
    is_vegetarian = models.BooleanField(default=True)
    serves = models.PositiveIntegerField(default=50)
    recipe_notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category", "name"]

    def __str__(self):
        return self.name


class Shift(TimeStampedUUIDModel):
    """One Sunday cook + delivery service for one shelter."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        OFFERED = "offered", "Offered"
        ASSIGNED = "assigned", "Assigned"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    shelter = models.ForeignKey("shelters.Shelter", on_delete=models.CASCADE,
                                related_name="shifts")
    date = models.DateField(db_index=True)
    start_time = models.TimeField(null=True, blank=True)
    meals_needed = models.PositiveIntegerField(default=50)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OPEN, db_index=True)
    menu_items = models.ManyToManyField(MenuItem, blank=True, related_name="shifts")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["date", "shelter__name"]
        constraints = [models.UniqueConstraint(fields=["shelter", "date"],
                                               name="uniq_shift_per_shelter_date")]
        indexes = [models.Index(fields=["date", "status"])]

    def __str__(self):
        return f"{self.shelter.name} {self.date} ({self.status})"


class ShiftOffer(TimeStampedUUIDModel):
    """An offer of a shift to a family, and (once accepted) the assignment."""

    class Status(models.TextChoices):
        OFFERED = "offered", "Offered"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        EXPIRED = "expired", "Expired"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="offers")
    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
                               related_name="shift_offers")
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OFFERED, db_index=True)
    role = models.CharField(max_length=30, default="cook_delivery")
    offered_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    decline_reason = models.CharField(max_length=255, blank=True)
    reminder_1month_sent_at = models.DateTimeField(null=True, blank=True)
    reminder_1week_sent_at = models.DateTimeField(null=True, blank=True)
    replacement_requested_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-offered_at"]
        constraints = [
            models.UniqueConstraint(fields=["shift", "family"],
                                    condition=models.Q(status__in=["offered", "accepted"]),
                                    name="uniq_live_offer_per_shift_family"),
            models.UniqueConstraint(fields=["shift"],
                                    condition=models.Q(status="accepted"),
                                    name="uniq_one_accepted_family_per_shift"),
        ]
        indexes = [models.Index(fields=["family", "status"])]

    def __str__(self):
        return f"{self.family.name} -> {self.shift} ({self.status})"


class WaitlistEntry(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting"
        OFFERED = "offered", "Offered a shift"
        PLACED = "placed", "Placed"
        EXPIRED = "expired", "Expired"
        WITHDRAWN = "withdrawn", "Withdrawn"

    family = models.ForeignKey("families.Family", on_delete=models.CASCADE,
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
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="parties")
    title = models.CharField(max_length=200)
    date = models.DateField(db_index=True)
    start_time = models.TimeField(null=True, blank=True)
    # Address is private: host / accepted guests / coordinator only (serializer).
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=80, blank=True)
    area = models.CharField(max_length=80, blank=True)
    capacity_guests = models.PositiveIntegerField(default=8)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.OPEN, db_index=True)
    menu_items = models.ManyToManyField(MenuItem, blank=True, related_name="parties")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["date"]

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
    image = models.ImageField(upload_to="photos/%Y/%m/", null=True, blank=True)
    image_url = models.URLField(blank=True, help_text="Alternative to an uploaded file.")
    caption = models.CharField(max_length=255, blank=True)
    consent_confirmed = models.BooleanField(default=False,
                                            help_text="Everyone pictured consented to sharing.")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.caption or f"Photo {self.id}"
