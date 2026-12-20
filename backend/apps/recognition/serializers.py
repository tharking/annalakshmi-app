from rest_framework import serializers

from .models import RecognitionPost


class RecognitionPostSerializer(serializers.ModelSerializer):
    family_name = serializers.CharField(source="family.name", read_only=True, default=None)
    shelter_name = serializers.CharField(source="shelter.name", read_only=True, default=None)
    program_slug = serializers.CharField(source="program.slug", read_only=True, default=None)

    class Meta:
        model = RecognitionPost
        fields = ["id", "title", "body", "program", "program_slug",
                  "shelter", "shelter_name", "family",
                  "family_name", "award_tier", "period_start", "period_end",
                  "signup_url", "photo", "status", "published_at",
                  "approved_by", "approved_at", "rejected_by", "rejected_at",
                  "rejection_reason",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "status", "published_at", "approved_by",
                            "approved_at", "rejected_by", "rejected_at",
                            "rejection_reason", "created_at", "updated_at"]
