"""Supervisor-only program endpoints: volunteer CSV upload, volunteer
edit/remove, program roster, per-volunteer history, channel tests.

All use manage-scope program resolution: another program (or a program
where the caller is merely coordinator/volunteer) returns 404, so
channel config and volunteer management stay invisible to non-supervisors.
"""
from datetime import date as date_cls

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.core.utils import normalize_phone
from apps.families.models import FamilyMember
from apps.shelters.models import Shelter

from . import services
from .models import DuplicatePhoneReview, ProgramMembership
from .serializers import (
    DuplicatePhoneReviewSerializer,
    ProgramMembershipSerializer,
    WhatsAppSendBatchSerializer,
)
from .views import _program_or_404

EDITABLE_FIELDS = {"name", "nearby_shelter_id", "primary_name",
                   "primary_phone", "is_demo"}
# Deprecated alias for nearby_shelter_id, one release.
LEGACY_NEARBY_ALIASES = {"preferred_shelter_id", "main_shelter_id"}
# Removed family fields old clients may still send on PATCH:
# accepted and ignored, never stored or echoed back.
LEGACY_IGNORED_FIELDS = {"city", "area", "contact_email", "email"}


def _rows_from_request(request):
    upload = request.FILES.get("file")
    if upload:
        return services.parse_volunteer_rows(file_obj=upload)
    if isinstance(request.data.get("rows"), list):
        return services.parse_volunteer_rows(rows=request.data["rows"])
    if isinstance(request.data.get("csv"), str):
        import io

        return services.parse_volunteer_rows(
            file_obj=io.StringIO(request.data["csv"]))
    return None


class VolunteerImportView(APIView):
    """POST programs/{slug}/volunteers/import/preview|confirm/

    Multipart CSV `file`, JSON {rows:[...]}, or JSON {csv:"..."}.
    Preview writes nothing; confirm creates phone-only
    family/membership, queues duplicate phones for merge review, and
    reports created/queued/errors. Supervisor only.

    WhatsApp opt-in attestation: per-row `whatsapp_opt_in_basis`
    column, or a confirm/preview-level `whatsapp_opt_in_basis`
    covering every row (the easy/default path for existing-volunteer
    uploads — preview returns a suggested basis to pre-fill; the
    supervisor is recorded as attester with a timestamp). Rows with
    no basis stay opt-in `unknown` and receive no shift messages.
    `attest_whatsapp_opt_in: true` uses the standard basis text.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    action = None  # preview | confirm

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        rows = _rows_from_request(request)
        if rows is None:
            return Response(
                {"detail": "Upload a CSV as `file`, or send JSON "
                           "{rows: [...]} / {csv: \"...\"}. Columns: "
                           "name, phone, shelter?."}, status=400)
        from apps.communications.optin import DEFAULT_ATTESTATION_BASIS

        default_basis = str(
            request.data.get("whatsapp_opt_in_basis")
            or request.data.get("opt_in_basis") or "").strip()
        if not default_basis and request.data.get("attest_whatsapp_opt_in"):
            default_basis = DEFAULT_ATTESTATION_BASIS
        if self.action == "preview":
            return Response(services.classify_volunteer_rows(
                program, rows, default_basis=default_basis))
        return Response(services.confirm_volunteer_rows(
            program, rows, request.user, default_basis=default_basis),
            status=201)


class ProgramMemberDetailView(APIView):
    """PATCH/DELETE programs/{slug}/members/{family_id}/ (supervisor).

    PATCH edits privacy-safe contact fields only. DELETE soft-removes
    the membership by default; ?hard=true (or {hard:true}) hard-deletes
    the family only when it has no history, else 409 with reasons.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def _family(self, request, slug, family_id):
        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        return program, membership.family, membership

    @extend_schema(operation_id="programs_member_retrieve")
    def get(self, request, slug, family_id):
        program, family, _ = self._family(request, slug, family_id)
        return Response(services.supervisor_family_payload(family, program))

    def patch(self, request, slug, family_id):
        program, family, _ = self._family(request, slug, family_id)
        unknown = (set(request.data) - EDITABLE_FIELDS
                   - LEGACY_IGNORED_FIELDS - LEGACY_NEARBY_ALIASES)
        if unknown:
            return Response(
                {"detail": f"Fields not editable here: "
                           f"{sorted(unknown)}. Allowed: "
                           f"{sorted(EDITABLE_FIELDS)}."}, status=400)
        if "name" in request.data:
            from apps.core.utils import is_placeholder_family_name

            if is_placeholder_family_name(request.data["name"]):
                return Response(
                    {"detail": "Enter the family's real name, not "
                               "a placeholder."}, status=400)
        if "name" in request.data:
            family.name = str(request.data["name"]).strip()
        # Selecting a nearby shelter maps the family to it plus
        # its direct 10-mile neighbors. Null clears nothing: there
        # is no main shelter to clear, and unmapping is per-shelter
        # leave/remove. Applied after family.save() below.
        nearby_shelter = None
        nearby_id = (request.data.get("nearby_shelter_id")
                     or request.data.get("preferred_shelter_id")
                     or request.data.get("main_shelter_id"))
        if nearby_id:
            from django.core.exceptions import ValidationError

            try:
                nearby_shelter = Shelter.objects.filter(
                    pk=nearby_id, program=program,
                    is_active=True).first()
            except (ValidationError, ValueError, TypeError):
                nearby_shelter = None
            if nearby_shelter is None:
                return Response(
                    {"detail": "nearby_shelter_id must be an active "
                               "shelter in this program.",
                     "code": "invalid_nearby_shelter"}, status=400)
        primary = family.members.filter(is_primary=True).first() \
            or family.members.order_by("created_at").first()
        if primary is not None and "primary_name" in request.data:
            primary.name = str(request.data["primary_name"]).strip()
        if primary is not None and "primary_phone" in request.data:
            phone = normalize_phone(request.data["primary_phone"])
            if len(phone) < 11:
                return Response({"detail": "primary_phone is not valid.",
                                 "code": "invalid_phone"}, status=400)
            if primary.user_id is not None and phone != primary.phone:
                # The primary's number is their sign-in identity.
                # Editing only the contact record here would leave
                # sign-in on the old number and strand the volunteer
                # in a new, empty account on the new one (#143).
                # Nothing is saved: the whole PATCH is refused.
                return Response(
                    {"detail": "This volunteer already signs in with "
                               "that number, so it cannot be changed "
                               "here. Ask them to sign in with their "
                               "current number, then use Profile > "
                               "Change phone number (WhatsApp "
                               "verified) to move their account to "
                               "the new number.",
                     "code": "use_phone_change"}, status=400)
            clash = FamilyMember.objects.filter(phone=phone).exclude(
                pk=primary.pk).exists()
            if clash:
                return Response(
                    {"detail": "That phone already belongs to another "
                               "volunteer family."}, status=409)
            if phone != primary.phone:
                from apps.accounts.models import User

                if User.objects.filter(phone=phone).exists():
                    return Response(
                        {"detail": "That number already has an "
                                   "Annalakshmi login. One number "
                                   "belongs to exactly one family, "
                                   "so it was not saved here.",
                         "code": "phone_taken_by_user"}, status=409)
                primary.phone = phone
                primary.phone_verified = False
        # Organizer flip of the test-family flag (#245), audit-logged.
        # This is the edge-case path for a listed-number test family
        # the fictional-phone rule cannot see, or unflagging one.
        flip_demo = None
        if "is_demo" in request.data:
            if not isinstance(request.data["is_demo"], bool):
                return Response(
                    {"detail": "is_demo must be true or false."},
                    status=400)
            if request.data["is_demo"] != family.is_demo:
                flip_demo = request.data["is_demo"]
                family.is_demo = flip_demo
        family.save()
        if flip_demo is not None:
            from apps.families.models import TestFamilyFlagAudit

            TestFamilyFlagAudit.objects.create(
                family=family, actor=request.user, is_demo=flip_demo,
                source=TestFamilyFlagAudit.Source.ORGANIZER_FLIP)
        if primary is not None:
            primary.save()
        if nearby_shelter is not None:
            from apps.shelters.models import ShelterVolunteer
            from apps.shelters.nearby import map_family_to_nearby

            map_family_to_nearby(
                family, nearby_shelter, actor=request.user,
                source=ShelterVolunteer.Source.SUPERVISOR,
                picked_eligible=True)
        return Response(services.supervisor_family_payload(family, program))

    def delete(self, request, slug, family_id):
        program, family, membership = self._family(request, slug, family_id)
        hard = str(request.query_params.get("hard", "")).lower() in (
            "true", "1", "yes") or bool(
            isinstance(request.data, dict) and request.data.get("hard"))
        if not hard:
            services.soft_remove_member(program, membership)
            return Response(status=204)
        blockers = services.family_history_blockers(family, program)
        if blockers:
            return Response(
                {"detail": "Cannot hard-delete this volunteer: "
                           + "; ".join(blockers)
                           + ". Soft-remove the membership instead.",
                 "blockers": blockers}, status=409)
        # No history: pending offers/mappings cascade with the
        # family. The login user is kept (identity), just unlinked.
        family.delete()
        return Response(status=204)


def _organizer_member_payload(member, program=None):
    is_organizer = False
    if program is not None:
        from .models import ProgramSupervisor

        grants = ProgramSupervisor.objects.filter(
            program=program, is_active=True)
        is_organizer = bool(
            (member.user_id and grants.filter(
                user_id=member.user_id).exists())
            or (member.phone and grants.filter(
                user__phone=normalize_phone(member.phone)).exists()))
    return {
        "id": str(member.id), "name": member.name,
        "relationship": member.relationship, "phone": member.phone,
        "phone_verified": member.phone_verified,
        "is_primary": member.is_primary,
        "is_minor": member.is_minor,
        "is_minor_override": member.is_minor_override,
        "has_login": member.user_id is not None,
        "is_organizer": is_organizer,
        "profile_details_source": member.profile_details_source,
    }


def _validate_organizer_member(family, data, member=None):
    """Validate organizer family-member add/edit.

    Returns (cleaned, error_response). One number belongs to
    exactly one family: a number on another family or another
    login is refused (409), never silently merged by an
    organizer edit. A linked login member's phone is their
    identity and cannot be changed here. Children under 18
    carry no phone. The family keeps at least one number.
    """
    from apps.accounts.models import User
    from apps.core.utils import is_placeholder_person_name
    from apps.families.serializers import RELATIONSHIP_ALIASES

    allowed = {"name", "relationship", "phone", "is_primary",
               "is_minor_override"}
    unknown = set(data) - allowed
    if unknown:
        return None, Response(
            {"detail": f"Fields not editable here: "
                       f"{sorted(unknown)}. Allowed: "
                       f"{sorted(allowed)}.",
             "code": "unknown_fields"}, status=400)
    cleaned = {}
    if member is None or "name" in data:
        name = str(data.get("name") or "").strip()
        if not name or is_placeholder_person_name(name):
            return None, Response(
                {"detail": "Enter the family member's real name.",
                 "code": "name_required"}, status=400)
        cleaned["name"] = name[:120]
    if member is None or "relationship" in data:
        raw = str(data.get("relationship") or "other").strip().lower()
        relationship = RELATIONSHIP_ALIASES.get(raw)
        if relationship is None:
            return None, Response(
                {"detail": "Choose a relationship: Self, Spouse, "
                           "Child, Parent, Sibling, or Other.",
                 "code": "invalid_relationship"}, status=400)
        cleaned["relationship"] = relationship
    minor = data.get(
        "is_minor_override",
        getattr(member, "is_minor_override", None))
    if "is_minor_override" in data:
        if data["is_minor_override"] is not None and not isinstance(
                data["is_minor_override"], bool):
            return None, Response(
                {"detail": "Child under 18 must be true or false.",
                 "code": "invalid_is_minor"}, status=400)
        cleaned["is_minor_override"] = data["is_minor_override"]
    # Age answer (issue #68): explicit boolean on create. Cached
    # old clients sent null for adults (true for a child, phone
    # hidden), so legacy null + a phone still means adult.
    if member is None and not isinstance(minor, bool):
        if minor is None and normalize_phone(data.get("phone") or ""):
            minor = False
            cleaned["is_minor_override"] = False
        else:
            return None, Response(
                {"detail": "Choose Yes or No for Child under 18.",
                 "code": "minor_answer_required"}, status=400)
    elif member is not None and minor is None and normalize_phone(
            data.get("phone") or getattr(member, "phone", "") or ""):
        # Editing a legacy member whose answer was never stored:
        # a phone means adult (children never carry one).
        minor = False
        cleaned["is_minor_override"] = False
    if minor and member is not None and member.user_id is not None:
        return None, Response(
            {"detail": "This member signs in with their own "
                       "number, so they cannot be marked as a "
                       "child under 18 here.",
             "code": "linked_member_cannot_be_minor"}, status=400)
    if member is None or "phone" in data:
        phone = normalize_phone(data.get("phone") or "")
        if phone and len(phone) < 11:
            return None, Response(
                {"detail": "Enter a valid mobile number, or "
                           "leave it blank.",
                 "code": "invalid_phone"}, status=400)
        if minor and phone:
            return None, Response(
                {"detail": "Children under 18 are kept private, "
                           "so no phone number is stored for them. "
                           "Clear the number or untick Child "
                           "under 18.",
                 "code": "minor_phone_not_allowed"}, status=400)
        if (member is not None and member.user_id is not None
                and phone != member.phone):
            return None, Response(
                {"detail": "This member signs in with that "
                           "number. Their number can only change "
                           "through the verified phone-change flow "
                           "when they sign in.",
                 "code": "use_phone_change"}, status=400)
        if phone:
            clash = FamilyMember.objects.filter(phone=phone)
            if member is not None:
                clash = clash.exclude(pk=member.pk)
            clash = clash.select_related("family").first()
            if clash is not None:
                if clash.family_id == family.id:
                    return None, Response(
                        {"detail": "That number is already on "
                                   "this family, for "
                                   f"{clash.name}. One number "
                                   "belongs to one family member.",
                         "code": "phone_already_in_family"},
                        status=409)
                return None, Response(
                    {"detail": "That number already belongs to "
                               "another volunteer family. One "
                               "number belongs to exactly one "
                               "family, so it was not added here. "
                               "Check the number, or use family "
                               "merge review if these are the "
                               "same family.",
                     "code": "phone_taken_by_volunteer"},
                    status=409)
            user = User.objects.filter(phone=phone).first()
            if user is not None and (
                    member is None or member.user_id != user.id):
                return None, Response(
                    {"detail": "That number already has an "
                               "Annalakshmi login. One number "
                               "belongs to exactly one family, so "
                               "it was not added here.",
                     "code": "phone_taken_by_user"}, status=409)
        cleaned["phone"] = phone
    if minor:
        # Child under 18: no phone stored, never primary contact.
        cleaned["phone"] = ""
        cleaned["is_primary"] = False
    # Family keeps at least one number after this change.
    phones = {m.id: m.phone for m in family.members.all()}
    if member is not None and "phone" in cleaned:
        phones[member.id] = cleaned["phone"]
    elif member is None and cleaned.get("phone"):
        phones["new"] = cleaned["phone"]
    if not any(phones.values()):
        return None, Response(
            {"detail": "A family must have at least one number. "
                       "Add a mobile number for this member or "
                       "another family member first.",
             "code": "family_needs_a_number"}, status=400)
    if "is_primary" in data:
        if not isinstance(data["is_primary"], bool):
            return None, Response(
                {"detail": "Primary contact must be true or false.",
                 "code": "invalid_is_primary"}, status=400)
        if (member is not None and member.is_primary
                and data["is_primary"] is False):
            return None, Response(
                {"detail": "Make another family member the "
                           "primary contact first, then this "
                           "member stops being primary.",
                 "code": "primary_required"}, status=400)
        cleaned["is_primary"] = data["is_primary"]
    return cleaned, None


class ProgramFamilyMembersView(APIView):
    """POST programs/{slug}/members/{family_id}/family-members/
    (supervisor): add a family member. No WhatsApp message is
    sent; an added adult verifies their number by signing in."""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug, family_id):
        from django.db import transaction

        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        family = membership.family
        cleaned, error = _validate_organizer_member(
            family, dict(request.data))
        if error is not None:
            return error
        with transaction.atomic():
            if cleaned.get("is_primary"):
                family.members.filter(is_primary=True).update(
                    is_primary=False)
            member = FamilyMember.objects.create(
                family=family, phone_verified=False,
                profile_details_source="supervisor_create",
                **cleaned)
            if not family.members.filter(is_primary=True).exists():
                member.is_primary = True
                member.save(update_fields=["is_primary",
                                           "updated_at"])
        return Response(_organizer_member_payload(member, program),
                        status=201)


class ProgramFamilyMemberDetailView(APIView):
    """PATCH/DELETE programs/{slug}/members/{family_id}/
    family-members/{member_id}/ (supervisor)."""

    permission_classes = [IsAuthenticated]

    def _member(self, request, slug, family_id, member_id):
        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        member = get_object_or_404(
            FamilyMember, pk=member_id, family=membership.family)
        return program, membership.family, member

    def patch(self, request, slug, family_id, member_id):
        from django.db import transaction

        program, family, member = self._member(
            request, slug, family_id, member_id)
        cleaned, error = _validate_organizer_member(
            family, dict(request.data), member=member)
        if error is not None:
            return error
        with transaction.atomic():
            if cleaned.get("is_primary"):
                family.members.filter(is_primary=True).exclude(
                    pk=member.pk).update(is_primary=False)
            phone_changed = ("phone" in cleaned
                             and cleaned["phone"] != member.phone)
            for field, value in cleaned.items():
                setattr(member, field, value)
            if phone_changed:
                member.phone_verified = False
            member.profile_details_source = "supervisor_record"
            member.save()
        member.refresh_from_db()
        return Response(_organizer_member_payload(member, program))

    def delete(self, request, slug, family_id, member_id):
        _program, family, member = self._member(
            request, slug, family_id, member_id)
        if member.is_primary:
            return Response(
                {"detail": "The primary contact cannot be "
                           "removed. Make another family member "
                           "primary first.",
                 "code": "primary_required"}, status=400)
        if (member.phone and not family.members.exclude(
                pk=member.pk).exclude(phone="").exists()):
            return Response(
                {"detail": "A family must have at least one "
                           "number, so this member cannot be "
                           "removed until another member has a "
                           "number.",
                 "code": "family_needs_a_number"}, status=400)
        member.delete()
        return Response(status=204)


class ProgramFamilyMemberOrganizerView(APIView):
    """POST programs/{slug}/members/{family_id}/family-members/
    {member_id}/organizer/ {action: promote|demote} (organizer only).

    Only organizers see or use this: manage-scope resolution 404s
    for volunteers and coordinator-only users. Promote grants the
    member's number supervisor + coordinator (all shelters), so
    signing in from that number shows the organizer view. Demote
    deactivates those grants; the family stays volunteer. No
    WhatsApp message is sent either way. An organizer cannot demote
    themselves, and the last organizer cannot be demoted.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, slug, family_id, member_id):
        # Organizer access changes only in Profile > Program
        # settings (programs/{slug}/access-settings/).
        return Response(
            {"detail": "Organizer access changes only in Profile > "
                       "Program settings.",
             "code": "access_settings_only"}, status=410)


class ProgramRosterView(APIView):
    """GET programs/{slug}/roster/?from=&to=&shelter=&status= (supervisor)."""

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        parsed = {}
        for param in ("from", "to"):
            value = request.query_params.get(param)
            if value:
                try:
                    parsed[param] = date_cls.fromisoformat(value)
                except ValueError:
                    return Response(
                        {"detail": f"'{param}' must be YYYY-MM-DD."}, status=400)
        return Response(services.program_roster(
            program, date_from=parsed.get("from"), date_to=parsed.get("to"),
            shelter_id=request.query_params.get("shelter"),
            status=request.query_params.get("status"),
            user=request.user))


class VolunteerHistoryView(APIView):
    """GET programs/{slug}/members/{family_id}/history/ (supervisor)."""

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug, family_id):
        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        return Response(services.volunteer_history(
            program, membership.family, user=request.user))


class ChannelTestView(APIView):
    """POST programs/{slug}/channel-config/test-{whatsapp,facebook,instagram}/

    Supervisor only, audit-logged. WhatsApp goes to the supervisor's
    own phone only (a different `phone` in the body is rejected).
    Live social tests require {confirm: true} — they publish publicly.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]
    channel = None

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        if self.channel == "whatsapp" and request.data.get("phone"):
            if normalize_phone(request.data["phone"]) != request.user.phone:
                return Response(
                    {"detail": "WhatsApp tests go to your own phone only."},
                    status=400)
        result = services.test_channel(
            program, self.channel, request.user,
            confirm=bool(request.data.get("confirm")))
        status_code = 409 if result["status"] == "requires_confirmation" else 200
        return Response(result, status=status_code)


class ClaimConflictsView(APIView):
    """GET programs/{slug}/claim-conflicts/?status=open (supervisor).

    OTP signups that could not safely claim a volunteer record in
    this program (already claimed by another login, ambiguous shared
    phone, or user already in another family). No silent merge ever
    happened; the supervisor resolves it with the families involved.
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimConflictSerializer

        return ClaimConflictSerializer

    def get(self, request, slug):
        from apps.accounts.models import VolunteerClaimConflict
        from apps.accounts.serializers import ClaimConflictSerializer

        program = _program_or_404(request, slug, manage=True)
        qs = VolunteerClaimConflict.objects.filter(
            programs=program).select_related("user").prefetch_related(
            "programs", "members__family").distinct()
        status_filter = request.query_params.get("status", "open")
        if status_filter != "all":
            qs = qs.filter(status=status_filter)
        return Response(ClaimConflictSerializer(qs, many=True).data)


class ClaimConflictResolveView(APIView):
    """POST programs/{slug}/claim-conflicts/{id}/resolve/
    {status: resolved|dismissed, note?} (supervisor/admin).

    Marks the flag handled after manual resolution (e.g. correcting a
    phone on a record). It never links or merges anything itself.
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimConflictSerializer

        return ClaimConflictSerializer

    def post(self, request, slug, conflict_id):
        from django.utils import timezone

        from apps.accounts.models import VolunteerClaimConflict
        from apps.accounts.serializers import ClaimConflictSerializer

        program = _program_or_404(request, slug, manage=True)
        conflict = get_object_or_404(
            VolunteerClaimConflict.objects.filter(programs=program).distinct(),
            pk=conflict_id)
        new_status = request.data.get("status", "resolved")
        if new_status not in (VolunteerClaimConflict.Status.RESOLVED,
                              VolunteerClaimConflict.Status.DISMISSED):
            return Response(
                {"detail": "status must be 'resolved' or 'dismissed'."},
                status=400)
        conflict.status = new_status
        conflict.resolution_note = str(request.data.get("note", ""))[:2000]
        conflict.resolved_by = request.user
        conflict.resolved_at = timezone.now()
        conflict.save(update_fields=["status", "resolution_note",
                                     "resolved_by", "resolved_at",
                                     "updated_at"])
        return Response(ClaimConflictSerializer(conflict).data)


class DuplicateReviewsView(APIView):
    """GET programs/{slug}/duplicate-reviews/?status=open (supervisor).

    Duplicate-phone uploads queued for merge review instead of being
    silently skipped, merged, or duplicated.
    """

    serializer_class = DuplicatePhoneReviewSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        qs = DuplicatePhoneReview.objects.filter(program=program) \
            .select_related("program", "existing_family",
                            "incoming_shelter", "uploaded_by",
                            "resolved_by")
        status_filter = request.query_params.get("status", "open")
        if status_filter != "all":
            qs = qs.filter(status=status_filter)
        return Response(DuplicatePhoneReviewSerializer(qs, many=True).data)


class DuplicateReviewResolveView(APIView):
    """POST programs/{slug}/duplicate-reviews/{id}/resolve/
    {action: merge_into_existing|create_separate|discard, note?}

    Merge preserves the existing family's memberships/history and
    deletes nothing. Supervisor only; resolution is audit-logged on
    the review row (who/when/action/note).
    """

    serializer_class = DuplicatePhoneReviewSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, slug, review_id):
        program = _program_or_404(request, slug, manage=True)
        review = get_object_or_404(
            DuplicatePhoneReview.objects.select_related("program"),
            pk=review_id, program=program)
        try:
            review = services.resolve_duplicate_review(
                review, str(request.data.get("action", "")),
                request.user, note=str(request.data.get("note", "")))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(DuplicatePhoneReviewSerializer(review).data)


def _pick_nearby_shelter(program, family, shelter, actor, source=None):
    """Select a nearby shelter for a family: map it to that shelter
    plus every active shelter within a direct 10-mile radius
    (sticky leaves respected). Returns (mapping, added_shelters).
    There is no main shelter to set."""
    from apps.shelters.models import ShelterVolunteer
    from apps.shelters.nearby import map_family_to_nearby

    result = map_family_to_nearby(
        family, shelter, actor=actor,
        source=source or ShelterVolunteer.Source.SUPERVISOR,
        picked_eligible=True)
    return result["mapping"], result["added_shelters"]


def _chosen_nearby_id(request):
    """nearby_shelter_id, with main/preferred/shelter ids accepted
    as deprecated aliases for one release."""
    return (request.data.get("nearby_shelter_id")
            or request.data.get("main_shelter_id")
            or request.data.get("preferred_shelter_id")
            or request.data.get("shelter_id"))


class MemberWhatsAppOptInView(APIView):
    """POST programs/{slug}/members/{family_id}/whatsapp-opt-in/
    {status: attested|confirmed|opted_out|manual_only|auto, basis,
     nearby_shelter_id?} (supervisor).

    Records an attestation or a volunteer-confirmed opt-in with a
    mandatory basis and audit event. manual_only/auto record the
    auto-scheduling level. There is no main shelter: choosing auto
    needs at least one mapped shelter -- either the family already
    has mapped shelters, or nearby_shelter_id picks one in the
    same flow (mapping the family to it plus its direct 10-mile
    neighbors). The earliest open Signup across all mapped
    shelters is offered. nearby_shelter_id may also be sent with
    manual_only to update the family's shelters without offering.
    main_shelter_id / preferred_shelter_id / shelter_id are
    accepted as deprecated aliases for nearby_shelter_id. A STOP
    opt-out can never be overridden here (409): only the volunteer
    re-opts-in (START reply, confirm link, or claim + explicit
    consent). A LEAVE program opt-out may be reversed by
    supervisor re-add with attestation, reactivating membership.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, slug, family_id):
        from django.core.exceptions import ValidationError
        from django.db import transaction

        from apps.communications.optin import (
            OptInError,
            opt_in_payload,
            record_supervisor_opt_in,
        )
        from apps.shelters.nearby import mapped_shelters
        from apps.shifts.services import (
            auto_scheduling_payload,
            offered_sunday_payload,
        )

        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        family = membership.family
        status_value = str(request.data.get("status", ""))
        basis = str(request.data.get("basis", ""))
        nearby_shelter = None
        mapping = None
        added = []
        offer_result = None
        try:
            if status_value == "config":
                # Phase 2 deleted gap/cap/wait/cadence knobs and
                # family overrides; only the program kill switch
                # remains. Old clients get a plain error.
                raise OptInError(
                    "Volunteer invitation settings were removed. Invites "
                    "expire in 3 days with reminders on day 1 and "
                    "day 2; only the program on/off switch remains.",
                    code="config_removed")
            elif status_value in ("manual_only", "auto"):
                if not basis.strip():
                    raise OptInError("A basis is required.",
                                     code="basis_required")
                nearby_id = _chosen_nearby_id(request)
                if status_value == "auto":
                    from .access import BLOCKED_CODE, BLOCKED_DETAIL, family_blocked

                    if family_blocked(program, family):
                        raise OptInError(BLOCKED_DETAIL, code=BLOCKED_CODE,
                                         status=403)
                if nearby_id:
                    try:
                        nearby_shelter = Shelter.objects.filter(
                            pk=nearby_id, program=program,
                            is_active=True).first()
                    except (ValidationError, ValueError, TypeError):
                        nearby_shelter = None
                    if nearby_shelter is None:
                        raise OptInError(
                            "nearby_shelter_id must be an active "
                            "shelter in this program.",
                            code="invalid_nearby_shelter")
                if status_value == "auto" and nearby_shelter is None \
                        and not mapped_shelters(program, family):
                    raise OptInError(
                        "Select a nearby shelter for "
                        "volunteer invitations. The family will also be "
                        "mapped to other nearby shelters within "
                        "10 miles.",
                        code="nearby_shelter_required")
                from apps.communications.optin import (
                    set_auto_scheduling_opt_out,
                )

                with transaction.atomic():
                    set_auto_scheduling_opt_out(
                        program, family,
                        status_value == "manual_only",
                        "supervisor_record", recorded_by=request.user,
                        basis=basis.strip())
                    if nearby_shelter is not None:
                        mapping, added = _pick_nearby_shelter(
                            program, family, nearby_shelter,
                            request.user)
                    if status_value == "auto":
                        from apps.shifts.services import (
                            offer_next_open_sunday_to_family,
                        )

                        offer_result = offer_next_open_sunday_to_family(
                            program, family, actor=request.user)
            else:
                record_supervisor_opt_in(
                    program, family, status_value, basis, request.user)
        except OptInError as exc:
            data = {"detail": exc.message}
            if exc.code:
                data["code"] = exc.code
            return Response(data, status=exc.status)

        family.refresh_from_db()
        auto = auto_scheduling_payload(program, family)
        offer = offer_result["offer"] if offer_result else None
        if status_value == "auto":
            # The Signup this action offered (or already had live);
            # null when none could be offered.
            offered = offered_sunday_payload(offer)
            auto["offered_sunday"] = offered
            auto["next_offered_sunday"] = offered
        else:
            offered = auto["offered_sunday"]
        from apps.shifts.serializers import ShiftOfferSerializer

        return Response({
            "family_id": str(membership.family_id),
            "whatsapp_opt_in": opt_in_payload(program, family),
            "auto_scheduling": auto,
            "mapped_shelter_ids": auto["mapped_shelter_ids"],
            "mapped_shelter_names": auto["mapped_shelter_names"],
            "added_shelter_ids": [str(s.id) for s in added],
            "added_shelter_names": [s.name for s in added],
            # Deprecated main-shelter fields, one release: nulls.
            "main_shelter_id": None,
            "main_shelter_name": None,
            "main_shelter": None,
            "preferred_shelter_id": None,
            "shelter_mapping": ({
                "id": str(mapping.id),
                "shelter_id": str(mapping.shelter_id),
                "shelter_name": nearby_shelter.name,
                "eligible": mapping.eligible,
                "preferred": False,
                "is_main_shelter": False,
                "is_main": False,
                "is_active": mapping.is_active,
                "source": mapping.source,
            } if mapping is not None else None),
            "offered_sunday": offered,
            "next_offered_sunday": offered,
            "offer": (ShiftOfferSerializer(offer).data
                      if offer is not None else None),
            "offer_created": bool(offer_result and offer_result["created"]),
            "offer_reason": (offer_result["reason"]
                             if offer_result else None),
            "last_successful_cooking_party_date":
                auto["last_successful_cooking_party_date"],
            "auto_scheduling_eligible_from":
                auto["auto_scheduling_eligible_from"],
            "eligible_from": auto["eligible_from"],
        })


class MyAutoSchedulingView(APIView):
    """POST programs/{slug}/me/auto-scheduling/
    {enabled: bool, nearby_shelter_id?}

    The family turns its own volunteer invitations on or off, no
    organizer approval (Kamal, Dec 25 2026). There is no main
    shelter: turning on needs at least one mapped shelter -- the
    family picks a nearby shelter in the same flow via
    nearby_shelter_id (mapped to it plus its direct 10-mile
    neighbors), or it already has mapped shelters. Blocked
    families get no offers and cannot turn it on. Turning on
    offers the earliest open Signup across all mapped shelters
    (invite engine top-up; no gap/cap/cooldown). A WhatsApp
    program opt-out cannot be overridden here.
    main_shelter_id / preferred_shelter_id / shelter_id are
    accepted as deprecated aliases for nearby_shelter_id.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        from django.db import transaction

        from apps.communications.models import WhatsAppOptIn
        from apps.communications.optin import (
            get_opt_in,
            set_auto_scheduling_opt_out,
        )
        from apps.shelters.models import ShelterVolunteer
        from apps.shelters.nearby import mapped_shelters
        from apps.shifts.services import (
            auto_scheduling_payload,
            offered_sunday_payload,
        )

        program = _program_or_404(request, slug)
        family = get_user_family(request.user)
        if family is None or not ProgramMembership.objects.filter(
                program=program, family=family,
                status=ProgramMembership.Status.ACTIVE).exists():
            from django.http import Http404

            raise Http404("Program not found.")
        enabled = request.data.get("enabled")
        if enabled is None and request.data.get("status") in (
                "auto", "manual_only"):
            enabled = request.data["status"] == "auto"
        if not isinstance(enabled, bool):
            return Response(
                {"detail": "Send enabled as true or false.",
                 "code": "enabled_required"}, status=400)

        if enabled:
            from .access import BLOCKED_CODE, BLOCKED_DETAIL, user_blocked

            if user_blocked(program, request.user, family):
                return Response({"detail": BLOCKED_DETAIL,
                                 "code": BLOCKED_CODE}, status=403)
        record = get_opt_in(program, family)
        if enabled and record is not None and (
                record.status == WhatsAppOptIn.Status.OPTED_OUT):
            return Response(
                {"detail": "WhatsApp messages are opted out, so "
                           "volunteer invitations cannot be turned on. "
                           "Reply START on WhatsApp first.",
                 "code": "whatsapp_opted_out"}, status=409)

        chosen = None
        chosen_id = _chosen_nearby_id(request)
        if enabled and chosen_id:
            from django.core.exceptions import ValidationError
            try:
                chosen = Shelter.objects.filter(
                    pk=chosen_id, program=program,
                    is_active=True).first()
            except (ValidationError, ValueError, TypeError):
                chosen = None
            if chosen is None:
                return Response(
                    {"detail": "Select an active shelter in this "
                               "program as your nearby shelter.",
                     "code": "invalid_nearby_shelter"}, status=400)
        if enabled and chosen is None \
                and not mapped_shelters(program, family):
            return Response(
                {"detail": "Select a nearby shelter to turn on "
                           "volunteer invitations. Your family will also "
                           "be mapped to other nearby shelters "
                           "within 10 miles.",
                 "code": "nearby_shelter_required"}, status=400)
        offer_result = None
        request_pending = False
        added = []
        with transaction.atomic():
            if not enabled:
                set_auto_scheduling_opt_out(
                    program, family, True, "family_self",
                    recorded_by=request.user,
                    basis="Family turned off volunteer invitations "
                          "in the app")
            else:
                if chosen is not None:
                    _mapping, added = _pick_nearby_shelter(
                        program, family, chosen, request.user,
                        source=ShelterVolunteer.Source.SELF)
                set_auto_scheduling_opt_out(
                    program, family, False, "family_self",
                    recorded_by=request.user,
                    basis="Family turned on volunteer invitations "
                          "in the app"
                          + (f" (nearby shelter: {chosen.name})"
                             if chosen is not None else ""))
                from apps.shifts.services import (
                    offer_next_open_sunday_to_family,
                )

                offer_result = offer_next_open_sunday_to_family(
                    program, family, actor=request.user)

        family.refresh_from_db()
        auto = auto_scheduling_payload(program, family)
        offer = offer_result["offer"] if offer_result else None
        offered = (offered_sunday_payload(offer) if offer_result
                   else auto["offered_sunday"])
        if offer_result:
            auto["offered_sunday"] = offered
            auto["next_offered_sunday"] = offered
        detail = (
            "Volunteer invitations are off. Your family can still pick "
            "Signups itself." if not enabled else
            "Volunteer invitations are on. Offers can come from your "
            "mapped shelters: "
            + ", ".join(auto["mapped_shelter_names"]) + ".")
        return Response({
            "detail": detail,
            "family_id": str(family.id),
            "auto_scheduling": auto,
            "mapped_shelter_ids": auto["mapped_shelter_ids"],
            "mapped_shelter_names": auto["mapped_shelter_names"],
            "added_shelter_ids": [str(s.id) for s in added],
            "added_shelter_names": [s.name for s in added],
            # Deprecated main-shelter fields, one release: nulls.
            "main_shelter_id": None,
            "main_shelter_name": None,
            "main_shelter": None,
            "offered_sunday": offered,
            "next_offered_sunday": offered,
            "offer_created": bool(
                offer_result and offer_result["created"]),
            "offer_reason": (
                offer_result["reason"] if offer_result else None),
            "request_pending": request_pending,
            "last_successful_cooking_party_date":
                auto["last_successful_cooking_party_date"],
            "auto_scheduling_eligible_from":
                auto["auto_scheduling_eligible_from"],
            "eligible_from": auto["eligible_from"],
        })


class MyWhatsAppMessagesView(APIView):
    """GET/POST programs/{slug}/me/whatsapp-messages/ {enabled: bool}

    The family profile toggle. On by default (sign-in and
    welcome-no-opt-out both mean opted in). Turning off stops all
    program WhatsApp messages (membership and manual Signup
    picking stay; auto-scheduling turns off). Turning on is the
    family's own re-opt-in and clears even a STOP suppression.
    Organizers have no consent controls.
    """

    permission_classes = [IsAuthenticated]

    def _family_program(self, request, slug):
        program = _program_or_404(request, slug)
        family = get_user_family(request.user)
        if family is None or not ProgramMembership.objects.filter(
                program=program, family=family).exists():
            from django.http import Http404

            raise Http404("Program not found.")
        return program, family

    def get(self, request, slug):
        from apps.communications.optin import whatsapp_messages_enabled

        program, family = self._family_program(request, slug)
        return Response({
            "enabled": whatsapp_messages_enabled(program, family)})

    def post(self, request, slug):
        from apps.communications.optin import (
            set_family_whatsapp_messages,
            whatsapp_messages_enabled,
        )

        program, family = self._family_program(request, slug)
        enabled = request.data.get("enabled")
        if not isinstance(enabled, bool):
            return Response(
                {"detail": "Send enabled as true or false.",
                 "code": "enabled_required"}, status=400)
        set_family_whatsapp_messages(program, family, enabled,
                                     request.user)
        return Response({
            "enabled": whatsapp_messages_enabled(program, family),
            "detail": ("WhatsApp messages are on." if enabled else
                       "WhatsApp messages are off. You can still "
                       "pick Signups in the app and turn messages "
                       "back on any time.")})


class ClaimEventsView(APIView):
    """GET programs/{slug}/claim-events/?status= (supervisor).

    Phone-only records claimed via OTP in this program, with
    name-mismatch / sensitive-history flags for review.
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimEventSerializer

        return ClaimEventSerializer

    def get(self, request, slug):
        from apps.accounts.models import VolunteerClaimEvent
        from apps.accounts.serializers import ClaimEventSerializer

        program = _program_or_404(request, slug, manage=True)
        qs = VolunteerClaimEvent.objects.filter(programs=program) \
            .select_related("family", "member", "user") \
            .prefetch_related("programs").distinct()
        status_filter = request.query_params.get("status")
        if status_filter and status_filter != "all":
            qs = qs.filter(status=status_filter)
        return Response(ClaimEventSerializer(qs, many=True).data)


class ClaimEventActionView(APIView):
    """POST programs/{slug}/claim-events/{id}/action/
    {action: flag|revoke_link|clear, note?} (supervisor).

    OTP is the primary proof of phone ownership, so claims proceed;
    a supervisor who spots a problem can flag the claim, or revoke
    the claim link pending review (the login is unlinked from the
    volunteer record; history stays with the family, nothing is
    deleted, and the volunteer can re-claim once resolved).
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimEventSerializer

        return ClaimEventSerializer

    def post(self, request, slug, event_id):
        from django.utils import timezone

        from apps.accounts.models import VolunteerClaimEvent
        from apps.accounts.serializers import ClaimEventSerializer

        program = _program_or_404(request, slug, manage=True)
        event = get_object_or_404(
            VolunteerClaimEvent.objects.filter(programs=program)
            .select_related("member", "family", "user").distinct(),
            pk=event_id)
        action = str(request.data.get("action", ""))
        if action == "flag":
            event.status = VolunteerClaimEvent.Status.FLAGGED
        elif action == "clear":
            event.status = VolunteerClaimEvent.Status.CLEARED
        elif action == "revoke_link":
            member = event.member
            if member is not None and event.user_id is not None and \
                    member.user_id == event.user_id:
                member.user = None
                member.phone_verified = False
                member.save(update_fields=["user", "phone_verified",
                                           "updated_at"])
            event.status = VolunteerClaimEvent.Status.LINK_REVOKED
        else:
            return Response(
                {"detail": "action must be 'flag', 'revoke_link', or "
                           "'clear'."}, status=400)
        event.reviewed_by = request.user
        event.reviewed_at = timezone.now()
        event.review_note = str(request.data.get("note", ""))[:2000]
        event.save(update_fields=["status", "reviewed_by", "reviewed_at",
                                  "review_note", "updated_at"])
        return Response(ClaimEventSerializer(event).data)


class WhatsAppSendBatchesView(APIView):
    """GET programs/{slug}/whatsapp-send-batches/ (supervisor).

    Staged welcome trial batches with cumulative + per-chunk metrics
    (sent/delivered/read/replies/stay/manual-only/program
    opt-outs/STOPs/blocks/invalid), per-chunk warning reasons, and
    the observation window (unlock time + locked state).
    """

    serializer_class = WhatsAppSendBatchSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        from apps.communications.batches import batch_payload, recompute_metrics
        from apps.communications.models import WhatsAppSendBatch

        program = _program_or_404(request, slug, manage=True)
        batches = WhatsAppSendBatch.objects.filter(program=program) \
            .select_related("program", "last_continued_by",
                            "warning_acknowledged_by")
        return Response([batch_payload(recompute_metrics(b))
                         for b in batches])


class WhatsAppSendBatchActionView(APIView):
    """POST programs/{slug}/whatsapp-send-batches/{id}/{action}/
    action: continue {confirm?, override_observation_window?,
    override_reason?} | pause | cleanup
    {family_ids, action: remove|mark, note?} (supervisor).

    The next chunk never auto-sends. Continuing past an active
    per-chunk warning requires confirm=true; continuing inside the
    observation window (default 24h after the last chunk) requires
    override_observation_window=true plus a non-empty
    override_reason. Both are audit-logged with who acted.
    """

    serializer_class = WhatsAppSendBatchSerializer
    permission_classes = [IsAuthenticated]
    action = None

    def post(self, request, slug, batch_id):
        from apps.communications.batches import (
            BatchError,
            batch_payload,
            cleanup_batch,
            continue_batch,
            pause_batch,
        )
        from apps.communications.models import WhatsAppSendBatch

        program = _program_or_404(request, slug, manage=True)
        batch = get_object_or_404(
            WhatsAppSendBatch.objects.select_related("program"),
            pk=batch_id, program=program)
        try:
            if self.action == "continue":
                batch = continue_batch(
                    batch, request.user,
                    confirm=bool(request.data.get("confirm")),
                    override_acknowledged=bool(
                        request.data.get("override_observation_window")
                        or request.data.get(
                            "observation_override_acknowledged")),
                    override_reason=str(
                        request.data.get("override_reason", "") or ""))
            elif self.action == "pause":
                batch = pause_batch(batch, request.user)
            elif self.action == "cleanup":
                family_ids = request.data.get("family_ids") or []
                affected = cleanup_batch(
                    batch, family_ids,
                    str(request.data.get("action", "")), request.user,
                    note=str(request.data.get("note", "")))
                data = batch_payload(batch)
                data["cleanup_affected_family_ids"] = affected
                return Response(data)
            else:  # pragma: no cover - URL-constrained
                return Response({"detail": "Unknown action."}, status=400)
        except BatchError as exc:
            batch.refresh_from_db()
            data = {"detail": exc.message,
                    "batch": batch_payload(batch)}
            if exc.code:
                data["code"] = exc.code
            return Response(data, status=exc.status)
        return Response(batch_payload(batch))


def _bulk_family_ids(request):
    """Validated, deduped family_ids for bulk member actions."""
    import uuid as _uuid

    raw = request.data.get("family_ids")
    if not isinstance(raw, list) or not raw:
        return None, Response(
            {"detail": "Select at least one family.",
             "code": "family_ids_required"}, status=400)
    if len(raw) > services.BULK_FAMILY_CAP:
        return None, Response(
            {"detail": f"Select at most {services.BULK_FAMILY_CAP} "
                       "families at a time.",
             "code": "too_many_families"}, status=400)
    ids = []
    for value in raw:
        try:
            fid = _uuid.UUID(str(value))
        except (ValueError, TypeError, AttributeError):
            return None, Response(
                {"detail": "family_ids must be family IDs.",
                 "code": "invalid_family_id"}, status=400)
        if fid not in ids:
            ids.append(fid)
    return ids, None


class BulkInvitationsView(APIView):
    """POST programs/{slug}/members/bulk-invitations/
    {family_ids, attested: true} (supervisor).

    Bulk turn-on of volunteer invitations. The attestation tick
    ("These families agreed to volunteer invitations") is
    mandatory and audit-logged per family; without it nothing
    changes. Ineligible families are skipped with reasons, the
    batch never fails on one family."""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        if request.data.get("attested") is not True:
            return Response(
                {"detail": "Tick the attestation that these "
                           "families agreed to volunteer "
                           "invitations first.",
                 "code": "attestation_required"}, status=400)
        family_ids, error = _bulk_family_ids(request)
        if error is not None:
            return error
        return Response(services.bulk_turn_on_invitations(
            program, family_ids, request.user))


class BulkRemoveMembersView(APIView):
    """POST programs/{slug}/members/bulk-remove/ {family_ids}
    (supervisor). Soft remove only; upcoming-Signup families
    are skipped with a reason, pending invites cancelled."""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        family_ids, error = _bulk_family_ids(request)
        if error is not None:
            return error
        return Response(services.bulk_remove_members(
            program, family_ids))
