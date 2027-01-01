from rest_framework import serializers

from .models import CoordinatorAssignment, Shelter, ShelterVolunteer


class VolunteerCountMixin(serializers.Serializer):
    """volunteer_count, own/hidden.

    Active eligible mapped volunteer families for the shelter.
    Shown only to people with a stake in THIS shelter: its
    coordinator, the program supervisor/admin, or a volunteer
    family actively mapped to it ("own"). Everyone else — other
    shelters' coordinators/volunteers, anonymous signup — gets
    volunteer_count=null and volunteer_count_visible=false, so
    roster sizes never leak across shelters/programs.

    List views may pass context volunteer_counts={shelter_id: n}
    and volunteer_count_visible_ids={shelter_id, ...} (bulk);
    otherwise visibility/count are computed once per serializer
    instance and cached across list rows.
    """

    volunteer_count = serializers.SerializerMethodField()
    volunteer_count_visible = serializers.SerializerMethodField()

    def _visible_shelter_ids(self, obj):
        bulk = self.context.get("volunteer_count_visible_ids")
        if bulk is not None:
            return bulk
        cached = getattr(self, "_vol_count_visible_cache", None)
        if cached is not None:
            return cached
        request = self.context.get("request")
        user = getattr(request, "user", None)
        visible = set()
        if user is not None and user.is_authenticated:
            from apps.core.permissions import get_user_family
            from apps.programs.permissions import (
                coordinator_shelter_ids,
                is_global_admin,
                supervised_program_ids,
            )

            if is_global_admin(user):
                visible = None  # all shelters
            else:
                visible = {str(pk) for pk in coordinator_shelter_ids(user)}
                supervised = supervised_program_ids(user)
                if supervised:
                    visible |= {str(pk) for pk in Shelter.objects.filter(
                        program_id__in=supervised).values_list("id", flat=True)}
                family = get_user_family(user)
                if family is not None:
                    visible |= {str(pk) for pk in ShelterVolunteer.objects.filter(
                        family=family, is_active=True).values_list(
                        "shelter_id", flat=True)}
        self._vol_count_visible_cache = visible
        return visible

    def get_volunteer_count_visible(self, obj) -> bool:
        visible = self._visible_shelter_ids(obj)
        return visible is None or str(obj.id) in visible

    def get_volunteer_count(self, obj) -> int | None:
        if not self.get_volunteer_count_visible(obj):
            return None
        bulk = self.context.get("volunteer_counts") or {}
        if obj.id in bulk:
            return bulk[obj.id]
        if str(obj.id) in bulk:
            return bulk[str(obj.id)]
        cache = getattr(self, "_vol_count_cache", None)
        if cache is None:
            cache = self._vol_count_cache = {}
        if obj.id not in cache:
            annotated = getattr(obj, "volunteer_count_annotated", None)
            cache[obj.id] = annotated if annotated is not None else                 obj.volunteer_mappings.filter(
                    is_active=True, eligible=True).count()
        return cache[obj.id]


class ShelterSerializer(VolunteerCountMixin, serializers.ModelSerializer):
    program_slug = serializers.CharField(source="program.slug", read_only=True)
    program_name = serializers.CharField(source="program.name", read_only=True)
    address_missing = serializers.SerializerMethodField()
    # Organizer flag: without coordinates this shelter cannot
    # auto-map nearby families (distance-only mapping).
    coordinates_missing = serializers.SerializerMethodField()

    def get_address_missing(self, obj) -> bool:
        return bool(obj.is_active and not (obj.address or "").strip())

    def get_coordinates_missing(self, obj) -> bool:
        return bool(obj.is_active and (obj.latitude is None
                                       or obj.longitude is None))

    def validate(self, attrs):
        # Unrelated patches (e.g. coordinates) on a legacy shelter
        # with no address yet are not blocked; the Manage flag
        # stays until an organizer adds the address. Create, edit
        # (address sent) and reopen (is_active sent) are blocked.
        if self.instance and "address" not in attrs \
                and "is_active" not in attrs:
            return attrs
        is_active = attrs.get(
            "is_active",
            self.instance.is_active if self.instance else True)
        address = attrs.get(
            "address", self.instance.address if self.instance else "")
        if is_active and not (address or "").strip():
            raise serializers.ValidationError(
                {"address": "Add the shelter address. Volunteers "
                            "need it before they sign up."})
        return attrs

    class Meta:
        model = Shelter
        fields = ["id", "program", "program_slug", "program_name", "name",
                  "slug", "address", "city", "area", "latitude", "longitude",
                  "meals_needed",
                  "contact_name", "contact_phone", "notes",
                  "dropoff_instructions", "is_active",
                  "address_missing", "coordinates_missing",
                  "volunteer_count", "volunteer_count_visible",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "slug", "program_slug", "program_name",
                            "volunteer_count", "volunteer_count_visible",
                            "address_missing", "coordinates_missing",
                            "created_at", "updated_at"]
        extra_kwargs = {"program": {"required": False}}


class PublicShelterSerializer(VolunteerCountMixin,
                              serializers.ModelSerializer):
    """What a signed-in volunteer / public signup sees (no contact
    phone; volunteer_count only for own shelter, else null).
    Address is a public facility address; organizer notes for
    volunteers are signed-in only, empty when not signed in."""

    notes = serializers.SerializerMethodField()
    address_missing = serializers.SerializerMethodField()

    def get_notes(self, obj) -> str:
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return obj.notes or ""
        return ""

    def get_address_missing(self, obj) -> bool:
        return bool(obj.is_active and not (obj.address or "").strip())

    class Meta:
        model = Shelter
        fields = ["id", "program", "name", "slug", "address", "city", "area",
                  "latitude", "longitude", "notes", "address_missing",
                  "meals_needed", "is_active",
                  "volunteer_count", "volunteer_count_visible"]
        read_only_fields = fields


def is_main_shelter_mapping(obj) -> bool:
    """Deprecated: there is no main shelter any more. Kept one
    release, always False, so old clients reading is_main_shelter /
    is_main see a plain value instead of a missing field."""
    return False


class ShelterVolunteerSerializer(serializers.ModelSerializer):
    """Coordinator/supervisor view of a shelter-volunteer mapping.
    Family contact phone is included: coordinators need it to run
    shifts, and this serializer is only used behind coordinator /
    supervisor / self checks (never public lists)."""

    family_name = serializers.CharField(source="family.name", read_only=True)
    primary_phone = serializers.SerializerMethodField()
    shelter_name = serializers.CharField(source="shelter.name", read_only=True)
    # Assign-time fairness vs this shelter (last served / 12m /
    # mapped_here).
    fairness = serializers.SerializerMethodField()
    # Deprecated main-shelter fields, one release: always False.
    preferred = serializers.SerializerMethodField()
    is_main_shelter = serializers.SerializerMethodField()
    is_main = serializers.SerializerMethodField()

    def get_preferred(self, obj) -> bool:
        return False

    class Meta:
        model = ShelterVolunteer
        fields = ["id", "shelter", "shelter_name", "family", "family_name",
                  "primary_phone", "eligible", "preferred",
                  "is_main_shelter", "is_main", "fairness",
                  "is_active", "source", "notes", "created_at", "updated_at"]
        read_only_fields = ["id", "shelter", "shelter_name", "family_name",
                            "primary_phone", "fairness", "preferred",
                            "is_main_shelter", "is_main", "source",
                            "created_at", "updated_at"]

    def get_is_main_shelter(self, obj) -> bool:
        return is_main_shelter_mapping(obj)

    def get_is_main(self, obj) -> bool:
        return is_main_shelter_mapping(obj)

    def get_fairness(self, obj) -> dict:
        from apps.shifts.fairness import fairness_from_context

        return fairness_from_context(self, obj.family, obj.shelter)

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
    # Own shelter (actively mapped): count visible. Left shelter:
    # hidden again (null), same own/hidden rule as shelter rows.
    volunteer_count = serializers.SerializerMethodField()
    volunteer_count_visible = serializers.BooleanField(
        source="is_active", read_only=True)
    # Deprecated main-shelter fields, one release: always False.
    preferred = serializers.SerializerMethodField()
    is_main_shelter = serializers.SerializerMethodField()
    is_main = serializers.SerializerMethodField()

    def get_preferred(self, obj) -> bool:
        return False

    class Meta:
        model = ShelterVolunteer
        fields = ["id", "family_id", "shelter_id", "shelter_name",
                  "shelter_slug", "shelter_city", "shelter_area",
                  "program_id", "program_slug", "program_name",
                  "joined", "eligible", "preferred", "is_main_shelter",
                  "is_main", "is_active",
                  "volunteer_count", "volunteer_count_visible",
                  "source", "created_at", "updated_at"]
        read_only_fields = fields

    def get_is_main_shelter(self, obj) -> bool:
        return is_main_shelter_mapping(obj)

    def get_is_main(self, obj) -> bool:
        return is_main_shelter_mapping(obj)

    def get_volunteer_count(self, obj) -> int | None:
        if not obj.is_active:
            return None
        bulk = self.context.get("volunteer_counts") or {}
        if obj.shelter_id in bulk:
            return bulk[obj.shelter_id]
        return obj.shelter.volunteer_mappings.filter(
            is_active=True, eligible=True).count()
