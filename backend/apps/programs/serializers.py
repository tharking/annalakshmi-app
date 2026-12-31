from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.families.serializers import PublicFamilySerializer
from apps.shelters.serializers import PublicShelterSerializer

from .models import (
    SECRET_FIELDS,
    ChannelConfigAuditLog,
    DuplicatePhoneReview,
    Program,
    ProgramChannelConfig,
    ProgramMembership,
    ProgramSupervisor,
)
from .secrets import mask_secret


class ProgramSerializer(serializers.ModelSerializer):
    signup_url = serializers.SerializerMethodField()
    shelter_count = serializers.SerializerMethodField()
    member_family_count = serializers.SerializerMethodField()
    volunteer_count = serializers.SerializerMethodField()
    volunteer_count_visible = serializers.SerializerMethodField()
    my_role = serializers.SerializerMethodField()
    roles = serializers.SerializerMethodField()
    coordinator_shelter_ids = serializers.SerializerMethodField()
    # Two-level presentation: Organizer (supervisor/coordinator/
    # admin) vs Volunteer. Label from these, never from my_role.
    display_role = serializers.SerializerMethodField()
    display_role_label = serializers.SerializerMethodField()
    is_organizer = serializers.SerializerMethodField()
    can_manage_setup = serializers.SerializerMethodField()
    organizer_shelter_ids = serializers.SerializerMethodField()

    class Meta:
        model = Program
        fields = ["id", "name", "slug", "description", "city", "region",
                  "brand_name", "tagline", "logo_url", "is_active",
                  "auto_scheduling_enabled", "test_phone_numbers",
                  "is_default", "signup_url", "shelter_count",
                  "member_family_count", "volunteer_count",
                  "volunteer_count_visible", "my_role", "roles",
                  "coordinator_shelter_ids", "display_role",
                  "display_role_label", "is_organizer",
                  "can_manage_setup", "organizer_shelter_ids",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "is_default", "signup_url", "shelter_count",
                            "member_family_count", "volunteer_count",
                            "volunteer_count_visible", "my_role", "roles",
                            "coordinator_shelter_ids", "display_role",
                            "display_role_label", "is_organizer",
                            "can_manage_setup", "organizer_shelter_ids",
                            "created_at", "updated_at"]

    def get_signup_url(self, obj) -> str:
        return obj.signup_url()

    def get_shelter_count(self, obj) -> int:
        return obj.shelters.filter(is_active=True).count()

    def get_volunteer_count_visible(self, obj) -> bool:
        # Own/hidden: volunteer roster size is shown only to people
        # with a role in THIS program (organizer or volunteer).
        # Anonymous signup / other programs: hidden (null count).
        return bool(self._role_info(obj)["roles"])

    def get_member_family_count(self, obj) -> int | None:
        if not self.get_volunteer_count_visible(obj):
            return None
        return obj.memberships.filter(
            status=ProgramMembership.Status.ACTIVE).count()

    def get_volunteer_count(self, obj) -> int | None:
        """Alias of member_family_count (active volunteer families)."""
        return self.get_member_family_count(obj)

    def _role_info(self, obj):
        # Cached per program: eight role fields read this per row.
        cache = getattr(self, "_role_info_cache", None)
        if cache is None:
            cache = self._role_info_cache = {}
        if obj.pk in cache:
            return cache[obj.pk]
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            info = {"roles": [], "coordinator_shelter_ids": [],
                    "display_role": None, "display_role_label": None,
                    "is_organizer": False, "can_manage_setup": False,
                    "organizer_shelter_ids": []}
        else:
            from .permissions import roles_for_program

            info = roles_for_program(user, obj)
        cache[obj.pk] = info
        return info

    def get_my_role(self, obj) -> str | None:
        roles = self._role_info(obj)["roles"]
        return roles[0] if roles else None

    def get_roles(self, obj) -> list:
        """Every role held in this program, highest first."""
        return self._role_info(obj)["roles"]

    def get_coordinator_shelter_ids(self, obj) -> list:
        return self._role_info(obj)["coordinator_shelter_ids"]

    def get_display_role(self, obj) -> str | None:
        return self._role_info(obj)["display_role"]

    def get_display_role_label(self, obj) -> str | None:
        return self._role_info(obj)["display_role_label"]

    def get_is_organizer(self, obj) -> bool:
        return self._role_info(obj)["is_organizer"]

    def get_can_manage_setup(self, obj) -> bool:
        return self._role_info(obj)["can_manage_setup"]

    def get_organizer_shelter_ids(self, obj) -> list:
        return self._role_info(obj)["organizer_shelter_ids"]


class PublicProgramSerializer(serializers.ModelSerializer):
    """Signup-link view: branding + shelters, no private data."""

    shelters = serializers.SerializerMethodField()
    signup_url = serializers.SerializerMethodField()

    class Meta:
        model = Program
        fields = ["id", "name", "slug", "description", "city", "region",
                  "brand_name", "tagline", "logo_url", "signup_url", "shelters"]
        read_only_fields = fields

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_shelters(self, obj):
        return PublicShelterSerializer(
            obj.shelters.filter(is_active=True), many=True).data

    def get_signup_url(self, obj) -> str:
        return obj.signup_url()


class ProgramMembershipSerializer(serializers.ModelSerializer):
    """Privacy-safe volunteer row for supervisor AND coordinator lists.

    Family is the public view (id/name/member_count): never
    phone, DOB, social IDs, or home address. Coordinators who
    need a phone for their own shelter get it from that shelter's
    volunteer-mapping endpoint, not this program-wide list.
    """

    family = PublicFamilySerializer(read_only=True)
    family_id = serializers.UUIDField(source="family.id", read_only=True)
    family_name = serializers.CharField(source="family.name", read_only=True)
    program_slug = serializers.CharField(source="program.slug", read_only=True)
    membership_status = serializers.CharField(source="status", read_only=True)
    shelter_mappings = serializers.SerializerMethodField()
    # Assign-time fairness: last served / services 12m /
    # mapped_here vs ?shelter=<id> on the members list when given
    # (false for the program-wide pool).
    fairness = serializers.SerializerMethodField()
    member_names = serializers.SerializerMethodField()
    past_cook_photos = serializers.SerializerMethodField()
    whatsapp_opt_in_status = serializers.SerializerMethodField()
    whatsapp_scheduling_mode = serializers.SerializerMethodField()
    # Auto-scheduling: mode + mapped shelters (nearby set, no main
    # shelter), the Signup currently offered, and the last-service
    # date (no eligibility wait). Visible to organizers on the
    # members list and to the volunteer on their own join response.
    # main_shelter_id/name stay one release as deprecated nulls.
    auto_scheduling = serializers.SerializerMethodField()
    mapped_shelter_ids = serializers.SerializerMethodField()
    mapped_shelter_names = serializers.SerializerMethodField()
    main_shelter_id = serializers.SerializerMethodField()
    main_shelter_name = serializers.SerializerMethodField()
    offered_sunday = serializers.SerializerMethodField()
    last_successful_cooking_party_date = \
        serializers.SerializerMethodField()
    auto_scheduling_eligible_from = serializers.SerializerMethodField()
    eligible_from = serializers.SerializerMethodField()
    member_phones = serializers.SerializerMethodField()
    is_organizer = serializers.SerializerMethodField()
    auto_scheduling_on = serializers.SerializerMethodField()
    auto_scheduling_requested = serializers.SerializerMethodField()
    pending_invite_count = serializers.SerializerMethodField()
    is_blocked = serializers.SerializerMethodField()

    class Meta:
        model = ProgramMembership
        fields = ["id", "program", "program_slug", "family", "family_id",
                  "family_name", "role", "status", "membership_status",
                  "shelter_mappings", "fairness", "member_names",
                  "past_cook_photos",
                  "whatsapp_opt_in_status",
                  "whatsapp_scheduling_mode", "auto_scheduling",
                  "mapped_shelter_ids", "mapped_shelter_names",
                  "main_shelter_id", "main_shelter_name",
                  "offered_sunday",
                  "last_successful_cooking_party_date",
                  "auto_scheduling_eligible_from", "eligible_from",
                  "member_phones", "is_organizer",
                  "auto_scheduling_on", "auto_scheduling_requested",
                  "pending_invite_count", "is_blocked",
                  "joined_via", "created_at", "updated_at"]
        read_only_fields = fields

    def get_member_phones(self, obj) -> list:
        # Phone search is for organizers with setup access only;
        # shelter organizers get names, never phone numbers.
        if not self.context.get("include_member_phones"):
            return []
        cached = getattr(obj.family, "_prefetched_objects_cache", {}).get(
            "members")
        members = cached if cached is not None else obj.family.members.all()
        return [m.phone for m in members if m.phone]

    def get_is_organizer(self, obj) -> bool:
        cached = self.context.get("organizer_family_ids")
        if cached is not None:
            return obj.family_id in cached
        from apps.shelters.models import CoordinatorAssignment
        user_ids = [m.user_id for m in obj.family.members.all()
                    if m.user_id]
        if not user_ids:
            return False
        return bool(
            ProgramSupervisor.objects.filter(
                program=obj.program, user_id__in=user_ids,
                is_active=True).exists()
            or CoordinatorAssignment.objects.filter(
                shelter__program=obj.program, user_id__in=user_ids,
                is_active=True).exists())

    def get_auto_scheduling_on(self, obj) -> bool:
        record = self._opt_in_record(obj)
        return bool(record and record.auto_scheduling_enabled
                    and not record.auto_scheduling_opted_out)

    def get_auto_scheduling_requested(self, obj) -> bool:
        record = self._opt_in_record(obj)
        return bool(record and record.auto_scheduling_requested_at
                    and not record.auto_scheduling_enabled)

    def get_pending_invite_count(self, obj) -> int:
        """Live Signup invites (any source) waiting on this family."""
        bulk = self.context.get("pending_invite_count_by_family")
        if bulk is not None:
            return bulk.get(obj.family_id, 0)
        from django.utils import timezone

        from apps.shifts.models import ShiftOffer

        return ShiftOffer.objects.filter(
            family=obj.family, status=ShiftOffer.Status.OFFERED,
            shift__shelter__program=obj.program,
            shift__date__gte=timezone.localdate()).count()

    def get_is_blocked(self, obj) -> bool:
        bulk = self.context.get("blocked_family_ids")
        if bulk is not None:
            return obj.family_id in bulk
        from .access import family_blocked

        return family_blocked(obj.program, obj.family)

    def get_member_names(self, obj) -> list:
        # Names only for the volunteer list row; phone-like or
        # placeholder names never publish.
        from apps.core.utils import display_name, is_placeholder_person_name

        cached = getattr(obj.family, "_prefetched_objects_cache", {}).get(
            "members")
        members = cached if cached is not None else obj.family.members.all()
        names = []
        for member in members:
            if member.is_minor:
                continue  # minors are never listed by name
            # No fallback: a phone-as-name member has no name to
            # show or search, not a shared "Volunteer family" label
            # (that made 175 staging families match one search).
            name = display_name(member.name, fallback="")
            if name and not is_placeholder_person_name(name) \
                    and name not in names:
                names.append(name)
        return names

    def get_past_cook_photos(self, obj) -> list:
        bulk = self.context.get("past_cook_photos_by_family")
        if bulk is not None:
            return bulk.get(obj.family_id, [])
        from .services import past_cook_photos_by_family

        return past_cook_photos_by_family(
            obj.program, [obj.family_id])[obj.family_id]

    def get_fairness(self, obj) -> dict:
        from apps.shifts.fairness import fairness_from_context

        return fairness_from_context(
            self, obj.family, self.context.get("fairness_shelter"))

    def _opt_in_record(self, obj):
        # Prefetched in list views; avoids 2 payload builds (each with
        # several queries) per row at 400+ volunteers.
        cache = getattr(self, "_opt_in_cache", None)
        if cache is None:
            cache = self._opt_in_cache = {}
        if obj.pk not in cache:
            records = getattr(obj.family, "_prefetched_objects_cache", {}).get(
                "whatsapp_opt_ins")
            if records is not None:
                cache[obj.pk] = next(
                    (r for r in records if r.program_id == obj.program_id), None)
            else:
                from apps.communications.optin import get_opt_in
                cache[obj.pk] = get_opt_in(obj.program, obj.family)
        return cache[obj.pk]

    def get_whatsapp_opt_in_status(self, obj) -> str:
        record = self._opt_in_record(obj)
        if record is not None:
            return record.status
        members = getattr(obj.family, "_prefetched_objects_cache", {}).get("members")
        if members is not None:
            return "confirmed" if any(m.user_id for m in members) else "unknown"
        from apps.communications.optin import family_has_login
        return "confirmed" if family_has_login(obj.family) else "unknown"

    def get_whatsapp_scheduling_mode(self, obj) -> str:
        record = self._opt_in_record(obj)
        # Off by default: auto only when an organizer enabled it.
        return ("auto" if record and record.auto_scheduling_enabled
                and not record.auto_scheduling_opted_out
                else "manual_only")

    def _auto_payload(self, obj):
        cache = getattr(self, "_auto_cache", None)
        if cache is None:
            cache = self._auto_cache = {}
        if obj.pk not in cache:
            from apps.shifts.services import (
                auto_scheduling_payload,
                last_successful_cooking_party_date,
                pending_offer_for_family,
            )

            # List views pass bulk eligibility / pending-offer maps
            # in context so 400 rows do not query per family; a
            # missing key there means "none", while no map at all
            # (single join response) computes directly.
            if "auto_eligibility_by_family" in self.context:
                last_date = (self.context[
                    "auto_eligibility_by_family"] or {}).get(obj.family_id)
            else:
                last_date = last_successful_cooking_party_date(
                    obj.program, obj.family)
            if "auto_offered_by_family" in self.context:
                offered_offer = (self.context[
                    "auto_offered_by_family"] or {}).get(obj.family_id)
            else:
                offered_offer = pending_offer_for_family(
                    obj.program, obj.family)
            cache[obj.pk] = auto_scheduling_payload(
                obj.program, obj.family, last_date=last_date,
                offered_offer=offered_offer)
        return cache[obj.pk]

    def get_auto_scheduling(self, obj) -> dict:
        return self._auto_payload(obj)

    def get_mapped_shelter_ids(self, obj) -> list:
        return self._auto_payload(obj)["mapped_shelter_ids"]

    def get_mapped_shelter_names(self, obj) -> list:
        return self._auto_payload(obj)["mapped_shelter_names"]

    def get_main_shelter_id(self, obj) -> str | None:
        return None  # deprecated, one release

    def get_main_shelter_name(self, obj) -> str | None:
        return None  # deprecated, one release

    def get_offered_sunday(self, obj) -> dict | None:
        return self._auto_payload(obj)["offered_sunday"]

    def get_last_successful_cooking_party_date(self, obj) -> str | None:
        return self._auto_payload(
            obj)["last_successful_cooking_party_date"]

    def get_auto_scheduling_eligible_from(self, obj) -> str | None:
        return self._auto_payload(obj)["auto_scheduling_eligible_from"]

    def get_eligible_from(self, obj) -> str | None:
        return self._auto_payload(obj)["eligible_from"]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_shelter_mappings(self, obj) -> list:
        """This family's shelter mappings within this program only
        (inactive/left rows included, flagged by is_active; coordinator
        notes are not exposed here)."""
        return [{
            "id": str(m.id),
            "shelter_id": str(m.shelter_id),
            "shelter_name": m.shelter.name,
            "shelter_slug": m.shelter.slug,
            "eligible": m.eligible,
            # Deprecated main-shelter fields, one release.
            "preferred": False,
            "is_main_shelter": False,
            "is_main": False,
            "is_active": m.is_active,
            "source": m.source,
        } for m in obj.family.shelter_mappings.all()
            if m.shelter.program_id == obj.program_id]


class ProgramSupervisorSerializer(serializers.ModelSerializer):
    user_phone = serializers.CharField(source="user.phone", read_only=True)
    user_name = serializers.CharField(source="user.name", read_only=True)

    class Meta:
        model = ProgramSupervisor
        fields = ["id", "program", "user", "user_phone", "user_name",
                  "is_active", "created_at", "updated_at"]
        read_only_fields = fields


class ChannelConfigSerializer(serializers.ModelSerializer):
    """Supervisor channel settings. Secrets are write-only: responses
    carry only <field>_configured and <field>_masked, never values."""

    program_slug = serializers.CharField(source="program.slug", read_only=True)
    last_updated_by_phone = serializers.CharField(
        source="last_updated_by.phone", read_only=True, default=None)

    class Meta:
        model = ProgramChannelConfig
        fields = [
            "id", "program", "program_slug",
            "whatsapp_enabled", "whatsapp_phone_number_id",
            "whatsapp_business_account_id", "whatsapp_display_number",
            "whatsapp_api_version", "whatsapp_template_language",
            "whatsapp_otp_template", "whatsapp_offer_template",
            "whatsapp_signup_invite_template",
            "whatsapp_confirmed_template", "whatsapp_reminder_1month_template",
            "whatsapp_reminder_1week_template", "whatsapp_recognition_template",
            "whatsapp_family_invite_template",
            "whatsapp_family_join_request_template",
            "whatsapp_intro_template",
            "whatsapp_service_completed_template",
            "whatsapp_replacement_template",
            "whatsapp_signup_update_template",
            "whatsapp_organizer_alert_template",
            "whatsapp_account_update_template",
            "whatsapp_family_join_decision_template",
            "whatsapp_signup_pics_needed_template",
            "whatsapp_opt_in_strictness", "whatsapp_trial_batch_size",
            "whatsapp_trial_opt_out_threshold_percent",
            "whatsapp_trial_observation_hours",
            "whatsapp_trial_block_report_threshold_count",
            "whatsapp_trial_opt_out_threshold_count",
            "whatsapp_trial_invalid_threshold_count",
            "facebook_enabled", "facebook_page_id", "facebook_handle",
            "instagram_enabled", "instagram_business_account_id",
            "instagram_handle", "posting_mode",
            "last_updated_by", "last_updated_by_phone",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "program", "program_slug", "last_updated_by",
                            "last_updated_by_phone", "created_at", "updated_at"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field in SECRET_FIELDS:
            data[f"{field}_configured"] = instance.secret_configured(field)
            data[f"{field}_masked"] = mask_secret(instance.get_secret(field))
        return data


class ChannelConfigAuditSerializer(serializers.ModelSerializer):
    changed_by_phone = serializers.CharField(
        source="changed_by.phone", read_only=True, default=None)

    class Meta:
        model = ChannelConfigAuditLog
        fields = ["id", "program", "changed_by", "changed_by_phone",
                  "changed_fields", "created_at"]
        read_only_fields = fields


class DuplicatePhoneReviewSerializer(serializers.ModelSerializer):
    """Supervisor merge-review row: the uploaded row vs the family
    that already owns the phone (name only, no DOB/social/address)."""

    program_slug = serializers.CharField(source="program.slug", read_only=True)
    existing_family_name = serializers.SerializerMethodField()
    incoming_shelter_name = serializers.SerializerMethodField()
    uploaded_by_phone = serializers.CharField(
        source="uploaded_by.phone", read_only=True, default=None)
    resolved_by_phone = serializers.CharField(
        source="resolved_by.phone", read_only=True, default=None)

    class Meta:
        model = DuplicatePhoneReview
        fields = ["id", "program", "program_slug", "phone", "reason",
                  "status", "incoming_name", "incoming_family_name",
                  "incoming_shelter",
                  "incoming_shelter_name", "opt_in_basis",
                  "existing_family", "existing_family_name",
                  "existing_member", "uploaded_by_phone",
                  "resolution_action", "resolved_family",
                  "resolved_by_phone", "resolved_at", "resolution_note",
                  "created_at", "updated_at"]
        read_only_fields = fields

    def get_existing_family_name(self, obj) -> str:
        return obj.existing_family.name if obj.existing_family_id else ""

    def get_incoming_shelter_name(self, obj) -> str:
        return obj.incoming_shelter.name if obj.incoming_shelter_id else ""


class WhatsAppSendBatchSerializer(serializers.Serializer):
    """Staged trial-batch status + metrics for supervisors."""

    id = serializers.UUIDField(read_only=True)
    program_slug = serializers.CharField(read_only=True)
    kind = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    batch_size = serializers.IntegerField(read_only=True)
    opt_out_threshold_percent = serializers.IntegerField(read_only=True)
    observation_window_hours = serializers.IntegerField(read_only=True)
    block_report_threshold_count = serializers.IntegerField(read_only=True)
    opt_out_threshold_count = serializers.IntegerField(read_only=True)
    invalid_threshold_count = serializers.IntegerField(read_only=True)
    metrics = serializers.DictField(read_only=True)
    chunks = serializers.ListField(read_only=True)
    warning_active = serializers.BooleanField(read_only=True)
    warning_message = serializers.CharField(read_only=True)
    warning_reasons = serializers.ListField(read_only=True)
    observation_locked = serializers.BooleanField(read_only=True)
    continue_locked = serializers.BooleanField(read_only=True)
    observation_unlock_at = serializers.DateTimeField(
        read_only=True, allow_null=True)
    last_chunk_sent_at = serializers.DateTimeField(
        read_only=True, allow_null=True)
    observation = serializers.DictField(read_only=True)
    last_continued_by_phone = serializers.CharField(
        read_only=True, allow_null=True)
    warning_acknowledged_by_phone = serializers.CharField(
        read_only=True, allow_null=True)
