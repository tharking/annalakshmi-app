from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator

from .models import User


class UserSerializer(serializers.ModelSerializer):
    is_coordinator = serializers.SerializerMethodField()
    family_id = serializers.SerializerMethodField()
    has_family = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "phone", "name", "is_staff", "is_coordinator",
                  "family_id", "has_family", "phone_verified_at", "created_at"]
        read_only_fields = fields

    def get_is_coordinator(self, obj) -> bool:
        return is_coordinator(obj)

    def get_family_id(self, obj) -> str | None:
        fam = get_user_family(obj)
        return str(fam.id) if fam else None

    def get_has_family(self, obj) -> bool:
        return get_user_family(obj) is not None
