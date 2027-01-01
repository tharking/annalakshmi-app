from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator

from .models import User


class UserSerializer(serializers.ModelSerializer):
    is_coordinator = serializers.SerializerMethodField()
    is_organizer = serializers.SerializerMethodField()
    family_id = serializers.SerializerMethodField()
    has_family = serializers.SerializerMethodField()
    profile_setup_needed = serializers.SerializerMethodField()
    profile_setup_reasons = serializers.SerializerMethodField()
    programs = serializers.SerializerMethodField()
    supervised_program_slugs = serializers.SerializerMethodField()
    program_roles = serializers.SerializerMethodField()
    volunteer_program_slugs = serializers.SerializerMethodField()
    profile_picture_url = serializers.SerializerMethodField()
    show_test_families_effective = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "phone", "name", "is_staff", "is_coordinator",
                  "is_organizer",
                  "family_id", "has_family", "profile_setup_needed",
                  "profile_setup_reasons", "programs",
                  "supervised_program_slugs", "program_roles",
                  "volunteer_program_slugs", "profile_picture_url",
                  "show_test_families", "show_test_families_effective",
                  "phone_verified_at", "created_at"]
        read_only_fields = fields

    def get_show_test_families_effective(self, obj) -> bool:
        from apps.core.test_families import show_test_data

        return show_test_data(obj)

    def get_profile_picture_url(self, obj) -> str | None:
        # Only ever serialized for the signed-in user themself
        # (auth/me + OTP verify), never in volunteer lists.
        if not obj.profile_picture:
            return None
        from apps.core.utils import public_media_url
        return public_media_url(obj.profile_picture.url)

    def get_is_coordinator(self, obj) -> bool:
        return is_coordinator(obj)

    def get_is_organizer(self, obj) -> bool:
        """Two-level presentation, any program: supervisor or
        coordinator (or admin) presents as an Organizer. Per-program
        display_role is in programs[] / program_roles[]."""
        from apps.programs.permissions import is_organizer

        return is_organizer(obj)

    def get_family_id(self, obj) -> str | None:
        fam = get_user_family(obj)
        return str(fam.id) if fam else None

    def get_has_family(self, obj) -> bool:
        return get_user_family(obj) is not None

    def _profile_setup_reasons(self, obj) -> list:
        """First-login setup prompt for imported/claimed records.

        Imported volunteers/organizers are not users yet: on first
        OTP login they claim their record and should be prompted
        (skippably) to confirm name/family, while history/awards
        are already visible. Privacy opt-outs default OFF, so no
        consent row is a complete answer and never a setup prompt.
        Signup does not map a family to
        a shelter, so no shelter is ever a setup prompt.
        Organizer-only users (no family) never need this.
        """
        import re

        fam = get_user_family(obj)
        if fam is None:
            return []
        reasons = []
        member = getattr(obj, "family_member", None)
        def phone_like(value):
            return bool(value) and bool(
                re.fullmatch(r"[+()\d\s.-]{7,}", value.strip()))
        from apps.core.utils import (
            is_placeholder_family_name,
            is_placeholder_person_name,
        )

        # Auto-created one-person family ("My family" / "Me") or a
        # phone-as-name import: prompt for the real names. This is
        # the placeholder-onboarding gate; Home keeps showing it
        # until a real family name is saved.
        if is_placeholder_family_name(fam.name) or phone_like(fam.name):
            reasons.append("family_name")
        if (member and (phone_like(member.name)
                        or is_placeholder_person_name(member.name))) \
                or is_placeholder_person_name(obj.name):
            reasons.append("name")
        return reasons

    def get_profile_setup_needed(self, obj) -> bool:
        return bool(self._profile_setup_reasons(obj))

    def get_profile_setup_reasons(self, obj) -> list:
        return self._profile_setup_reasons(obj)

    def get_programs(self, obj) -> list:
        from types import SimpleNamespace

        from apps.programs.models import Program
        from apps.programs.permissions import user_program_ids
        from apps.programs.serializers import ProgramSerializer

        ids = user_program_ids(obj)
        qs = Program.objects.filter(is_active=True)
        if ids is not None:
            qs = qs.filter(pk__in=ids)
        # ProgramSerializer resolves my_role/roles/coordinator_shelter_ids
        # from context["request"].user. Pass the real request when it is
        # this user's; otherwise (OTP verify, where request.user is still
        # anonymous, or no context at all) synthesize one for obj so the
        # role fields populate instead of coming back empty.
        request = self.context.get("request")
        request_user = getattr(request, "user", None)
        if request_user is None or not request_user.is_authenticated \
                or request_user.pk != obj.pk:
            request = SimpleNamespace(user=obj)
        return ProgramSerializer(
            qs, many=True, context={"request": request}).data

    def get_supervised_program_slugs(self, obj) -> list:
        from apps.programs.models import ProgramSupervisor

        return list(ProgramSupervisor.objects.filter(user=obj, is_active=True)
                    .values_list("program__slug", flat=True))

    def get_program_roles(self, obj) -> list:
        """Program-first role resolution: roles + coordinator shelter
        ids per accessible program (same person, different roles)."""
        from apps.programs.permissions import user_program_roles

        return user_program_roles(obj)

    def get_volunteer_program_slugs(self, obj) -> list:
        """Programs where this user is explicitly a volunteer (family
        membership). Empty for a supervisor/coordinator-only user."""
        return [entry["program_slug"] for entry in self.get_program_roles(obj)
                if entry["is_volunteer"]]


class ClaimConflictSerializer(serializers.Serializer):
    """Supervisor/admin view of a claim conflict. Shows what is needed
    to resolve it (phone, involved families, whether a record already
    has a login) without exposing the other login's phone or any
    DOB/social/address data."""

    id = serializers.UUIDField(read_only=True)
    phone = serializers.CharField(read_only=True)
    kind = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    detail = serializers.CharField(read_only=True)
    user_id = serializers.SerializerMethodField()
    user_name = serializers.SerializerMethodField()
    programs = serializers.SerializerMethodField()
    families = serializers.SerializerMethodField()
    resolution_note = serializers.CharField(read_only=True)
    resolved_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    def get_user_id(self, obj) -> str | None:
        return str(obj.user_id) if obj.user_id else None

    def get_user_name(self, obj) -> str:
        return obj.user.name if obj.user_id else ""

    def get_programs(self, obj) -> list:
        return [{"id": str(p.id), "slug": p.slug, "name": p.name}
                for p in obj.programs.all()]

    def get_families(self, obj) -> list:
        return [{
            "family_id": str(m.family_id), "family_name": m.family.name,
            "member_id": str(m.id), "member_name": m.name,
            "is_primary": m.is_primary, "has_login": m.user_id is not None,
        } for m in obj.members.select_related("family").all()]


class ClaimEventSerializer(serializers.Serializer):
    """Supervisor view of a volunteer-record claim: who claimed what,
    name-mismatch / sensitive-history flags, review state. No DOB,
    social IDs, address, or history contents."""

    id = serializers.UUIDField(read_only=True)
    phone = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    signup_name = serializers.CharField(read_only=True)
    record_name = serializers.CharField(read_only=True)
    name_mismatch = serializers.BooleanField(read_only=True)
    has_sensitive_history = serializers.BooleanField(read_only=True)
    needs_review = serializers.BooleanField(read_only=True)
    family_id = serializers.SerializerMethodField()
    family_name = serializers.SerializerMethodField()
    member_id = serializers.SerializerMethodField()
    user_id = serializers.SerializerMethodField()
    user_name = serializers.SerializerMethodField()
    programs = serializers.SerializerMethodField()
    review_note = serializers.CharField(read_only=True)
    reviewed_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)

    def get_family_id(self, obj) -> str | None:
        return str(obj.family_id) if obj.family_id else None

    def get_family_name(self, obj) -> str:
        return obj.family.name if obj.family_id else ""

    def get_member_id(self, obj) -> str | None:
        return str(obj.member_id) if obj.member_id else None

    def get_user_id(self, obj) -> str | None:
        return str(obj.user_id) if obj.user_id else None

    def get_user_name(self, obj) -> str:
        return obj.user.name if obj.user_id else ""

    def get_programs(self, obj) -> list:
        return [{"id": str(p.id), "slug": p.slug, "name": p.name}
                for p in obj.programs.all()]
