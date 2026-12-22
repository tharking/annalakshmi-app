from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator
from apps.families.serializers import PublicFamilySerializer
from apps.shelters.serializers import PublicShelterSerializer

from .fairness import fairness_from_context
from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    MenuItem,
    Photo,
    ReplacementRequest,
    ServiceRecord,
    ShelterMenuSelection,
    Shift,
    ShiftApplication,
    ShiftOffer,
    WaitlistEntry,
)


class MenuItemSerializer(serializers.ModelSerializer):
    # No auto unique validator: duplicates handled in view (409).
    name = serializers.CharField(max_length=160, validators=[])

    class Meta:
        model = MenuItem
        fields = "__all__"
        read_only_fields = ["id", "program", "created_at", "updated_at"]
        # Duplicate names handled in MenuListView (409 + existing item).
        validators = []

    def validate_name(self, value):
        name = " ".join((value or "").split())
        if len(name) < 2:
            raise serializers.ValidationError(
                "Give the menu item a name (at least 2 characters).")
        return name

    def validate_description(self, value):
        return (value or "").strip()

    def validate_serves(self, value):
        if not value or value < 1 or value > 1000:
            raise serializers.ValidationError(
                "Serves per batch must be between 1 and 1000.")
        return value

    def validate_prep_time_minutes(self, value):
        if value is not None and value > 1440:
            raise serializers.ValidationError(
                "Prep time must be 1440 minutes or less.")
        return value


class ShiftSerializer(serializers.ModelSerializer):
    shelter = PublicShelterSerializer(read_only=True)
    shelter_id = serializers.UUIDField(write_only=True, required=False)
    assigned_family = serializers.SerializerMethodField()
    cook_family = serializers.SerializerMethodField()
    delivery_family = serializers.SerializerMethodField()
    party_id = serializers.SerializerMethodField()
    lifecycle_stage = serializers.ReadOnlyField()
    lifecycle_label = serializers.ReadOnlyField()
    photo_count = serializers.SerializerMethodField()
    post_caption = serializers.SerializerMethodField()
    menu_items_detail = MenuItemSerializer(source="menu_items", many=True, read_only=True)
    menu_names = serializers.SerializerMethodField()

    class Meta:
        model = Shift
        fields = ["id", "shelter", "shelter_id", "date", "start_time", "meals_needed",
                  "status", "lifecycle_stage", "lifecycle_label",
                  "host_attendees", "host_meal", "host_meals_count",
                  "host_submitted_at", "posted_at", "photo_count",
                  "post_caption",
                  "menu_items", "menu_items_detail", "menu_names", "notes", "assigned_family",
                  "cook_family", "delivery_family", "party_id",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "status", "host_attendees", "host_meal",
                            "host_meals_count", "host_submitted_at",
                            "posted_at", "created_at", "updated_at"]

    def _slot(self, obj, slot):
        cache = getattr(self, "_slot_cache", None)
        if cache is None:
            cache = self._slot_cache = {}
        key = (obj.pk, slot)
        if key not in cache:
            result = None
            for offer in obj.offers.all():
                if offer.status in ("accepted", "completed") and (
                        offer.role == "cook_delivery" or offer.role == slot):
                    result = PublicFamilySerializer(offer.family).data
                    break
            cache[key] = result
        return cache[key]

    def get_assigned_family(self, obj) -> dict | None:
        return self._slot(obj, "cook")

    def get_cook_family(self, obj) -> dict | None:
        return self._slot(obj, "cook")

    def get_delivery_family(self, obj) -> dict | None:
        return self._slot(obj, "delivery")

    def get_menu_names(self, obj) -> list:
        return [m.name for m in obj.menu_items.all()]

    def get_photo_count(self, obj) -> int:
        return obj.photos.count()

    def get_post_caption(self, obj) -> str | None:
        if obj.lifecycle_stage not in ("ready_for_post", "completed"):
            return None
        from .services import sunday_post_caption
        return sunday_post_caption(obj)

    def get_party_id(self, obj) -> str | None:
        parties = sorted(obj.parties.all(), key=lambda x: x.created_at)
        return str(parties[0].id) if parties else None


class ShiftOfferSerializer(serializers.ModelSerializer):
    shift = ShiftSerializer(read_only=True)
    family = PublicFamilySerializer(read_only=True)

    class Meta:
        model = ShiftOffer
        fields = ["id", "shift", "family", "status", "role", "offered_at",
                  "responded_at", "decline_reason", "created_at", "updated_at"]
        read_only_fields = fields


class WaitlistEntrySerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)
    position = serializers.SerializerMethodField()
    shelter_name = serializers.SerializerMethodField()
    is_mine = serializers.SerializerMethodField()
    # Assign-time fairness (last served / 12m / distance to the
    # shelter waited for; distance null for "any shelter").
    fairness = serializers.SerializerMethodField()

    class Meta:
        model = WaitlistEntry
        fields = ["id", "family", "program", "shelter", "shelter_name",
                  "status", "preferred_from", "source", "notes",
                  "position", "is_mine", "fairness",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "family", "program", "status", "position",
                            "shelter_name", "is_mine", "fairness",
                            "created_at", "updated_at"]
        extra_kwargs = {"shelter": {"required": False, "allow_null": True}}

    def get_fairness(self, obj) -> dict:
        return fairness_from_context(
            self, obj.family, obj.shelter if obj.shelter_id else None)

    def get_shelter_name(self, obj) -> str:
        return obj.shelter.name if obj.shelter_id else "Any shelter"

    def get_is_mine(self, obj) -> bool:
        request = self.context.get("request")
        fam = get_user_family(getattr(request, "user", None))
        return bool(fam and fam.id == obj.family_id)

    def get_position(self, obj) -> int | None:
        if obj.status != WaitlistEntry.Status.WAITING:
            return None
        ahead = WaitlistEntry.objects.filter(
            status=WaitlistEntry.Status.WAITING, created_at__lt=obj.created_at)
        if obj.shelter_id:
            ahead = ahead.filter(shelter=obj.shelter)
        return ahead.count() + 1


class CookingPartySerializer(serializers.ModelSerializer):
    """Address only for host family, accepted guests, or a coordinator."""

    host_family = PublicFamilySerializer(read_only=True)
    menu_items = MenuItemSerializer(many=True, read_only=True)
    accepted_guest_count = serializers.ReadOnlyField()
    my_join_status = serializers.SerializerMethodField()

    class Meta:
        model = CookingParty
        fields = ["id", "host_family", "program", "shift", "title", "date",
                  "start_time",
                  "address", "city", "area", "capacity_guests", "accepted_guest_count",
                  "status", "menu_items", "notes", "my_join_status",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "host_family", "program", "status",
                            "created_at", "updated_at"]
        extra_kwargs = {"shift": {"required": False, "allow_null": True}}

    def get_my_join_status(self, obj) -> str | None:
        request = self.context.get("request")
        fam = get_user_family(getattr(request, "user", None))
        if not fam:
            return None
        jr = obj.join_requests.filter(family=fam).order_by("-created_at").first()
        return jr.status if jr else None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        fam = get_user_family(user)
        program = instance.program or (
            instance.shift.shelter.program if instance.shift_id else None)
        allowed = bool(user and user.is_authenticated and (
            is_coordinator(user, program=program)
            or (fam and fam.id == instance.host_family_id)
            or (fam and instance.join_requests.filter(
                family=fam, status=JoinRequest.Status.ACCEPTED).exists())))
        if not allowed:
            data["address"] = None  # shared only after the host accepts
        return data


class JoinRequestSerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)

    class Meta:
        model = JoinRequest
        fields = ["id", "party", "family", "status", "guest_count", "message",
                  "responded_at", "created_at", "updated_at"]
        read_only_fields = ["id", "family", "status", "responded_at",
                            "created_at", "updated_at"]


class DeliveryRunSerializer(serializers.ModelSerializer):
    shift = ShiftSerializer(read_only=True)
    family = PublicFamilySerializer(read_only=True)

    class Meta:
        model = DeliveryRun
        fields = ["id", "shift", "family", "status", "driver_name", "pickup_time",
                  "delivered_at", "meals_delivered", "notes",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "shift", "family", "created_at", "updated_at"]


class PhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Photo
        fields = ["id", "uploaded_by", "shift", "party", "delivery_run",
                  "image", "image_url",
                  "caption", "consent_confirmed", "created_at", "updated_at"]
        read_only_fields = ["id", "uploaded_by", "created_at", "updated_at"]
        extra_kwargs = {"shift": {"required": False, "allow_null": True},
                        "party": {"required": False, "allow_null": True},
                        "delivery_run": {"required": False, "allow_null": True}}


class ServiceRecordSerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)

    class Meta:
        model = ServiceRecord
        fields = ["id", "family", "shelter", "shift", "party", "service_date",
                  "kind", "meals_served", "verified", "source", "created_at"]
        read_only_fields = fields


class ShelterMenuSelectionSerializer(serializers.ModelSerializer):
    menu_item_detail = MenuItemSerializer(source="menu_item", read_only=True)
    effective_serves = serializers.SerializerMethodField()

    class Meta:
        model = ShelterMenuSelection
        fields = ["id", "shelter", "menu_item", "menu_item_detail", "is_active",
                  "serves_override", "effective_serves", "sort_order", "notes",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "shelter", "menu_item_detail",
                            "effective_serves", "created_at", "updated_at"]

    def get_effective_serves(self, obj) -> int:
        return obj.serves_override or obj.menu_item.serves


class ShiftApplicationSerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)
    shift_date = serializers.DateField(source="shift.date", read_only=True)
    shelter_name = serializers.CharField(
        source="shift.shelter.name", read_only=True)
    # Fairness vs this Sunday's shelter, for the approve decision.
    fairness = serializers.SerializerMethodField()

    class Meta:
        model = ShiftApplication
        fields = ["id", "shift", "shift_date", "shelter_name", "family",
                  "role", "status", "message", "fairness",
                  "reviewed_by", "reviewed_at",
                  "rejection_reason", "created_at", "updated_at"]
        read_only_fields = fields


    def get_fairness(self, obj) -> dict:
        return fairness_from_context(self, obj.family, obj.shift.shelter)


class ReplacementRequestSerializer(serializers.ModelSerializer):
    requested_by_family = PublicFamilySerializer(read_only=True)
    claimed_by_family = PublicFamilySerializer(read_only=True)
    shift_date = serializers.DateField(source="shift.date", read_only=True)
    shelter = serializers.SerializerMethodField()
    meals_needed = serializers.IntegerField(
        source="shift.meals_needed", read_only=True)
    is_mine = serializers.SerializerMethodField()
    # Fairness of the claiming family vs this shelter (confirm
    # decision); null until someone claims.
    claimed_by_fairness = serializers.SerializerMethodField()

    class Meta:
        model = ReplacementRequest
        fields = ["id", "shift", "shift_date", "shelter", "meals_needed",
                  "offer", "requested_by_family", "claimed_by_family",
                  "claimed_by_fairness",
                  "role", "status", "note", "is_mine", "claimed_at",
                  "confirmed_at", "created_at", "updated_at"]
        read_only_fields = fields

    def get_shelter(self, obj) -> dict:
        return PublicShelterSerializer(obj.shift.shelter).data

    def get_is_mine(self, obj) -> bool:
        request = self.context.get("request")
        fam = get_user_family(getattr(request, "user", None))
        return bool(fam and fam.id == obj.requested_by_family_id)

    def get_claimed_by_fairness(self, obj) -> dict | None:
        if not obj.claimed_by_family_id:
            return None
        # The replacement list is program-visible (volunteers claim
        # from it); a claimant's service history is only for the
        # family deciding the swap and organizers.
        request = self.context.get("request")
        user = getattr(request, "user", None)
        fam = get_user_family(user)
        if not (fam and fam.id in (obj.requested_by_family_id,
                                    obj.claimed_by_family_id)):
            from apps.programs.permissions import can_coordinate_shelter

            if not can_coordinate_shelter(user, obj.shift.shelter):
                return None
        return fairness_from_context(
            self, obj.claimed_by_family, obj.shift.shelter)
