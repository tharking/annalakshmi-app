from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator
from apps.families.serializers import PublicFamilySerializer
from apps.shelters.serializers import PublicShelterSerializer

from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    MenuItem,
    Photo,
    ServiceRecord,
    Shift,
    ShiftOffer,
    WaitlistEntry,
)


class MenuItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = MenuItem
        fields = "__all__"
        read_only_fields = ["id", "created_at", "updated_at"]


class ShiftSerializer(serializers.ModelSerializer):
    shelter = PublicShelterSerializer(read_only=True)
    shelter_id = serializers.UUIDField(write_only=True, required=False)
    assigned_family = serializers.SerializerMethodField()

    class Meta:
        model = Shift
        fields = ["id", "shelter", "shelter_id", "date", "start_time", "meals_needed",
                  "status", "menu_items", "notes", "assigned_family",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "status", "created_at", "updated_at"]

    def get_assigned_family(self, obj) -> dict | None:
        offer = obj.offers.filter(status__in=["accepted", "completed"]).first()
        return PublicFamilySerializer(offer.family).data if offer else None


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

    class Meta:
        model = WaitlistEntry
        fields = ["id", "family", "shelter", "status", "preferred_from", "source",
                  "notes", "position", "created_at", "updated_at"]
        read_only_fields = ["id", "family", "status", "position",
                            "created_at", "updated_at"]
        extra_kwargs = {"shelter": {"required": False, "allow_null": True}}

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
        fields = ["id", "host_family", "shift", "title", "date", "start_time",
                  "address", "city", "area", "capacity_guests", "accepted_guest_count",
                  "status", "menu_items", "notes", "my_join_status",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "host_family", "status", "created_at", "updated_at"]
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
        allowed = bool(user and user.is_authenticated and (
            is_coordinator(user)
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
        fields = ["id", "uploaded_by", "shift", "party", "image", "image_url",
                  "caption", "consent_confirmed", "created_at", "updated_at"]
        read_only_fields = ["id", "uploaded_by", "created_at", "updated_at"]
        extra_kwargs = {"shift": {"required": False, "allow_null": True},
                        "party": {"required": False, "allow_null": True}}


class ServiceRecordSerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)

    class Meta:
        model = ServiceRecord
        fields = ["id", "family", "shelter", "shift", "party", "service_date",
                  "kind", "meals_served", "verified", "source", "created_at"]
        read_only_fields = fields
