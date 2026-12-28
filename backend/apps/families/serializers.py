"""Privacy-first serializers.

- Own family (or organizer): full member detail incl. phone.
  Date of birth and FB/IG usernames are not collected.
- Any other volunteer: family name + area only. Never home
  address or phone (except the Signup-team host contact in
  delivery details, unless that member hid their number).
  Children under 18 get no extra exposure anywhere.

Errors are written for people, per field: the app shows each message
next to the field it belongs to, so no raw choice/enum text leaks.
"""
from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator

from .models import Consent, Family, FamilyMember

# What people actually type (the old form even suggested "Spouse,
# Daughter, Son") mapped to the stored choice. Case-insensitive.
RELATIONSHIP_ALIASES = {
    "self": "self", "me": "self", "myself": "self",
    "spouse": "spouse", "partner": "spouse", "wife": "spouse",
    "husband": "spouse", "spouse / partner": "spouse",
    "child": "child", "daughter": "child", "son": "child",
    "kid": "child", "children": "child",
    "parent": "parent", "mother": "parent", "father": "parent",
    "mom": "parent", "dad": "parent", "mum": "parent",
    "sibling": "sibling", "brother": "sibling", "sister": "sibling",
    "other": "other", "friend": "other", "relative": "other",
    "family": "other",
}


class ConsentSerializer(serializers.ModelSerializer):
    kind = serializers.CharField(
        error_messages={"required": "Choose what this permission is for.",
                        "blank": "Choose what this permission is for."})

    class Meta:
        model = Consent
        fields = ["id", "kind", "granted", "updated_at"]
        read_only_fields = ["id", "updated_at"]

    def validate_kind(self, value):
        kind = str(value).strip().lower()
        if kind not in Consent.Kind.values:
            raise serializers.ValidationError(
                "Choose one of: hide my number from other volunteers "
                "in my Signups, or do not tag me in thank-you posts.")
        return kind


class FamilyMemberSerializer(serializers.ModelSerializer):
    """Full detail — only ever used for your own family / organizers."""

    is_minor = serializers.ReadOnlyField()
    profile_complete = serializers.ReadOnlyField()
    consents = ConsentSerializer(many=True, read_only=True)
    avatar_url = serializers.SerializerMethodField()
    # Declared explicitly: the model defaults made phone required in
    # DRF even though it is labelled optional in the app, so a spouse
    # or child without a phone could not be added at all.
    name = serializers.CharField(
        max_length=120,
        error_messages={"required": "Please enter their name.",
                        "blank": "Please enter their name."})
    relationship = serializers.CharField(
        required=False, allow_blank=True, allow_null=True)
    phone = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=20,
        error_messages={"max_length": "That phone number looks too long. "
                                     "Check it and try again."})
    whatsapp_id = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=120)
    is_minor_override = serializers.BooleanField(
        required=False, allow_null=True)

    def validate_relationship(self, value):
        text = str(value or "").strip().lower()
        if not text:
            # Adding a member without picking: "other", never "self"
            # (self is the person who registered the family).
            return FamilyMember.Relationship.OTHER
        mapped = RELATIONSHIP_ALIASES.get(text)
        if mapped is None:
            raise serializers.ValidationError(
                "Please choose how they are related to you: Spouse, "
                "Child, Parent, or Other.")
        return mapped

    def validate_name(self, value):
        from apps.core.utils import is_placeholder_person_name

        name = str(value or "").strip()
        if is_placeholder_person_name(name):
            raise serializers.ValidationError(
                "Please enter their real name (not \"Me\").")
        return name

    def validate_phone(self, value):
        from apps.core.utils import normalize_phone
        return normalize_phone(value) if str(value or "").strip() else ""

    def validate_whatsapp_id(self, value):
        return str(value or "").strip()

    def validate(self, attrs):
        minor_flag = attrs.get(
            "is_minor_override",
            getattr(self.instance, "is_minor_override", None))
        is_child = bool(minor_flag)
        if is_child:
            # Children under 18: no phone or username is stored,
            # whatever was sent.
            attrs["whatsapp_id"] = ""
            attrs["phone"] = ""
            attrs["phone_verified"] = False
        return attrs

    class Meta:
        model = FamilyMember
        fields = ["id", "family", "name", "relationship", "phone", "phone_verified",
                  "whatsapp_id",
                  "profile_details_source",
                  "is_primary", "is_minor", "is_minor_override",
                  "profile_complete", "consents", "avatar_url",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "family", "phone_verified",
                            "profile_details_source", "avatar_url",
                            "created_at", "updated_at"]

    def get_avatar_url(self, obj) -> str | None:
        # Adult member's own upload for the family-member bubble.
        # Minors never have/show a picture.
        if obj.is_minor:
            return None
        from apps.core.utils import adult_avatar_url
        return adult_avatar_url(getattr(obj, "user", None))


class PublicFamilySerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    """Safe view for other volunteers: no address/phone, ever."""

    member_count = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = Family
        fields = ["id", "name", "member_count", "avatar_url"]
        read_only_fields = fields

    def get_avatar_url(self, obj) -> str | None:
        """Family bubble: primary adult's upload preferred, else
        any adult member's. Shown beside the family to signed-in
        volunteers (Signups, feed, lists); minors never contribute;
        with none the app renders the character placeholder."""
        from apps.core.utils import family_avatar_url
        return family_avatar_url(obj)

    def get_name(self, obj) -> str:
        from apps.core.utils import display_name
        return display_name(obj.name)

    def get_member_count(self, obj) -> int:
        cached = getattr(obj, "_prefetched_objects_cache", {}).get("members")
        return len(cached) if cached is not None else obj.members.count()


class FamilySerializer(serializers.ModelSerializer):
    """Own-family view. Address is included only for the family/organizer."""

    members = FamilyMemberSerializer(many=True, read_only=True)
    needs_family_name = serializers.SerializerMethodField()
    # Mapped shelters (nearby set) + auto-scheduling state,
    # read-only here. main_shelter_id/name and preferred_shelter
    # stay one release as deprecated nulls: no main shelter.
    mapped_shelter_ids = serializers.SerializerMethodField()
    mapped_shelter_names = serializers.SerializerMethodField()
    main_shelter_id = serializers.SerializerMethodField()
    main_shelter_name = serializers.SerializerMethodField()
    preferred_shelter = serializers.SerializerMethodField()
    auto_scheduling = serializers.SerializerMethodField()
    name = serializers.CharField(
        max_length=160,
        error_messages={"required": "Please enter your family name.",
                        "blank": "Please enter your family name."})

    def get_needs_family_name(self, obj) -> bool:
        from apps.core.utils import is_placeholder_family_name

        return is_placeholder_family_name(obj.name)

    def _auto_payload(self, obj):
        cache = getattr(self, "_auto_cache", None)
        if cache is None:
            cache = self._auto_cache = {}
        if obj.pk not in cache:
            from apps.programs.models import ProgramMembership
            from apps.shifts.services import auto_scheduling_payload

            # The family's first active program membership.
            membership = obj.program_memberships.filter(
                status=ProgramMembership.Status.ACTIVE
            ).select_related("program").order_by(
                "created_at").first()
            program = membership.program if membership else None
            cache[obj.pk] = (auto_scheduling_payload(program, obj)
                             if program is not None else None)
        return cache[obj.pk]

    def get_mapped_shelter_ids(self, obj) -> list:
        auto = self._auto_payload(obj)
        return auto["mapped_shelter_ids"] if auto is not None else []

    def get_mapped_shelter_names(self, obj) -> list:
        auto = self._auto_payload(obj)
        return auto["mapped_shelter_names"] if auto is not None else []

    def get_main_shelter_id(self, obj) -> str | None:
        return None  # deprecated, one release

    def get_main_shelter_name(self, obj) -> str | None:
        return None  # deprecated, one release

    def get_preferred_shelter(self, obj) -> str | None:
        return None  # deprecated, one release

    def get_auto_scheduling(self, obj) -> dict | None:
        return self._auto_payload(obj)

    def validate(self, attrs):
        payment_fields = {"zelle_handle", "venmo_handle",
                          "paypal_handle", "payment_display_name"}
        if payment_fields & set(attrs):
            request = self.context.get("request")
            user = getattr(request, "user", None)
            own = get_user_family(user)
            allowed = bool(user and (
                is_coordinator(user)
                or self.instance is None
                or (own and own.id == self.instance.id)))
            if not allowed:
                raise serializers.ValidationError(
                    "Only your own family can set payment details.")
            for field in payment_fields & set(attrs):
                attrs[field] = " ".join(
                    str(attrs[field] or "").split())[:160]
        if "home_zip" in attrs:
            z = "".join(c for c in str(attrs["home_zip"] or "")
                        if c.isdigit())
            if z and len(z) != 5:
                raise serializers.ValidationError(
                    {"home_zip": "Enter a 5-digit ZIP code."})
            attrs["home_zip"] = z
        return attrs

    def validate_name(self, value):
        from apps.core.utils import is_placeholder_family_name

        name = str(value or "").strip()
        if is_placeholder_family_name(name):
            raise serializers.ValidationError(
                "Please enter your real family name (for example "
                "\"Sharma family\"), so thank-you posts do not say "
                "\"My family\".")
        return name

    class Meta:
        model = Family
        fields = ["id", "name", "needs_family_name", "home_address",
                  "zelle_handle", "venmo_handle", "paypal_handle",
                  "payment_display_name",
                  "home_zip", "preferred_shelter",
                  "mapped_shelter_ids", "mapped_shelter_names",
                  "main_shelter_id", "main_shelter_name",
                  "auto_scheduling",
                  "target_services_per_year", "is_demo", "is_active", "members",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "needs_family_name", "is_demo",
                            "preferred_shelter",
                            "mapped_shelter_ids", "mapped_shelter_names",
                            "main_shelter_id", "main_shelter_name",
                            "auto_scheduling",
                            "created_at", "updated_at"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        own = get_user_family(user)
        if not (user and (is_coordinator(user) or (own and own.id == instance.id))):
            # Payment handles: own family + organizers only here;
            # on a Signup, team+organizers via ShiftSerializer.
            for field in ("zelle_handle", "venmo_handle",
                          "paypal_handle", "payment_display_name"):
                data.pop(field, None)
            data.pop("home_address", None)
            data.pop("home_zip", None)
            data.pop("auto_scheduling", None)
            data.pop("mapped_shelter_ids", None)
            data.pop("mapped_shelter_names", None)
            data["members"] = []
        return data
