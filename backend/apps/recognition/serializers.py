from rest_framework import serializers

from .models import RecognitionPost


class RecognitionPostSerializer(serializers.ModelSerializer):
    family_name = serializers.CharField(source="family.name", read_only=True, default=None)
    shelter_name = serializers.CharField(source="shelter.name", read_only=True, default=None)

    class Meta:
        model = RecognitionPost
        fields = ["id", "title", "body", "shelter", "shelter_name", "family",
                  "family_name", "award_tier", "period_start", "period_end",
                  "signup_url", "photo", "status", "published_at",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
