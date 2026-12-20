"""Privacy-first serializers.

- Own family (or coordinator): full member detail incl. DOB/social/phone.
- Any other volunteer: family name + area only. Never DOB, social IDs,
  home address, or phone. Minors get no extra exposure anywhere.
"""
from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator

from .models import Consent, Family, FamilyMember


class ConsentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Consent
        fields = ["id", "kind", "granted", "updated_at"]
        read_only_fields = ["id", "updated_at"]


class FamilyMemberSerializer(serializers.ModelSerializer):
    """Full detail — only ever used for your own family / coordinators."""

    is_minor = serializers.ReadOnlyField()
    profile_complete = serializers.ReadOnlyField()
    consents = ConsentSerializer(many=True, read_only=True)

    class Meta:
        model = FamilyMember
        fields = ["id", "family", "name", "relationship", "phone", "phone_verified",
                  "date_of_birth", "date_of_birth_verified",
                  "facebook_id", "facebook_id_verified",
                  "instagram_id", "instagram_id_verified", "whatsapp_id",
                  "profile_details_source",
                  "is_primary", "is_minor", "profile_complete", "consents",
                  "created_at", "updated_at"]
        # Verified flags are set only by the person's own confirmation
        # (confirm-details / self edit), never by a payload flag.
        read_only_fields = ["id", "family", "phone_verified",
                            "date_of_birth_verified", "facebook_id_verified",
                            "instagram_id_verified", "profile_details_source",
                            "created_at", "updated_at"]


class PublicFamilySerializer(serializers.ModelSerializer):
    """Safe view for other volunteers: no address/phone/DOB/social, ever."""

    member_count = serializers.SerializerMethodField()

    class Meta:
        model = Family
        fields = ["id", "name", "city", "area", "member_count"]
        read_only_fields = fields

    def get_member_count(self, obj) -> int:
        return obj.members.count()


class FamilySerializer(serializers.ModelSerializer):
    """Own-family view. Address is included only for the family/coordinator."""

    members = FamilyMemberSerializer(many=True, read_only=True)

    class Meta:
        model = Family
        fields = ["id", "name", "home_address", "contact_email", "city", "area",
                  "preferred_shelter",
                  "target_services_per_year", "is_demo", "is_active", "members",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "is_demo", "created_at", "updated_at"]
        extra_kwargs = {"preferred_shelter": {"required": False, "allow_null": True}}

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        own = get_user_family(user)
        if not (user and (is_coordinator(user) or (own and own.id == instance.id))):
            data.pop("home_address", None)
            data.pop("contact_email", None)
            data["members"] = []
        return data
