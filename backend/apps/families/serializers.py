"""Privacy-first serializers.

- Own family (or organizer): full member detail incl. date of
  birth and phone. FB/IG usernames are no longer collected.
- Any other volunteer: family name + area only. Never date of birth,
  usernames, home address, or phone. Children under 18 get no extra
  exposure anywhere.

Errors are written for people, per field: the app shows each message
next to the field it belongs to, so no raw choice/enum text leaks.
"""
from django.utils import timezone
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
                "Choose one of: birthday wishes, tagging in thank-you "
                "posts, using a photo in thank-you posts, or sharing a "
                "phone number with the Signup team.")
        return kind


class FamilyMemberSerializer(serializers.ModelSerializer):
    """Full detail — only ever used for your own family / organizers."""

    is_minor = serializers.ReadOnlyField()
    profile_complete = serializers.ReadOnlyField()
    consents = ConsentSerializer(many=True, read_only=True)
    # Declared explicitly: the model defaults made phone required in
    # DRF even though it is labelled optional in the app, so a spouse
    # or child without a phone could not be added at all. Phone,
    # usernames and date of birth are all truly optional: omitted,
    # blank and null are all accepted.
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
    date_of_birth = serializers.DateField(
        required=False, allow_null=True,
        error_messages={"invalid": "Enter the date of birth as "
                                   "YYYY-MM-DD, or leave it blank and "
                                   "finish it later."})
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

    def validate_date_of_birth(self, value):
        if value and value > timezone.localdate():
            raise serializers.ValidationError(
                "That date of birth is in the future. Check it, or "
                "leave it blank and finish it later.")
        return value

    def validate(self, attrs):
        # Children under 18 are kept private: no WhatsApp username
        # is stored for them, whatever was sent.
        dob = attrs.get("date_of_birth",
                        getattr(self.instance, "date_of_birth", None))
        minor_flag = attrs.get(
            "is_minor_override",
            getattr(self.instance, "is_minor_override", None))
        is_child = bool(minor_flag)
        if not is_child and dob:
            today = timezone.localdate()
            age = today.year - dob.year - (
                (today.month, today.day) < (dob.month, dob.day))
            is_child = age < 18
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
                  "date_of_birth", "date_of_birth_verified",
                  "whatsapp_id",
                  "profile_details_source",
                  "is_primary", "is_minor", "is_minor_override",
                  "profile_complete", "consents",
                  "created_at", "updated_at"]
        # Verified flags are set only by the person's own confirmation
        # (confirm-details / self edit), never by a payload flag.
        read_only_fields = ["id", "family", "phone_verified",
                            "date_of_birth_verified",
                            "profile_details_source",
                            "created_at", "updated_at"]


class PublicFamilySerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    """Safe view for other volunteers: no address/phone/DOB, ever."""

    member_count = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = Family
        fields = ["id", "name", "city", "area", "member_count",
                  "avatar_url"]
        read_only_fields = fields

    def get_avatar_url(self, obj) -> str | None:
        """Primary adult's uploaded profile picture, if any.

        Shown beside the family on Signups (host/cook/delivery/
        joiners). Minors never contribute a picture; with none the
        app renders the family's animated character placeholder."""
        from apps.core.utils import public_media_url
        members = obj.members.select_related("user").order_by(
            "-is_primary", "name")
        for member in members:
            if member.is_minor:
                continue
            user = member.user
            if user is not None and user.profile_picture:
                return public_media_url(user.profile_picture.url)
            if member.is_primary:
                break
        return None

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
    # Organizer-set main shelter + auto-scheduling state (read-only
    # here; preferred_shelter stays as the compatible stored field).
    main_shelter_id = serializers.SerializerMethodField()
    main_shelter_name = serializers.SerializerMethodField()
    auto_scheduling = serializers.SerializerMethodField()
    name = serializers.CharField(
        max_length=160,
        error_messages={"required": "Please enter your family name.",
                        "blank": "Please enter your family name."})
    contact_email = serializers.EmailField(
        required=False, allow_blank=True, allow_null=True,
        error_messages={"invalid": "That email address does not look "
                                   "right. Check it, or leave it blank."})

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

            # Main shelter's program wins; otherwise the family's
            # first active program membership.
            program = None
            if obj.preferred_shelter_id:
                program = obj.preferred_shelter.program
            if program is None:
                membership = obj.program_memberships.filter(
                    status=ProgramMembership.Status.ACTIVE
                ).select_related("program").order_by(
                    "created_at").first()
                program = membership.program if membership else None
            cache[obj.pk] = (auto_scheduling_payload(program, obj)
                             if program is not None else None)
        return cache[obj.pk]

    def get_main_shelter_id(self, obj) -> str | None:
        auto = self._auto_payload(obj)
        if auto is not None:
            return auto["main_shelter_id"]
        return (str(obj.preferred_shelter_id)
                if obj.preferred_shelter_id else None)

    def get_main_shelter_name(self, obj) -> str | None:
        auto = self._auto_payload(obj)
        if auto is not None:
            return auto["main_shelter_name"]
        return (obj.preferred_shelter.name
                if obj.preferred_shelter_id else None)

    def get_auto_scheduling(self, obj) -> dict | None:
        return self._auto_payload(obj)

    def validate_name(self, value):
        from apps.core.utils import is_placeholder_family_name

        name = str(value or "").strip()
        if is_placeholder_family_name(name):
            raise serializers.ValidationError(
                "Please enter your real family name (for example "
                "\"Sharma family\"), so thank-you posts do not say "
                "\"My family\".")
        return name

    def validate_contact_email(self, value):
        return str(value or "").strip()

    class Meta:
        model = Family
        fields = ["id", "name", "needs_family_name", "home_address",
                  "contact_email", "city", "area",
                  "preferred_shelter", "main_shelter_id",
                  "main_shelter_name", "auto_scheduling",
                  "target_services_per_year", "is_demo", "is_active", "members",
                  "created_at", "updated_at"]
        # preferred_shelter is the stored organizer-set main
        # shelter: read-only here so a family can never set its
        # own main shelter (organizer-only).
        read_only_fields = ["id", "needs_family_name", "is_demo",
                            "preferred_shelter",
                            "main_shelter_id", "main_shelter_name",
                            "auto_scheduling",
                            "created_at", "updated_at"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        own = get_user_family(user)
        if not (user and (is_coordinator(user) or (own and own.id == instance.id))):
            data.pop("home_address", None)
            data.pop("contact_email", None)
            data.pop("auto_scheduling", None)
            data["members"] = []
        return data
