from rest_framework import serializers

from .models import Shelter


class ShelterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shelter
        fields = ["id", "name", "slug", "address", "city", "area", "meals_needed",
                  "contact_name", "contact_phone", "notes", "is_active",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "slug", "created_at", "updated_at"]


class PublicShelterSerializer(serializers.ModelSerializer):
    """What a signed-in volunteer / public signup sees (no contact phone)."""

    class Meta:
        model = Shelter
        fields = ["id", "name", "slug", "address", "city", "area",
                  "meals_needed", "is_active"]
        read_only_fields = fields
