from rest_framework import serializers

from .models import CoordinatorAssignment, Shelter, ShelterVolunteer


class ShelterSerializer(serializers.ModelSerializer):
    program_slug = serializers.CharField(source="program.slug", read_only=True)
    program_name = serializers.CharField(source="program.name", read_only=True)

    class Meta:
        model = Shelter
        fields = ["id", "program", "program_slug", "program_name", "name",
                  "slug", "address", "city", "area", "meals_needed",
                  "contact_name", "contact_phone", "notes", "is_active",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "slug", "program_slug", "program_name",
                            "created_at", "updated_at"]
        extra_kwargs = {"program": {"required": False}}


class PublicShelterSerializer(serializers.ModelSerializer):
    """What a signed-in volunteer / public signup sees (no contact phone)."""

    class Meta:
        model = Shelter
        fields = ["id", "program", "name", "slug", "address", "city", "area",
                  "meals_needed", "is_active"]
        read_only_fields = fields


class ShelterVolunteerSerializer(serializers.ModelSerializer):
    """Coordinator/supervisor view of a shelter-volunteer mapping.
    Family contact phone is included: coordinators need it to run
    shifts, and this serializer is only used behind coordinator /
    supervisor / self checks (never public lists)."""

    family_name = serializers.CharField(source="family.name", read_only=True)
    family_area = serializers.CharField(source="family.area", read_only=True)
    primary_phone = serializers.SerializerMethodField()
    shelter_name = serializers.CharField(source="shelter.name", read_only=True)

    class Meta:
        model = ShelterVolunteer
        fields = ["id", "shelter", "shelter_name", "family", "family_name",
                  "family_area", "primary_phone", "eligible", "preferred",
                  "is_active", "source", "notes", "created_at", "updated_at"]
        read_only_fields = ["id", "shelter", "shelter_name", "family_name",
                            "family_area", "primary_phone", "source",
                            "created_at", "updated_at"]

    def get_primary_phone(self, obj) -> str:
        member = obj.family.members.filter(is_primary=True).exclude(
            phone="").first() or obj.family.members.exclude(phone="").first()
        return member.phone if member else ""


class CoordinatorAssignmentSerializer(serializers.ModelSerializer):
    user_phone = serializers.CharField(source="user.phone", read_only=True)
    user_name = serializers.CharField(source="user.name", read_only=True)
    shelter_name = serializers.CharField(source="shelter.name", read_only=True)

    class Meta:
        model = CoordinatorAssignment
        fields = ["id", "user", "user_phone", "user_name", "shelter",
                  "shelter_name", "role", "is_active",
                  "created_at", "updated_at"]
        read_only_fields = fields


class MyShelterMappingSerializer(serializers.ModelSerializer):
    """Caller's own family shelter-mapping state (GET
    /me/shelter-mappings/). Own data only; coordinator notes about the
    family are not exposed."""

    shelter_id = serializers.UUIDField(source="shelter.id", read_only=True)
    shelter_name = serializers.CharField(source="shelter.name", read_only=True)
    shelter_slug = serializers.CharField(source="shelter.slug", read_only=True)
    shelter_city = serializers.CharField(source="shelter.city", read_only=True)
    shelter_area = serializers.CharField(source="shelter.area", read_only=True)
    program_id = serializers.UUIDField(
        source="shelter.program.id", read_only=True)
    program_slug = serializers.CharField(
        source="shelter.program.slug", read_only=True)
    program_name = serializers.CharField(
        source="shelter.program.name", read_only=True)
    family_id = serializers.UUIDField(source="family.id", read_only=True)
    joined = serializers.BooleanField(source="is_active", read_only=True)

    class Meta:
        model = ShelterVolunteer
        fields = ["id", "family_id", "shelter_id", "shelter_name",
                  "shelter_slug", "shelter_city", "shelter_area",
                  "program_id", "program_slug", "program_name",
                  "joined", "eligible", "preferred", "is_active",
                  "source", "created_at", "updated_at"]
        read_only_fields = fields
